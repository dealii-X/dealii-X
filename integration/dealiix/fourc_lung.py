"""Render the mixed-dimensional 4C lung case using SI pressure histories."""

import math
from string import Template

from .contracts import UNITS, finite

CELLS_PER_SIDE = {"tiny": 5, "small": 10, "medium": 15}

# Keep the three original 1D trees and their coupling sites fixed under refinement.
# Each tree has one exterior node, one junction and two tissue terminals.
NETWORKS = (
    (3, ((0, 0.5), (0, 0.4), (-0.25, 0.35), (0.25, 0.35))),  # artery
    (3, ((0, -0.5), (0, -0.45), (-0.25, -0.45), (0.25, -0.45))),  # vein
    (4, ((-0.5, 0), (-0.4, 0), (-0.35, 0.25), (-0.35, -0.25))),  # airway
)


def _mesh(cells):
    """Return the inlined 4C topology, from the square to its embedded trees."""
    def node(row, column):
        return 1 + row * (cells + 1) + column

    tissue_nodes = (cells + 1) ** 2
    xy = [column / cells - 0.5 for column in range(cells + 1)]
    coordinates = [(x, y) for y in xy for x in xy]
    points = []
    line_elements = []
    for network_id, (material, tree) in enumerate(NETWORKS, 1):
        root = len(coordinates) + 1
        coordinates.extend(tree)
        points.extend((f"NODE {root} DNODE {network_id}",
                       f"NODE {root + 2} DNODE {2 * network_id + 2}",
                       f"NODE {root + 3} DNODE {2 * network_id + 3}"))
        for a, b in ((root, root + 1), (root + 1, root + 2), (root + 1, root + 3)):
            element_id = cells ** 2 + len(line_elements) + 1
            line_elements.append(
                f"{element_id} ART LINE2 {a} {b} MAT {material} GP 3 TYPE PressureBased DIAM 0.05"
            )

    edges = (
        [node(cells, i) for i in range(cells + 1)],  # top
        [node(i, 0) for i in range(cells + 1)],  # left
        [node(0, i) for i in range(cells + 1)],  # bottom
        [node(i, cells) for i in range(cells + 1)],  # right
    )
    tissue_elements = []
    for row in range(cells):
        for col in range(cells):
            vertices = (node(row, col), node(row, col + 1),
                        node(row + 1, col + 1), node(row + 1, col))
            connectivity = " ".join(map(str, vertices))
            element_id = len(tissue_elements) + 1
            tissue_elements.append(
                f"{element_id} SOLIDPORO_PRESSURE_BASED QUAD4 {connectivity} MAT 2 "
                "KINEM nonlinear THICKNESS 1 PLANE_ASSUMPTION plane_strain TYPE PoroMultiReac"
            )

    sections = {
        "DNODE-NODE TOPOLOGY": points,
        "DLINE-NODE TOPOLOGY": [
            f"NODE {index} DLINE {edge_id}"
            for edge_id, edge in enumerate(edges, 1) for index in edge
        ],
        "DSURF-NODE TOPOLOGY": [f"NODE {index} DSURFACE 1" for index in range(1, tissue_nodes + 1)],
        "NODE COORDS": [
            f"NODE {index} COORD {x} {y} 0.0"
            for index, (x, y) in enumerate(coordinates, 1)
        ],
        "STRUCTURE ELEMENTS": tissue_elements,
        "ARTERY ELEMENTS": line_elements,
    }
    return "\n".join(
        f"{name}:\n" + "\n".join(f'  - "{entry}"' for entry in entries)
        for name, entries in sections.items()
    )


def _pressure_table(times_s, pressure_kpa):
    return (
        '  - SYMBOLIC_FUNCTION_OF_SPACE_TIME: "p"\n'
        '  - VARIABLE: 0\n'
        '    NAME: p\n'
        '    TYPE: linearinterpolation\n'
        f'    NUMPOINTS: {len(times_s)}\n'
        f'    TIMES: {times_s}\n'
        f'    VALUES: {pressure_kpa}'
    )


def render_fourc(template, *, size, times_s, arterial_pressure_pa, venous_pressure_pa,
                 cardiac_period_s, time_step_s, steps):
    """Create a 4C deck for the requested grid and covered, nonperiodic time interval."""
    if size not in CELLS_PER_SIDE:
        raise ValueError(f"Unknown lung size {size!r}; choose {', '.join(CELLS_PER_SIDE)}")
    time_step_s = finite(time_step_s)
    cardiac_period_s = finite(cardiac_period_s)
    if time_step_s <= 0 or cardiac_period_s <= 0 or not isinstance(steps, int) or steps < 1:
        raise ValueError("The time step, cardiac period and integer step count must be positive")

    times_s = [finite(time) for time in times_s]
    pascals_per_kpa = UNITS["pressure"]["kPa"]
    arterial = [finite(value) / pascals_per_kpa for value in arterial_pressure_pa]
    venous = [finite(value) / pascals_per_kpa for value in venous_pressure_pa]
    if len(times_s) < 2 or len(arterial) != len(times_s) or len(venous) != len(times_s):
        raise ValueError("Need at least two samples for both pressure histories on the same times")
    if times_s[0] != 0 or any(left >= right for left, right in zip(times_s, times_s[1:])):
        raise ValueError("Pressure sample times must begin at zero and increase strictly")

    final_time_s = finite(time_step_s * steps)
    if final_time_s > times_s[-1] + math.ulp(final_time_s):
        raise ValueError("Pressure histories must cover all 4C time steps")
    # 4C can accumulate dt instead of multiplying by the step number, and its
    # waveform parser has a 1e-14 s endpoint tolerance. Account for roundoff
    # at a covered endpoint while preserving its pressure sample.
    accumulated_time_s = 0.0
    for _ in range(steps):
        accumulated_time_s += time_step_s
    times_s[-1] = max(times_s[-1], final_time_s, accumulated_time_s)

    return Template(template).substitute(
        final_time_s=final_time_s,
        time_step_s=time_step_s,
        steps=steps,
        respiratory_period_s=finite(5 * cardiac_period_s),
        initial_blood_pressure_kpa=arterial[0] / 2 + venous[0] / 2,
        arterial_pressure_table=_pressure_table(times_s, arterial),
        venous_pressure_table=_pressure_table(times_s, venous),
        mesh=_mesh(CELLS_PER_SIDE[size]),
    )
