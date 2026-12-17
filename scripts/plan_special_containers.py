#!/usr/bin/env python3
"""Find published images that match the special build's source and SDK inputs."""

import hashlib
import json
import os
import re
import subprocess
from functools import cache

from resolve_container_release import SEMVER, public_registry_auth, registry_tags


# GHCR names are independent of GitHub repository names.
UPSTREAM_IMAGES = {
    "coral": "2listic/coral-cpp",
    "metric-flow-x": "luca-heltai/metric-flow-x",
    "immersx": "luca-heltai/immersx",
    "dealiix-platform": "2listic/dealiiX-platform",
    "coral-visualizer": "2listic/coral-visualizer",
}
ARCHITECTURES = ("amd64", "arm64")
REVISION = "org.opencontainers.image.revision"
CORAL_IMAGE = "io.github.luca-heltai.immersx.coral-image"
METRIC_FLOW_X_IMAGE = "io.github.luca-heltai.immersx.metric-flow-x-image"
IMMERSX_IMAGE = "org.opencontainers.image.base.name"
SHA = re.compile(r"[0-9a-f]{40}")
TAG = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}")


@cache
def inspect_image(reference, template):
    result = subprocess.run(
        ["docker", "buildx", "imagetools", "inspect", reference, "--format", template],
        text=True, capture_output=True, check=False,
    )
    if result.returncode:
        # Registry outages and permission failures must not trigger a rebuild.
        if result.stderr.strip() == f"ERROR: {reference}: not found":
            return None
        raise RuntimeError(result.stderr.strip() or f"Cannot inspect {reference}")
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
        actual_revision = labels.get(REVISION, "")
        actual = execution_tree(actual_revision) if execution else actual_revision
        if actual != revision:
            return None
        for label, image in dependencies.items():
            pin = labels.get(label, "").rpartition("@")[2]
            if pin not in (image["digest"], image["platforms"][arch]):
                return None

    return {"reference": pinned, "digest": digest, "platforms": platform_digests}


def candidate_refs(destination, requested_tag, cache_tag, upstream, ref, revision):
    tags = [ref.removeprefix("refs/tags/"), "main", "master", "latest", f"sha-{revision}"]
    for tag in dict.fromkeys(tags):
        if TAG.fullmatch(tag):
            yield f"{upstream}:{tag}"

    yield f"{destination}:{cache_tag}"
    yield f"{destination}:{requested_tag}"

    # Some upstream releases publish version tags without a sha-* alias.
    repository = upstream.removeprefix("ghcr.io/")
    versions = registry_tags(repository, public_registry_auth(repository))
    for tag in versions:
        if tag not in tags and re.fullmatch(f"v?{SEMVER}", tag):
            yield f"{upstream}:{tag}"


def plan_images(destination, requested_tag, revisions, refs, execution_context):
    plan = {}
    selected = {}

    def add(component, upstream, revision, parent_labels):
        # This tag is a lookup hint. The image must still match the actual
        # dependency digests, including when two runs build the same revisions.
        parts = ["v1", component, revision, *(plan[parent]["key"] for parent in parent_labels.values())]
        key = hashlib.sha256("\n".join(parts).encode()).hexdigest()
        dependencies = {label: selected[parent] for label, parent in parent_labels.items()}
        target = destination if component == "execution" else f"{destination}/{component}"
        source = None
        if all(image is not None for image in dependencies.values()):
            candidates = candidate_refs(target, requested_tag, f"inputs-{key}", upstream,
                                        refs.get(component, ""), revisions.get(component, revision))
            for candidate in candidates:
                source = matching_image(candidate, revision, dependencies, execution=component == "execution")
                if source:
                    break

        selected[component] = source
        plan[component] = {"key": key, "source": source["reference"] if source else ""}

    for component, image in UPSTREAM_IMAGES.items():
        parents = {
            CORAL_IMAGE: "coral", METRIC_FLOW_X_IMAGE: "metric-flow-x",
        } if component == "immersx" else {}
        add(component, f"ghcr.io/{image}", revisions[component], parents)
    add("execution", destination, execution_context, {IMMERSX_IMAGE: "immersx"})
    return plan


def main():
    revisions = json.loads(os.environ["SOURCE_REVISIONS"])
    refs = {component: os.environ[variable] for component, variable in {
        "coral": "CORAL_REF", "metric-flow-x": "METRIC_FLOW_X_REF", "immersx": "IMMERSX_REF",
        "dealiix-platform": "PLATFORM_REF", "coral-visualizer": "VISUALIZER_REF",
    }.items()}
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
