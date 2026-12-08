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
            ):
                receipt = prepare(root, "normal_pressure", "tiny", root / "run", .01)
            self.assertEqual(receipt["steps"], 3)
            self.assertEqual(receipt["simulated_end_s"], .03)
            self.assertEqual(receipt["source_history_end_s"], .035)
            self.assertEqual(receipt["respiratory_period_s"], 4.)
            with (root / "run/boundary_pressures.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 4)
            for column, field in (("arterial_MOX_Pa", "pARPUL"), ("venous_MOX_Pa", "pVENPUL")):
                np.testing.assert_allclose(
                    [float(row[column]) for row in rows],
                    np.interp([0., .01, .02, .03], history["time"], history[field]) * 133.322,
                )
