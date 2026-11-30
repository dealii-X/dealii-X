import re
import unittest
from pathlib import Path

from dealiix.fourc_lung import render_fourc


class FourCLungTests(unittest.TestCase):
    template = (Path(__file__).resolve().parents[1] / "examples"
                / "pulmonary_exchange" / "lung.4C.yaml.in").read_text()

    def render(self, **overrides):
        settings = dict(size="tiny", times_s=[0, 0.1, 0.2],
                        arterial_pressure_pa=[1500, 1700, 1500],
                        venous_pressure_pa=[1200, 1100, 1200],
                        cardiac_period_s=0.8, time_step_s=0.1, steps=2)
        return render_fourc(self.template, **(settings | overrides))

    def test_refinement_preserves_embedded_tree_geometry(self):
        original = None
        for size, cells in (("tiny", 25), ("small", 100), ("medium", 225)):
            with self.subTest(size=size):
                deck = self.render(size=size)
                self.assertEqual(deck.count("SOLIDPORO_PRESSURE_BASED QUAD4 "), cells)
                coordinates = dict(re.findall(r'NODE (\d+) COORD (.+)"', deck))
                edges = re.findall(r'ART LINE2 (\d+) (\d+) MAT (\d+)', deck)
                geometry = [(coordinates[a], coordinates[b], material) for a, b, material in edges]
                self.assertEqual(len(geometry), 9)
                if original is None:
                    original = geometry
                self.assertEqual(geometry, original)

    def test_boundary_units_and_respiratory_period(self):
        deck = self.render(cardiac_period_s=0.8 / 1.1)
        self.assertIn("VALUES: [1.5, 1.7, 1.5]", deck)
        self.assertIn("VALUES: [1.2, 1.1, 1.2]", deck)
        self.assertIn(f"2*pi*t/{5 * (0.8 / 1.1)}", deck)
        self.assertNotIn("RESULT DESCRIPTION:", deck)

    def test_time_range_rejects_extrapolation(self):
        with self.assertRaisesRegex(ValueError, "cover all 4C time steps"):
            self.render(times_s=[0, 0.1, 0.199])

    def test_time_range_accepts_solver_roundoff(self):
        deck = self.render(times_s=[0, 0.1, 2.5], steps=25)
        final_time = 0.
        for _ in range(25):
            final_time += .1
        self.assertIn(f"TIMES: [0.0, 0.1, {final_time}]", deck)
