"""Prepare the M1 wall forcing and publish the ExaBrain VTK series."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil

from demo_runtime import ASSETS, align_pvd, configuration, save
from extract_csv_columns import read_selected, window_records


COLUMNS = ("time_s", "m1_proximal_area_m2", "m1_distal_area_m2")
LENGTH = 0.03003906104054512
REFERENCE = (0.0015045205186691633, 0.0014478324614594048)
WALL_MM = 2
REFERENCE_CELLS = (8, 16, 10)
TINY_CELLS = (2, 8, 3)


def write_annulus(path, cells):
    """Write the tapered UCD annulus with the reference mesh's boundary IDs."""
    radial, circumferential, axial = cells
    layer_size = (radial + 1) * circumferential

    def node(r, theta, z):
        return 1 + z * layer_size + r * circumferential + theta % circumferential

    def face(r, theta, z):
        return (node(r, theta, z), node(r + 1, theta, z),
                node(r + 1, theta + 1, z), node(r, theta + 1, z))

    n_cells = radial * circumferential * axial
    n_faces = 2 * circumferential * (radial + axial)
    with path.open("w") as stream:
        stream.write(f"{layer_size * (axial + 1)} {n_cells + n_faces} 0 0 0\n")
        for z in range(axial + 1):
            fraction = z / axial
            lumen = 1000 * (REFERENCE[0] + fraction * (REFERENCE[1] - REFERENCE[0]))
            for r in range(radial + 1):
                radius = lumen + WALL_MM * r / radial
                for theta in range(circumferential):
                    angle = math.tau * theta / circumferential
                    x, y = radius * math.cos(angle), radius * math.sin(angle)
                    stream.write(f"{node(r, theta, z)} {x:.17g} {y:.17g} {1000 * LENGTH * fraction:.17g}\n")

        element = 0

        def write_element(tag, kind, vertices):
            nonlocal element
            element += 1
            stream.write(f"{element} {tag} {kind} {' '.join(map(str, vertices))}\n")

        for z in range(axial):
            for r in range(radial):
                for theta in range(circumferential):
                    write_element(0, "hex", (*face(r, theta, z), *face(r, theta, z + 1)))
            for r, tag in ((0, 1), (radial, 2)):
                for theta in range(circumferential):
                    write_element(tag, "quad", (node(r, theta, z), node(r, theta + 1, z),
                                                 node(r, theta + 1, z + 1), node(r, theta, z + 1)))
        for z in (0, axial):
            for r in range(radial):
                for theta in range(circumferential):
                    write_element(3, "quad", face(r, theta, z))


def prepare(output, settings, samples, reference_mesh=None):
    case = configuration(settings)
    atlas = json.loads((ASSETS / "cardiosystemic" / case["size"] / "tier.json").read_text())
    ports = atlas["cases"][case["condition"]]["ports"]
    upstream, downstream = (ports[key] for key in ("m1_proximal", "m1_distal"))
    if upstream["vessel_id"] != downstream["vessel_id"] or (upstream["side"], downstream["side"]) != (0, 1):
        raise ValueError("The configured M1 probes must identify both endpoints of the same vessel")

    start, end = case["start_s"], case["end_s"]
    rows = list(window_records(read_selected(samples, set(COLUMNS)), COLUMNS, "time_s", start, end, True))
    if any(row[key] <= 0 for row in rows for key in COLUMNS[1:]):
        raise ValueError("M1 lumen areas must be positive")

    duration = end - start
    frames = max(4, min(24, math.ceil(duration / 0.01)))
    steps_per_frame = max(1, math.ceil(duration / (frames * 0.01)))
    step = duration / (frames * steps_per_frame)
    # The replay reader requires a closed seam. Place it outside the simulated
    # window so the final systemic sample remains part of the actual forcing.
    rows.append({**rows[0], "time_s": duration + step})
    with (output / "forcing.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("time_s", "axial_position_m", "area_m2"))
        for row in rows:
            for position, key in zip((0, LENGTH), COLUMNS[1:], strict=True):
                writer.writerow((row["time_s"], position, row[key]))

    (output / "forcing.csv.reference").write_text(
        f"0 {REFERENCE[0]}\n{LENGTH} {REFERENCE[1]}\n"
    )
    vessel = upstream["vessel_id"]
    # Older saved graphs still wire the reference file directly to the solver.
    use_tiny_mesh = reference_mesh is not None and case["size"] == "tiny"
    cells = TINY_CELLS if use_tiny_mesh else REFERENCE_CELLS
    radial, circumferential, axial = cells
    mesh = output / "perivascular-mesh.inp"
    if use_tiny_mesh:
        write_annulus(mesh, cells)
    elif reference_mesh is not None:
        shutil.copyfile(reference_mesh, mesh)
    (output / "forcing.csv.selection").write_text(
        f'{case["condition"]} {vessel} 0 {LENGTH} {WALL_MM} {radial} {circumferential} {axial} annulus.inp\n'
    )

    template = Path(__file__).with_name("parameters") / "perivascular.prm"
    deck = template.read_text()
    for key, value in {
        "Case": case["condition"],
        "Vessel ID": vessel,
        "Radial cells": radial,
        "Circumferential cells": circumferential,
        "Axial cells": axial,
        "End time": duration,
        "Time step size": step,
        "Time step number output": steps_per_frame,
    }.items():
        deck, count = re.subn(rf"(?m)^(\s*set {re.escape(key)}\s*=\s*).*$",
                              lambda match: match[1] + str(value), deck)
        if count != 1:
            raise ValueError(f"{template}: expected exactly one {key} setting")
    (output / "perivascular-case.prm").write_text(deck)
    with samples.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    save(output / "perivascular-inputs.json", {
        **case, "systemic_csv_sha256": digest, "vessel_id": vessel,
        "source_columns": list(COLUMNS[1:]), "reference_radii_m": list(REFERENCE),
        "axial_length_m": LENGTH, "forcing_period_s": duration + step,
        "time_step_s": step,
        "mesh_cells": {"radial": radial, "circumferential": circumferential, "axial": axial},
    })


def publish(output, manifest, native):
    case = configuration(manifest)
    align_pvd(native, output / "m1-tissue.pvd", native.parent,
              case["start_s"], case["end_s"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "publish"))
    parser.add_argument("output", type=Path)
    parser.add_argument("settings", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("reference_mesh", type=Path, nargs="?")
    args = parser.parse_args()
    arguments = (args.output.resolve(), args.settings.resolve(strict=True),
                 args.source.resolve(strict=True))
    if args.action == "prepare":
        prepare(*arguments, args.reference_mesh and args.reference_mesh.resolve(strict=True))
    else:
        publish(*arguments)
