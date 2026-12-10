#!/usr/bin/env python3
"""Find published images that match the special build's source and SDK inputs."""

import hashlib
import json
import os
import re
import subprocess
from functools import cache
from urllib.error import HTTPError

from resolve_container_release import SEMVER, public_registry_auth, registry_tags


REPOSITORIES = {
    "coral": "2listic/coral",
    "metric-flow-x": "luca-heltai/metric-flow-x",
    "immersx": "luca-heltai/immersx",
    "dealiix-platform": "2listic/dealiiX-platform",
    "coral-visualizer": "2listic/coral-visualizer",
}
EXABRAIN_REPOSITORY = "BRAINIACS-Group/ExaBrain"
ARCHITECTURES = ("amd64", "arm64")
REVISION = "org.opencontainers.image.revision"
CORAL_IMAGE = "io.github.luca-heltai.immersx.coral-image"
METRIC_FLOW_X_IMAGE = "io.github.luca-heltai.immersx.metric-flow-x-image"
IMMERSX_IMAGE = "org.opencontainers.image.base.name"
EXABRAIN_IMAGE = "org.dealii-x.exabrain-image"
SHA = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}")


class RegistryTokenForbidden(RuntimeError):
    """GHCR returned 403 for a tag lookup's token request."""


@cache
def inspect_image(reference, template):
    result = subprocess.run(
        ["docker", "buildx", "imagetools", "inspect", reference, "--format", template],
        text=True, capture_output=True, check=False,
    )
    if result.returncode:
        error = result.stderr.strip()
        if error == f"ERROR: {reference}: not found":
            return None
        if ("@" not in reference and
                "https://ghcr.io/token" in error and
                ("failed to fetch anonymous token" in error or "failed to fetch oauth token" in error) and
                error.endswith("403 Forbidden")):
            raise RegistryTokenForbidden(error)
        # Other registry failures must not trigger a rebuild.
        raise RuntimeError(error or f"Cannot inspect {reference}")
    return json.loads(result.stdout)


