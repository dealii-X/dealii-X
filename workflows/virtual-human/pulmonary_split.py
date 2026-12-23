"""Run the 4C lung and ExaDG alveolar stages with an explicit deformation handoff."""

import argparse
import csv
import gzip
import importlib.util
import json
from functools import partial
import math
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

import numpy as np

from demo_runtime import ASSETS, configuration, save


def load_adapter():
    script = ASSETS / "pulmonary" / "run.py"
    spec = importlib.util.spec_from_file_location("virtual_human_pulmonary", script)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    if Path("/run/tutorial-pulmonary").is_dir():
        scripts = Path(__file__).resolve().parent
        os.environ.update(
            DEALIIX_MPI=str(scripts / "pulmonary-mpi.sh"),
            FOURC_EXECUTABLE=str(scripts / "solve-fourc.sh"),
            EXADG_ALVEOLAR_EXECUTABLE=str(scripts / "solve-alveolar.sh"),
        )
    return adapter


def solve_lung(adapter, output, request_file):
    request = configuration(request_file)
    case, start, end = (request[key] for key in ("condition", "start_s", "end_s"))
    asset = ASSETS / "pulmonary" / request["size"]
    common = asset.parent / "inputs"
    manifest_path = asset / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    if end > manifest["cases"][case][1]:
        raise ValueError(f"Requested interval exceeds the 4C input for {case}")
    duration = end - start
    steps = max(1, math.ceil(duration / 0.01 - 1e-12))
    dt = duration / steps
    lung = output / "lungs"
    lung.mkdir()
    deck = adapter.fourc_input(manifest, asset, common, case, lung, start, end, dt, steps)
    adapter.execute(adapter.fourc_command(lung), lung, "solver.log")
    frames = adapter.collection(lung / "lung-structure.pvd")
    times = np.asarray([time for time, _ in frames])
    np.testing.assert_allclose(times, np.linspace(0, duration, steps + 1), atol=adapter.TOL, rtol=0)
    times[-1] = duration
    with gzip.open(asset / manifest["geometry_file"], "rt") as stream:
        geometry = json.load(stream)
    sample = manifest["alveolar_sampling"]["cell_index_zero_based"]
    corners = np.asarray(geometry["points_mm"])[geometry["tetrahedra"][sample]]
    gradients = adapter.deformation(frames, corners)
    adapter.publish_collection(output / "lungs-tissue.pvd", zip(times + start, (field for _, field in frames), strict=True), start)
    save(output / "pulmonary-execution.json", {
        **request, "stage": "4C", "assets_manifest": manifest,
        "fourc_deck_sha256": adapter.sha256(deck),
    })
    save(output / "alveolar-deformation.json", {
        "version": 1, "request": request, "manifest_sha256": adapter.sha256(manifest_path),
        "times": times.tolist(), "gradients": gradients.tolist(),
    })


def alveolar_case(adapter, handoff_path):
    handoff = json.loads(handoff_path.read_text())
    if handoff["version"] != 1:
        raise ValueError("Unsupported 4C deformation handoff version")
    request = handoff["request"]
    start, end = float(request["start_s"]), float(request["end_s"])
    if request["condition"] not in ("normal_pressure", "severe_hypertension") or not 0 <= start < end:
        raise ValueError("Invalid 4C deformation case or time interval")
    from demo_runtime import SIZES

    if request["size"] not in SIZES:
        raise ValueError("Unknown 4C deformation mesh size")
    asset = ASSETS / "pulmonary" / request["size"]
    manifest_path = asset / "manifest.json"
    if handoff["manifest_sha256"] != adapter.sha256(manifest_path):
        raise ValueError("4C and ExaDG must use the same pulmonary asset manifest")
    manifest = json.loads(manifest_path.read_text())
    duration = end - start
    steps = max(1, math.ceil(duration / 0.01 - 1e-12))
    dt = duration / steps
    times = np.asarray(handoff["times"], dtype=float)
    gradients = np.asarray(handoff["gradients"], dtype=float)
    np.testing.assert_allclose(times, np.linspace(0, duration, steps + 1), atol=adapter.TOL, rtol=0)
    if gradients.shape != (len(times), 3, 3) or not np.isfinite(gradients).all() or np.any(np.linalg.det(gradients) <= 0):
        raise ValueError("Invalid 4C deformation gradients")
    np.testing.assert_allclose(gradients[0], np.eye(3), atol=adapter.TOL, rtol=0)
    return asset, manifest, start, times, gradients, dt


