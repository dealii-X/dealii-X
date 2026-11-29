#!/usr/bin/env python3
"""Regression tests for selecting reusable special build images."""

import subprocess
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import plan_special_containers as planner


IMAGE = "ghcr.io/dealii-x/dealii-x"
ARCHES = planner.ARCHITECTURES
REVISION = "1" * 40
EXECUTION_TREE = "2" * 40


class SpecialContainerPlanTest(unittest.TestCase):
    def setUp(self):
        self.revisions = dict.fromkeys([*planner.REPOSITORIES, "execution"], REVISION)
        self.refs = dict.fromkeys(planner.REPOSITORIES, "main")
        self.metadata = {}
        self.images = {}

        for index, (component, repository) in enumerate(planner.REPOSITORIES.items(), 1):
            self.register(component, f"ghcr.io/{repository.lower()}", str(index) * 64)
        self.register("execution", IMAGE, "6" * 64)

    def register(self, component, repository, digest):
        digest = f"sha256:{digest}"
        manifest = {"digest": digest, "manifests": [
            {"platform": {"os": "linux", "architecture": arch},
             "digest": f"sha256:{index}{digest[8:-1]}"}
            for index, arch in enumerate(ARCHES)
        ]}
        pinned = f"{repository}@{digest}"
        labels = {planner.REVISION: REVISION}
        if component == "immersx":
            labels[planner.CORAL_IMAGE] = self.images["coral"]
            labels[planner.METRIC_FLOW_X_IMAGE] = self.images["metric-flow-x"]
        if component == "execution":
            labels[planner.IMMERSX_IMAGE] = self.images["immersx"]

        self.metadata[f"{repository}:main"] = manifest
        self.metadata[pinned] = {
            f"linux/{arch}": {"config": {"Labels": labels.copy()}} for arch in ARCHES
        }
        self.images[component] = pinned

    def misses(self, execution_context=EXECUTION_TREE, *, inspect=None, authorize=None):
        with (
            patch.object(planner, "inspect_image", side_effect=inspect or (lambda ref, _: self.metadata.get(ref))),
            patch.object(planner, "public_registry_auth", side_effect=authorize, return_value={}),
            patch.object(planner, "registry_tags", return_value=[]),
            patch.object(planner, "execution_tree", return_value=EXECUTION_TREE),
        ):
            plan = planner.plan_images(IMAGE, "demo", self.revisions, self.refs, execution_context)
        return [component for component, item in plan.items() if not item["source"]]

    def enable_exabrain(self):
        self.revisions["exabrain"] = REVISION
        self.refs["exabrain"] = "main"
        self.register("exabrain", f"ghcr.io/{planner.EXABRAIN_REPOSITORY.lower()}", "7" * 64)
        for config in self.metadata[self.images["execution"]].values():
            config["config"]["Labels"][planner.EXABRAIN_IMAGE] = self.images["exabrain"]

    def test_reuses_opt_in_exabrain_and_execution(self):
        self.enable_exabrain()
        self.assertEqual(self.misses(), [])

    def test_first_exabrain_package_bootstraps_from_source(self):
        self.enable_exabrain()

        def inspect(reference, _):
            if "exabrain:" in reference:
                raise planner.RegistryTokenForbidden(f"{reference}: failed to fetch anonymous token")
            return self.metadata.get(reference)

        def authorize(repository):
            self.assertEqual(repository, planner.EXABRAIN_REPOSITORY.lower())
            raise HTTPError("https://ghcr.io/token", 403, "Forbidden", {}, None)

        self.assertEqual(self.misses(inspect=inspect, authorize=authorize), ["exabrain", "execution"])

    def test_unpublished_upstream_can_use_preexisting_exabrain_cache(self):
        self.enable_exabrain()
        self.metadata[f"{IMAGE}/exabrain:demo"] = self.metadata["ghcr.io/brainiacs-group/exabrain:main"]
        digest = self.images["exabrain"].split("@")[1]
        self.metadata[f"{IMAGE}/exabrain@{digest}"] = self.metadata[self.images["exabrain"]]

        def inspect(reference, _):
            if reference.startswith("ghcr.io/brainiacs-group/exabrain:"):
                raise planner.RegistryTokenForbidden(f"{reference}: failed to fetch anonymous token")
            return self.metadata.get(reference)

        self.assertEqual(self.misses(inspect=inspect), [])

    def test_other_components_do_not_treat_403_as_a_cache_miss(self):
        def inspect(reference, _):
            raise planner.RegistryTokenForbidden(f"{reference}: failed to fetch anonymous token")

        with self.assertRaises(planner.RegistryTokenForbidden):
            self.misses(inspect=inspect)

    def test_oauth_error_requires_the_known_anonymous_denial(self):
        self.enable_exabrain()

        def inspect(reference, _):
            if "exabrain:" in reference:
                raise planner.RegistryTokenForbidden(f"{reference}: failed to fetch oauth token")
            return self.metadata.get(reference)

        def denied(repository):
            raise HTTPError(f"https://ghcr.io/token?scope={repository}", 403, "Forbidden", {}, None)

        self.assertEqual(self.misses(inspect=inspect, authorize=denied), ["exabrain", "execution"])
        with self.assertRaises(planner.RegistryTokenForbidden):
            self.misses(inspect=inspect)

    def test_pinned_tag_lookup_does_not_allow_bootstrap(self):
        error = ("ERROR: failed to authorize: failed to fetch anonymous token: "
                 "unexpected status from GET request to https://ghcr.io/token?scope=test: 403 Forbidden")
        result = subprocess.CompletedProcess([], 1, stderr=error)
        with patch.object(planner.subprocess, "run", return_value=result):
            with self.assertRaises(planner.RegistryTokenForbidden):
                planner.inspect_image("ghcr.io/example/image:main", "manifest")
            with self.assertRaises(RuntimeError) as pinned_error:
                planner.inspect_image("ghcr.io/example/image@sha256:0000", "config")
            self.assertNotIsInstance(pinned_error.exception, planner.RegistryTokenForbidden)

    def test_exabrain_revision_only_rebuilds_exabrain_and_execution(self):
        self.enable_exabrain()
        self.revisions["exabrain"] = "3" * 40
        self.assertEqual(self.misses(), ["exabrain", "execution"])

    def test_execution_must_match_exabrain_on_each_architecture(self):
        self.enable_exabrain()
        labels = self.metadata[self.images["execution"]]["linux/arm64"]["config"]["Labels"]
        labels[planner.EXABRAIN_IMAGE] = "sha256:" + "9" * 64
        self.assertEqual(self.misses(), ["execution"])

    def test_disabled_execution_does_not_reuse_an_image_with_exabrain(self):
        self.enable_exabrain()
        del self.revisions["exabrain"]
        self.assertEqual(self.misses(), ["execution"])

    def test_reuses_the_complete_stack(self):
        self.assertEqual(self.misses(), [])

    def test_platform_revision_only_builds_platform(self):
        self.revisions["dealiix-platform"] = "3" * 40
        self.assertEqual(self.misses(), ["dealiix-platform"])

    def test_new_metric_sdk_rebuilds_its_consumers(self):
        self.revisions["metric-flow-x"] = "3" * 40
        self.assertEqual(self.misses(), ["metric-flow-x", "immersx", "execution"])

    def test_sdk_digest_must_match_on_each_architecture(self):
        labels = self.metadata[self.images["immersx"]]["linux/arm64"]["config"]["Labels"]
        labels[planner.CORAL_IMAGE] = "sha256:" + "9" * 64
        self.assertEqual(self.misses(), ["immersx", "execution"])

    def test_requires_both_architectures(self):
        self.metadata["ghcr.io/2listic/coral-visualizer:main"]["manifests"].pop()
        self.assertEqual(self.misses(), ["coral-visualizer"])

    def test_execution_rebuilds_when_its_build_directory_changes(self):
        self.assertEqual(self.misses("3" * 40), ["execution"])


if __name__ == "__main__":
    unittest.main()