@cache
def execution_tree(revision):
    if not SHA.fullmatch(revision):
        return ""
    result = subprocess.run(
        ["git", "rev-parse", "--verify", f"{revision}:containers/execution"],
        text=True, capture_output=True, check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def matching_image(reference, revision, dependencies, *, execution=False):
    manifest = inspect_image(reference, "{{json .Manifest}}")
    if manifest is None:
        return None
    platform_digests = {
        item["platform"]["architecture"]: item["digest"]
        for item in manifest.get("manifests", [])
        if item.get("platform", {}).get("os") == "linux"
    }
    if not all(arch in platform_digests for arch in ARCHITECTURES):
        return None

    # The tag may move while we check the configs. Inspect by the resolved digest.
    digest = manifest["digest"]
    pinned = f"{reference.rsplit(':', 1)[0]}@{digest}"
    images = inspect_image(pinned, "{{json .Image}}")
    for arch in ARCHITECTURES:
        configuration = images.get(f"linux/{arch}") or images.get(f"linux/{arch}/v8")
        if configuration is None:
            return None
        labels = configuration["config"].get("Labels") or {}
        if execution and EXABRAIN_IMAGE not in dependencies and labels.get(EXABRAIN_IMAGE):
            return None
        actual_revision = labels.get(REVISION, "")
        actual = execution_tree(actual_revision) if execution else actual_revision
        if actual != revision:
            return None
        for label, image in dependencies.items():
            pin = labels.get(label, "").rpartition("@")[2]
            if pin not in (image["digest"], image["platforms"][arch]):
                return None

    return {"reference": pinned, "digest": digest, "platforms": platform_digests}


def candidate_refs(destination, requested_tag, cache_tag, upstream, ref, revision, *, allow_unpublished):
    tags = [ref.removeprefix("refs/tags/"), "main", "master", "latest", f"sha-{revision}"]
    for tag in dict.fromkeys(tags):
        if TAG.fullmatch(tag):
            yield f"{upstream}:{tag}"

    yield f"{destination}:{cache_tag}"
    yield f"{destination}:{requested_tag}"

    # Some upstream releases publish version tags without a sha-* alias.
    repository = upstream.removeprefix("ghcr.io/")
    try:
        auth = public_registry_auth(repository)
    except HTTPError as error:
        if allow_unpublished and error.code == 403:
            return
        raise
    for tag in registry_tags(repository, auth):
        if tag not in tags and re.fullmatch(f"v?{SEMVER}", tag):
            yield f"{upstream}:{tag}"


def plan_images(destination, requested_tag, revisions, refs, execution_context):
    plan = {}
    selected = {}

    @cache
    def anonymous_token_denied(repository):
        try:
            public_registry_auth(repository)
        except HTTPError as error:
            if error.code == 403:
                return True
            raise
        return False

    def add(component, upstream, revision, parent_labels):
        # This tag is a lookup hint. The image must still match the actual
        # dependency digests, including when two runs build the same revisions.
        parts = ["v1", component, revision, *(plan[parent]["key"] for parent in parent_labels.values())]
        key = hashlib.sha256("\n".join(parts).encode()).hexdigest()
        dependencies = {label: selected[parent] for label, parent in parent_labels.items()}
        target = destination if component == "execution" else f"{destination}/{component}"
        source = None
        if all(image is not None for image in dependencies.values()):
            # An explicitly requested ExaBrain ref can bootstrap the first package.
            allow_unpublished = component == "exabrain"
            candidates = candidate_refs(
                target, requested_tag, f"inputs-{key}", upstream, refs.get(component, ""),
                revisions.get(component, revision), allow_unpublished=allow_unpublished,
            )
            for candidate in candidates:
                try:
                    source = matching_image(candidate, revision, dependencies, execution=component == "execution")
                except RegistryTokenForbidden as error:
                    if not allow_unpublished:
                        raise
                    # Buildx is authenticated in CI. Confirm the known
                    # anonymous response before ignoring an OAuth failure.
                    if ("failed to fetch anonymous token" not in str(error) and
                            not anonymous_token_denied(candidate.removeprefix("ghcr.io/").rsplit(":", 1)[0])):
                        raise
                    continue
                if source:
                    break

        selected[component] = source
        plan[component] = {"key": key, "source": source["reference"] if source else ""}

    for component, repository in REPOSITORIES.items():
        parents = {
            CORAL_IMAGE: "coral", METRIC_FLOW_X_IMAGE: "metric-flow-x",
        } if component == "immersx" else {}
        add(component, f"ghcr.io/{repository.lower()}", revisions[component], parents)
    parents = {IMMERSX_IMAGE: "immersx"}
    if revisions.get("exabrain"):
        add("exabrain", f"ghcr.io/{EXABRAIN_REPOSITORY.lower()}", revisions["exabrain"], {})
        parents[EXABRAIN_IMAGE] = "exabrain"
    add("execution", destination, execution_context, parents)
    return plan


def main():
    revisions = json.loads(os.environ["SOURCE_REVISIONS"])
    refs = {component: os.environ[variable] for component, variable in {
        "coral": "CORAL_REF", "metric-flow-x": "METRIC_FLOW_X_REF", "immersx": "IMMERSX_REF",
        "dealiix-platform": "PLATFORM_REF", "coral-visualizer": "VISUALIZER_REF",
    }.items()}
    refs["exabrain"] = os.environ.get("EXABRAIN_REF", "")
    revisions["execution"] = os.environ["GITHUB_SHA"]
    execution_context = execution_tree(revisions["execution"])
    if not execution_context:
        raise ValueError("Cannot determine the execution container build directory")
    plan = plan_images(os.environ["IMAGE"], os.environ["IMAGE_TAG"], revisions, refs, execution_context)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"plan={json.dumps(plan, separators=(',', ':'))}", file=output)
        print(f"build={str(any(not item['source'] for item in plan.values())).lower()}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print("\n### Docker images\n", file=summary)
        for component, item in plan.items():
            source = item["source"]
            decision = f"reuse `{source}`" if source else "build"
            print(f"- **{component}** → {decision}", file=summary)


if __name__ == "__main__":
    main()
