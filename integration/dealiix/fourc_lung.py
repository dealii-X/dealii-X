"""Render the mixed-dimensional 4C lung case using SI pressure histories."""

import math
from string import Template

from .contracts import UNITS, finite

CELLS_PER_SIDE = {"tiny": 5, "small": 10, "medium": 15}
ANATOMICAL_NETWORKS = ("artery", "vein", "airway")

# Keep the three original 1D trees and their coupling sites fixed under refinement.
# Each tree has one exterior node, one junction and two tissue terminals.
NETWORKS = (
    (3, ((0, 0.5), (0, 0.4), (-0.25, 0.35), (0.25, 0.35))),  # artery
    (3, ((0, -0.5), (0, -0.45), (-0.25, -0.45), (0.25, -0.45))),  # vein
    (4, ((-0.5, 0), (-0.4, 0), (-0.35, 0.25), (-0.35, -0.25))),  # airway
)
NETWORK_INITIAL_CONDITIONS = """DESIGN LINE INITIAL FIELD CONDITIONS:
  - E: 1
    FIELD: "ScaTra"
    FUNCT: 3
  - E: 2
    FIELD: "ScaTra"
    FUNCT: 7
"""


def _mesh_sections(sections):
    return "\n".join(
        f"{name}:\n" + "\n".join(f'  - "{entry}"' for entry in entries)
        for name, entries in sections.items()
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

    return _mesh_sections({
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
    })


def _anatomical_mesh(geometry):
    coordinates = list(geometry["points_mm"])
    tissue_nodes = len(coordinates)
    tetrahedra = geometry["tetrahedra"]
    points = []
    lines = []
    line_elements = []
    next_terminal = 4
    for group, name in enumerate(ANATOMICAL_NETWORKS, 1):
        tree = geometry["trees"][name]
        start = len(coordinates) + 1
        coordinates.extend(tree["points_mm"])
        roots = tree["roots"] if "roots" in tree else [tree["root"]]
        if not roots or not tree["terminals"]:
            raise ValueError(f"Expected at least one {name} root and one terminal")
        points.extend(f"NODE {start + root} DNODE {group}" for root in roots)
        points.extend(f"NODE {start + tip} DNODE {tag}"
                      for tag, tip in enumerate(tree["terminals"], next_terminal))
        next_terminal += len(tree["terminals"])
        material = 4 if name == "airway" else 3
        initial_field = 2 if name == "airway" else 1
        lines.extend(f"NODE {node} DLINE {initial_field}"
                     for node in range(start, len(coordinates) + 1))
        for (a, b), radius in zip(tree["edges"], tree["radii_mm"], strict=True):
            element_id = len(tetrahedra) + len(line_elements) + 1
            line_elements.append(
                f"{element_id} ART LINE2 {start + a} {start + b} MAT {material} GP 3 "
                f"TYPE PressureBased DIAM {2 * radius}"
            )

    return _mesh_sections({
        "DNODE-NODE TOPOLOGY": points,
        "DLINE-NODE TOPOLOGY": lines,
        "DSURF-NODE TOPOLOGY": [f"NODE {index + 1} DSURFACE 1"
                                for index in geometry["air_boundary"]],
        "DVOL-NODE TOPOLOGY": [f"NODE {index} DVOL 1" for index in range(1, tissue_nodes + 1)],
        "NODE COORDS": [f"NODE {index} COORD {x} {y} {z}"
                        for index, (x, y, z) in enumerate(coordinates, 1)],
        "STRUCTURE ELEMENTS": [
            f"{index} SOLIDPORO_PRESSURE_BASED TET4 {a + 1} {b + 1} {c + 1} {d + 1} "
            "MAT 2 KINEM nonlinear TYPE PoroMultiReac"
            for index, (a, b, c, d) in enumerate(tetrahedra, 1)
        ],
        "ARTERY ELEMENTS": line_elements,
    })


def _coupling_conditions(blood_count, airway_count, *, scalar, blood_flow_penalty=1000):
    entries = []
    for index in range(blood_count + airway_count):
        airway = index >= blood_count
        entries.append(f"  - E: {index + 4}")
        if airway:
            entries.append('    COUPLING_TYPE: "AIRWAY"')
        if scalar:
            entries.extend(("    NUMDOF: 2", "    COUPLEDDOF_REDUCED: [1, 2]",
                            f"    COUPLEDDOF_PORO: {'[1, 3]' if airway else '[2, 4]'}",
                            f"    PENALTY: {1000 if airway else 100}"))
        else:
            entries.extend(("    NUMDOF: 1", "    COUPLEDDOF_REDUCED: [1]",
                            f"    COUPLEDDOF_PORO: {'[1]' if airway else '[3]'}",
                            f"    PENALTY: {100000 if airway else blood_flow_penalty}"))
    return "\n".join(entries)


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
                 cardiac_period_s, time_step_s, steps, geometry=None):
    """Create a 4C deck for the requested grid and covered, nonperiodic time interval."""
    if geometry is None and size not in CELLS_PER_SIDE:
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

    dimension = 2 if geometry is None else 3
    terminal_counts = [2, 2, 2] if geometry is None else [
        len(geometry["trees"][name]["terminals"]) for name in ANATOMICAL_NETWORKS
    ]
    artery, vein, airway = terminal_counts
    return Template(template).substitute(
        title="Synthetic lung exchange" if geometry is None else "Segmentation-derived lung exchange",
        dimension=dimension,
        air_entity="LINE" if geometry is None else "SURF",
        air_entity_id=4 if geometry is None else 1,
        tissue_entity="SURF" if geometry is None else "VOL",
        solid_constraint_mask=[1] * dimension,
        solid_constraint_values=[0] * dimension,
        network_initial_conditions="" if geometry is None else NETWORK_INITIAL_CONDITIONS,
        flow_coupling_conditions=_coupling_conditions(
            artery + vein, airway, scalar=False,
            blood_flow_penalty=300 if geometry is not None and size == "large" else 1000,
        ),
        scalar_coupling_conditions=_coupling_conditions(artery + vein, airway, scalar=True),
        global_residual_tolerance="1e-8" if geometry is None else "1e-5",
        scalar_artificial_diffusion="false" if geometry is None else "true",
        final_time_s=final_time_s,
        time_step_s=time_step_s,
        steps=steps,
        respiratory_period_s=finite(5 * cardiac_period_s),
        initial_blood_pressure_kpa=arterial[0] / 2 + venous[0] / 2,
        arterial_pressure_table=_pressure_table(times_s, arterial),
        venous_pressure_table=_pressure_table(times_s, venous),
        mesh=_mesh(CELLS_PER_SIDE[size]) if geometry is None else _anatomical_mesh(geometry),
    )
