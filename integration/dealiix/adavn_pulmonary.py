"""Three-compartment ADAVN pulmonary circuit driven by MOX traces.

Müller et al. (2023), https://doi.org/10.3389/fphys.2023.1162391,
equations (24)–(26) and Supplementary Table S4. The outlet of the venous
compartment sees left atrial pressure. The 4C venous boundary is provided
separately by the MOX pulmonary venous pressure.
"""

from collections.abc import Sequence
from math import ceil, exp, isfinite, log


# Table S4 gives CGS coefficients. Since 1 cm³ = 1 mL and
# 1 dyn/cm² = 0.1 Pa, the model below uses Pa, mL and seconds.
_REFERENCE_VOLUMES_ML = (20.0, 60.0, 200.0)
_ELASTANCE_PA_PER_ML = 26.66 * 0.1
_VISCOELASTANCE_PA_S_PER_ML = 13.33 * 0.1
_INERTANCE_PA_S2_PER_ML = 0.67 * 0.1
_RESISTANCES_PA_S_PER_ML = (53.33 * 0.1, 53.33 * 0.1, 6.67 * 0.1)
_INITIAL_PRESSURE_PA = 1.0e4 * 0.1


def _pressure(volume, volume_rate, reference_volume):
    elastic = _ELASTANCE_PA_PER_ML * reference_volume * exp(volume / reference_volume)
    return elastic + _VISCOELASTANCE_PA_S_PER_ML * volume_rate


def _rhs(state, valve_flow, left_atrial_pressure):
    volumes = state[:3]
    outflows = state[3:]
    inflows = (valve_flow, *outflows[:2])
    volume_rates = tuple(inflow - outflow for inflow, outflow in zip(inflows, outflows))
    pressures = tuple(
        _pressure(volume, rate, reference)
        for volume, rate, reference in zip(volumes, volume_rates, _REFERENCE_VOLUMES_ML)
    )
    downstream_pressures = (*pressures[1:], left_atrial_pressure)
    flow_rates = tuple(
        (pressure - downstream - resistance * flow) / _INERTANCE_PA_S2_PER_ML
        for pressure, downstream, resistance, flow in zip(
            pressures, downstream_pressures, _RESISTANCES_PA_S_PER_ML, outflows
        )
    )
    return (*volume_rates, *flow_rates)


def _advance(state, step, valve_flow, left_atrial_pressure):
    """Advance RK4 within one linear segment of both forcing histories."""
    flow_initial, flow_midpoint, flow_final = valve_flow
    pressure_initial, pressure_midpoint, pressure_final = left_atrial_pressure
    k1 = _rhs(state, flow_initial, pressure_initial)
    k2 = _rhs(
        tuple(value + step / 2 * slope for value, slope in zip(state, k1)),
        flow_midpoint, pressure_midpoint,
    )
    k3 = _rhs(
        tuple(value + step / 2 * slope for value, slope in zip(state, k2)),
        flow_midpoint, pressure_midpoint,
    )
    k4 = _rhs(
        tuple(value + step * slope for value, slope in zip(state, k3)),
        flow_final, pressure_final,
    )
    return tuple(
        value + step / 6 * (a + 2 * b + 2 * c + d)
        for value, a, b, c, d in zip(state, k1, k2, k3, k4)
    )


def solve_pulmonary_arterial_pressure(
    times_s: Sequence[float],
    pulmonary_valve_flow_ml_s: Sequence[float],
    left_atrial_pressure_pa: Sequence[float],
    *,
    initial_arterial_pressure_pa: float = _INITIAL_PRESSURE_PA,
    initial_venous_pressure_pa: float = _INITIAL_PRESSURE_PA,
    max_step_s: float = 0.001,
) -> list[float]:
    """Compute ADAVN arterial pressures in Pa at the original forcing samples.

    Valve flow is positive into the arterial compartment. By default, all
    compartments start at the published pressure. When MOX initial pressures
    are supplied, the initial capillary pressure is their midpoint because
    the arterial and capillary resistances in Table S4 are equal. All three
    outlet flows start at zero. RK4 substeps stay within each forcing interval.
    """
    if (
        len(times_s) < 2
        or len(pulmonary_valve_flow_ml_s) != len(times_s)
        or len(left_atrial_pressure_pa) != len(times_s)
    ):
        raise ValueError("Pulmonary input series must have the same length and at least two samples")
    if not isfinite(max_step_s) or max_step_s <= 0:
        raise ValueError("Pulmonary integration step limit must be finite and positive")
    if not all(
        isfinite(value)
        for series in (times_s, pulmonary_valve_flow_ml_s, left_atrial_pressure_pa)
        for value in series
    ):
        raise ValueError("Pulmonary input samples must be finite")
    if any(following <= current for current, following in zip(times_s, times_s[1:])):
        raise ValueError("Pulmonary input times must be strictly increasing")

    # Equation (24) includes the initial volume rate in the total pressure.
    initial_capillary_pressure_pa = (initial_arterial_pressure_pa + initial_venous_pressure_pa) / 2
    initial_elastic_pressures = (
        initial_arterial_pressure_pa - _VISCOELASTANCE_PA_S_PER_ML * pulmonary_valve_flow_ml_s[0],
        initial_capillary_pressure_pa,
        initial_venous_pressure_pa,
    )
    if any(not isfinite(pressure) or pressure <= 0 for pressure in initial_elastic_pressures):
        raise ValueError("Initial pulmonary elastic pressures must be finite and positive")
    initial_volumes = tuple(
        reference * log(pressure / (_ELASTANCE_PA_PER_ML * reference))
        for reference, pressure in zip(_REFERENCE_VOLUMES_ML, initial_elastic_pressures)
    )
    state = (*initial_volumes, 0.0, 0.0, 0.0)
    arterial_pressure = [initial_arterial_pressure_pa]
    for index, (start, end) in enumerate(zip(times_s, times_s[1:])):
        interval = end - start
        substeps = ceil(interval / max_step_s)
        step = interval / substeps
        q_start = pulmonary_valve_flow_ml_s[index]
        dq = pulmonary_valve_flow_ml_s[index + 1] - q_start
        p_start = left_atrial_pressure_pa[index]
        dp = left_atrial_pressure_pa[index + 1] - p_start
        for substep in range(substeps):
            fractions = (substep / substeps, (substep + 0.5) / substeps, (substep + 1) / substeps)
            flow = tuple(q_start + fraction * dq for fraction in fractions)
            pressure = tuple(p_start + fraction * dp for fraction in fractions)
            state = _advance(state, step, flow, pressure)
        arterial_pressure.append(
            _pressure(
                state[0], pulmonary_valve_flow_ml_s[index + 1] - state[3], _REFERENCE_VOLUMES_ML[0]
            )
        )
    return arterial_pressure
