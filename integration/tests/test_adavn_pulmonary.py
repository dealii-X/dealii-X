import unittest

from dealiix.adavn_pulmonary import solve_pulmonary_arterial_pressure


class AdavnPulmonary(unittest.TestCase):
    def test_zero_flow_equilibrium(self):
        pressures = solve_pulmonary_arterial_pressure(
            [0.0, 0.003, 0.1], [0.0, 0.0, 0.0], [1000.0, 1000.0, 1000.0]
        )
        for pressure in pressures:
            self.assertAlmostEqual(pressure, 1000.0)

    def test_fixed_flow_steady_pressure_drop(self):
        pressures = solve_pulmonary_arterial_pressure(
            [0.0, 1.0, 6.0], [0.0, 100.0, 100.0], [1000.0, 1000.0, 1000.0]
        )
        # In steady state all compartments carry 100 mL/s. Table S4 gives
        # a total resistance of 11.333 Pa s/mL.
        self.assertAlmostEqual(pressures[-1], 2133.3, delta=0.001)

    def test_signed_valve_flow(self):
        # At t=0, the compartments and left atrium are in equilibrium. For
        # a linear flow ramp, the initial slope of arterial pressure is the
        # viscoelastance times the slope of the prescribed valve flow.
        times = [0.0, 1e-7]
        pressures = solve_pulmonary_arterial_pressure(
            times, [0.0, -1e-5], [1000.0, 1000.0]
        )
        slope = (pressures[1] - pressures[0]) / times[1]
        self.assertAlmostEqual(slope, -133.3, delta=0.001)

    def test_supplied_initial_pressures(self):
        # The midpoint capillary pressure gives an initial arterial outlet
        # acceleration of (2000-1800)/0.067 mL/s². For zero valve flow the
        # initial arterial-pressure slope is minus that times viscoelastance.
        step = 1e-9
        initial, following = solve_pulmonary_arterial_pressure(
            [0.0, step], [0.0, 0.0], [1600.0, 1600.0],
            initial_arterial_pressure_pa=2000.0, initial_venous_pressure_pa=1600.0,
        )
        self.assertEqual(initial, 2000.0)
        self.assertAlmostEqual(
            (following - initial) / step, -1.333 * (2000 - 1800) / 0.067, delta=0.003
        )

    def test_rejects_invalid_forcing(self):
        for times, flows, pressures in (
            ([0.0, 0.0], [0.0, 0.0], [1000.0, 1000.0]),
            ([0.0, 1.0], [0.0], [1000.0, 1000.0]),
            ([0.0, 1.0], [0.0, float("nan")], [1000.0, 1000.0]),
        ):
            with self.subTest(times=times, flows=flows):
                with self.assertRaises(ValueError):
                    solve_pulmonary_arterial_pressure(times, flows, pressures)
