from importlib.util import find_spec
import re
import unittest
from pathlib import Path

import numpy as np

from dealiix.fourc_lung import render_fourc
from dealiix.lung3d_mesh import air_reference_face, point_membership, smooth_tetrahedra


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
        self.assertNotIn("DESIGN LINE INITIAL FIELD CONDITIONS:", deck)
        self.assertIn("ASSUGRDIFF: false", deck)

    def test_time_range_rejects_extrapolation(self):
        with self.assertRaisesRegex(ValueError, "cover all 4C time steps"):
            self.render(times_s=[0, 0.1, 0.199])

    def test_time_range_accepts_solver_roundoff(self):
        deck = self.render(times_s=[0, 0.1, 2.5], steps=25)
        final_time = 0.
        for _ in range(25):
            final_time += .1
        self.assertIn(f"TIMES: [0.0, 0.1, {final_time}]", deck)

    @unittest.skipUnless(
        all(find_spec(name) is not None for name in ("fast_simplification", "skimage", "tetgen")),
        "anatomical mesh dependencies are optional",
    )
    def test_smoothed_tetrahedra_are_oriented_with_reflected_affine(self):
        lattice = np.indices((24, 24, 24)) - 12
        mask = np.sum(lattice ** 2, axis=0) <= 8 ** 2
        tissue = smooth_tetrahedra(mask, np.diag([-1, 1, 1, 1]), smoothing_mm=.9,
                                   surface_triangles=80, target_tetra_volume_mm3=25)
        points = np.asarray(tissue["points_mm"])
        cells = points[tissue["tetrahedra"]]
        self.assertTrue(np.all(np.linalg.det(cells[:, 1:] - cells[:, :1]) > 0))
        np.testing.assert_equal(point_membership(tissue, [[-12.03, 12.05, 11.95], [1, 2, 3]]),
                                [True, False])
        self.assertGreater(tissue["mesh_statistics"]["volume_ml"], .8 * mask.sum() / 1000)
        face = air_reference_face(tissue, [0, 0, 0])
        self.assertEqual(len(face), 3)
        self.assertEqual(sum(set(face) <= set(cell) for cell in tissue["tetrahedra"]), 1)

    def test_anatomical_deck_uses_one_pressure_for_all_venous_roots(self):
        geometry = {
            "points_mm": [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]],
            "tetrahedra": [[0, 1, 2, 3]],
            "air_boundary": [1, 2, 3],
            "trees": {
                name: {"points_mm": [[1, 0, 2], [3, 0, 1], [3, 1, 1], [1, 1, 1]],
                       "edges": [[0, 2], [0 if name != "vein" else 1, 3]],
                       "radii_mm": [0.5, 0.75],
                       "root": 0,
                       "roots": [0, 1] if name == "vein" else [0],
                       "terminals": [2, 3]}
                for name in ("artery", "vein", "airway")
            },
        }
        deck = self.render(geometry=geometry)
        self.assertIn("DIM: 3", deck)
        self.assertIn('ASSUGRDIFF: true\n  DEFINITION_ASSGD: "artificial_linear"', deck)
        self.assertIn("DESIGN VOL INITIAL FIELD CONDITIONS", deck)
        self.assertIn("SOLIDPORO_PRESSURE_BASED TET4 1 2 3 4", deck)
        self.assertIn('DESIGN LINE INITIAL FIELD CONDITIONS:\n'
                      '  - E: 1\n    FIELD: "ScaTra"\n    FUNCT: 3\n'
                      '  - E: 2\n    FIELD: "ScaTra"\n    FUNCT: 7\n', deck)
        self.assertEqual(len(re.findall(r'DLINE 1"', deck)), 8)
        self.assertEqual(len(re.findall(r'DLINE 2"', deck)), 4)
        self.assertEqual(len(re.findall(r'DNODE 2"', deck)), 2)
        self.assertEqual(deck.count("DIAM 1.5"), 3)

        airway = geometry["trees"]["airway"]
        airway["points_mm"].append([1, 2, 1])
        airway["edges"].append([0, 4])
        airway["radii_mm"].append(.25)
        airway["terminals"].append(4)
        expanded = self.render(geometry=geometry)
        self.assertEqual(expanded.count('DNODE 10"'), 1)
        self.assertEqual(expanded.count('  - E: 10\n    COUPLING_TYPE: "AIRWAY"'), 2)
        whole = self.render(size="large", geometry=geometry)
        self.assertEqual(whole.count("    PENALTY: 300\n"), 4)
        self.assertEqual(whole.count("    PENALTY: 100\n"), 4)
        self.assertEqual(whole.count("    PENALTY: 100000\n"), 3)
