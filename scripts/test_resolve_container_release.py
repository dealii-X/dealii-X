"""Keep historical runtime tags out of the Coral desktop service."""

import unittest
from unittest.mock import patch

import resolve_container_release as resolver


class ContainerReleaseTest(unittest.TestCase):
    def test_desktop_requires_a_stable_desktop_tag(self):
        tags = ["main", "latest", "v1.3.0", "v2.0.0-rc1"]
        with patch.object(resolver, "registry_tags", return_value=tags):
            with self.assertRaisesRegex(ValueError, "Coral desktop requires"):
                resolver.stable_tag("2listic/coral", {}, False)
            self.assertEqual(resolver.stable_tag("2listic/coral-cpp", {}, False), "v1.3.0")

    def test_highest_stable_desktop_tag(self):
        tags = ["v1.3.0", "v2.10.0", "v2.9.9", "v3.0.0-rc1"]
        with patch.object(resolver, "registry_tags", return_value=tags):
            self.assertEqual(resolver.stable_tag("2listic/coral", {}, False), "v2.10.0")

    def test_development_uses_main_without_a_release(self):
        with patch.object(resolver, "public_registry_auth", return_value={}), \
             patch.object(resolver, "image_reference") as reference:
            resolver.resolve("2listic/coral", use_main=True)
            reference.assert_called_once_with("2listic/coral", "main", {})
