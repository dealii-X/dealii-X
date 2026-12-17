#!/usr/bin/env python3
"""Regression tests for selecting reusable special build images."""

import unittest
from unittest.mock import patch

import plan_special_containers as planner


IMAGE = "ghcr.io/dealii-x/dealii-x"
ARCHES = planner.ARCHITECTURES
REVISION = "1" * 40
EXECUTION_TREE = "2" * 40


class SpecialContainerPlanTest(unittest.TestCase):
    def setUp(self):
        self.revisions = dict.fromkeys([*planner.UPSTREAM_IMAGES, "execution"], REVISION)
        self.refs = dict.fromkeys(planner.UPSTREAM_IMAGES, "main")
        self.metadata = {}
        self.images = {}

        for index, (component, image) in enumerate(planner.UPSTREAM_IMAGES.items(), 1):
            self.register(component, f"ghcr.io/{image}", str(index) * 64)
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

    def misses(self, execution_context=EXECUTION_TREE):
        with (
            patch.object(planner, "inspect_image", side_effect=lambda ref, _: self.metadata.get(ref)),
            patch.object(planner, "public_registry_auth", return_value={}),
            patch.object(planner, "registry_tags", return_value=[]),
            patch.object(planner, "execution_tree", return_value=EXECUTION_TREE),
        ):
            plan = planner.plan_images(IMAGE, "demo", self.revisions, self.refs, execution_context)
        return [component for component, item in plan.items() if not item["source"]]

    def test_reuses_the_complete_stack(self):
        self.assertEqual(self.misses(), [])

    def test_registry_paths_match_published_packages(self):
        self.assertEqual(planner.UPSTREAM_IMAGES["coral"], "2listic/coral-cpp")
        self.assertEqual(planner.UPSTREAM_IMAGES["dealiix-platform"], "2listic/dealiix-platform")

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
