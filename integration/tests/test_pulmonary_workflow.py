import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from dealiix.pulmonary_workflow import prepare


class PulmonaryWorkflow(TestCase):
    def test_mox_channels_and_bounded_solver_time(self):
        history = {
            "time": np.array([0., .015, .035]),
            "QPV": np.array([-.1, 1., .2]),
            "pLA": np.array([8., 9., 8.]),
            "pVENPUL": np.array([10., 11., 12.]),
            "pARPUL": np.array([13., 14., 15.]),
        }
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("electromechanics.csv", "4_chambers_electromechanics_legend.md"):
                (root / name).touch()
            with (
                patch("dealiix.pulmonary_workflow.verified_file", side_effect=lambda p, n: p / n),
                patch("dealiix.pulmonary_workflow.read_history", return_value=history),
                patch(
                    "dealiix.pulmonary_workflow.solve_pulmonary_arterial_pressure",
                    return_value=[1700., 1800., 2000.],
                ) as solve,
            ):
                receipt = prepare(root, "normal_pressure", "tiny", root / "run", .01)
            args, options = solve.call_args
            np.testing.assert_array_equal(args[1], history["QPV"])
            np.testing.assert_array_equal(args[2], history["pLA"] * 133.322)
            self.assertAlmostEqual(options["initial_arterial_pressure_pa"], 13 * 133.322)
            self.assertAlmostEqual(options["initial_venous_pressure_pa"], 10 * 133.322)
            self.assertEqual(receipt["steps"], 3)
            self.assertEqual(receipt["simulated_end_s"], .03)
            self.assertEqual(receipt["source_history_end_s"], .035)
            self.assertEqual(receipt["respiratory_period_s"], 4.)
            with (root / "run/boundary_pressures.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 4)
            self.assertEqual(float(rows[0]["arterial_ADAVN_Pa"]), 1700.)
            self.assertAlmostEqual(float(rows[0]["venous_MOX_Pa"]), 10 * 133.322)
            self.assertAlmostEqual(float(rows[-1]["arterial_ADAVN_Pa"]), 1950.)