def prepare_alveolar(adapter, output, handoff_path, template, mesh, *, case_template=False):
    import meshio

    _, manifest, start, times, gradients, dt = alveolar_case(adapter, handoff_path)
    refinements = str(manifest["alveolar_global_refinement_levels"])
    deck = json.loads(template.read_text())
    deck["SpatialResolution"].update(RefineSpaceMin=refinements, RefineSpaceMax=refinements)

    def number(value):
        return format(float(value), ".17g")

    rows = gradients.reshape(-1, 9)
    deck["Application"].update(
        DeformationPathTimes=",".join(map(number, times)),
        DeformationPathGradients=";".join(",".join(map(number, row)) for row in rows),
        EndTime=number(times[-1]),
        TimeStepSize=number(dt),
        OutputInterval=number(dt),
    )
    if case_template:
        deck["Grid"]["FileName"] = "{input:mesh}"
        deck_name = "alveolar-case.template.json"
    else:
        shutil.copyfile(mesh, output / "cell.msh")
        deck_name = "input.json"
    (output / deck_name).write_text(json.dumps(deck, indent=2) + "\n")
    meshio.write(output / "alveolar-cell-mesh.vtu", meshio.read(mesh))
    with (output / "deformation.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time_s", *(f"F{i}{j}" for i in range(1, 4)
                                    for j in range(1, 4)), "J", "time_absolute_s"])
        writer.writerows(
            [*row, number(start + time)]
            for row, time in zip(
                np.column_stack((times, rows, np.linalg.det(gradients))), times, strict=True
            )
        )


def alveolar_frames(adapter, macro_path, times, gradients):
    macro = np.loadtxt(macro_path, ndmin=2)
    if not np.isfinite(macro).all():
        raise ValueError("ExaDG produced non-finite quantities")
    np.testing.assert_allclose(macro[:, 0], times, atol=adapter.TOL, rtol=0)
    np.testing.assert_allclose(macro[:, 2:11], gradients.reshape(-1, 9), atol=1e-8, rtol=0)
    fields = sorted((macro_path.parent / "vtu").glob("cell_*.pvtu"), key=lambda path: int(path.stem.split("_")[-1]))
    if len(fields) != len(times):
        raise ValueError("ExaDG output does not cover the expected deformation frames")
    return fields


def publish_alveolar(adapter, output, history_path, macro_path):
    history = np.genfromtxt(history_path, delimiter=",", names=True)
    times = history["time_s"]
    gradients = np.column_stack([history[f"F{i}{j}"] for i in range(1, 4) for j in range(1, 4)])
    fields = alveolar_frames(adapter, macro_path, times, gradients)
    root = ET.Element("VTKFile", type="Collection", version="0.1", byte_order="LittleEndian")
    collection = ET.SubElement(root, "Collection")
    for time, field in zip(history["time_absolute_s"], fields, strict=True):
        ET.SubElement(collection, "DataSet", timestep=format(time, ".15g"), group="", part="0",
                      file=os.path.relpath(field, output))
    ET.indent(root)
    ET.ElementTree(root).write(output / "alveolar-cell.pvd", encoding="UTF-8", xml_declaration=True)


def solve_alveolar(adapter, output, handoff_path):
    asset, manifest, start, times, gradients, dt = alveolar_case(adapter, handoff_path)

    executable = os.environ.get("EXADG_ALVEOLAR_EXECUTABLE", "exadg-alveolar-hex")
    if shutil.which(executable) is None:
        raise FileNotFoundError(f"Cannot find the pinned ExaDG solver: {executable}")
    cell = output / "alveolar"
    cell.mkdir()
    adapter.exadg_input(asset.parent / "inputs", cell, manifest["alveolar_global_refinement_levels"], times, gradients, dt)
    adapter.execute([*adapter.mpi_command("EXADG", 2), executable, "input.json"], cell, "solver.log")
    fields = alveolar_frames(adapter, cell / "output/cell_macroscopic_quantities.txt", times, gradients)
    adapter.publish_collection(output / "alveolar-cell.pvd", zip(times + start, fields, strict=True), start)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest="stage", required=True)
    for name, run, extra in (
        ("fourc", solve_lung, ()),
        ("exadg", solve_alveolar, ()),
        ("prepare-exadg", prepare_alveolar, ("template", "mesh")),
        ("prepare-exadg-case", partial(prepare_alveolar, case_template=True), ("template", "mesh")),
        ("publish-exadg", publish_alveolar, ("macro",)),
    ):
        command = stages.add_parser(name)
        command.add_argument("output", type=Path)
        command.add_argument("input", type=Path)
        for field in extra:
            command.add_argument(field, type=Path)
        command.set_defaults(run=run, extra=extra)
    args = parser.parse_args()
    args.run(load_adapter(), args.output.resolve(), args.input.resolve(strict=True),
             *(getattr(args, field).resolve(strict=True) for field in args.extra))


if __name__ == "__main__":
    main()
