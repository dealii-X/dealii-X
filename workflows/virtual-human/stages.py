#!/usr/bin/env python3
"""Stage adapters for the tracked MOX v3, IRCAD11, ExaBrain and Lung3D cases."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

CAMPAIGN = Path("/campaign")
LUNGS = CAMPAIGN / "lungs/4c-lung-deform-fixednu.55c0jsl6"
LIVER = CAMPAIGN / "liver/small-ircad11"
PLATFORM = Path("/opt/vh-sources/platform/tools/orchestrator/examples/circulation")
PULMONARY = Path("/opt/vh-sources/lung/integration")
BRAIN = Path("/opt/vh-sources/brain/examples/adavn")
CASES = {
    "normal_pressure": ("electromechanics.csv", "normoteso", "physiological", 8.0, 0.8),
    "severe_hypertension": ("electromechanics_SH_severe.csv", "iperteso", "severe", 11.636, 8 / 11),
}
LUNG3D = "https://zenodo.org/api/records/20114109/files/lung3d_00002_00333.zip/content"
ASSETS = "https://github.com/dealii-X/dealii-X/releases/download/assets/assets.zip"
LEGEND = "4_chambers_electromechanics_legend.md"


def data(path):
    return json.loads(path.read_text())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, expected):
    if sha(path) != expected:
        raise ValueError(f"{path}: SHA-256 differs from the frozen campaign")
    return path


def run(*argv, **kwargs):
    subprocess.run(argv, check=True, **kwargs)


def download(url, output):
    run("curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
        "--max-time", "1800", "--output", output, url)


def mox(output, parameters):
    sys.path.insert(0, str(PULMONARY))
    from dealiix.mox import verified_file

    selection = data(parameters)["condition"]["value"]
    case = {"baseline": "normal_pressure", "hypertension": "severe_hypertension"}[selection]
    member, _, _, end_time, period = CASES[case]
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        download(ASSETS, root / "assets.zip")
        with zipfile.ZipFile(root / "assets.zip") as archive:
            for name in (member, LEGEND):
                with archive.open(name) as source, (root / name).open("wb") as target:
                    shutil.copyfileobj(source, target)
                shutil.copyfile(verified_file(root, name), output / name)
    (output / "mox.json").write_text(json.dumps({
        "case": case,
        "history": str(output / member),
        "legend": str(output / LEGEND),
        "end_time_s": end_time,
        "period_s": period,
    }, indent=2) + "\n")


def reference_adavn(case):
    return CAMPAIGN / "adavn" / case / "adavn_full"


def copy_checked(source, destination, expected):
    shutil.copyfile(verify(source, expected), destination)


def rewrite_prm(template, target, edits):
    remaining = dict(edits)
    scope, lines = [], []
    for line in template.read_text().splitlines():
        content = line.split("#", 1)[0].strip()
        if content.startswith("subsection "):
            scope.append(content.removeprefix("subsection "))
        elif content == "end":
            scope.pop()
        elif content.startswith("set "):
            name = content.removeprefix("set ").split("=", 1)[0].strip()
            key = (*scope, name)
            if key in remaining:
                indent = line[:len(line) - len(line.lstrip())]
                line = f"{indent}set {name} = {remaining.pop(key)}"
        lines.append(line)
    if scope or remaining:
        raise ValueError(f"{template}: failed to relocate parameter fields {remaining}")
    target.write_text("\n".join(lines) + "\n")


def adavn_grid(case, output):
    source = reference_adavn(case)
    receipt = data(source / "provenance.json")
    for name in ("adavn_full.vtk", "connections.csv", "mapping.json"):
        key = f"network/{name}"
        copy_checked(source / key, output / name, receipt["inputs_sha256"][key])


def adavn_parameters(case, output, inflow, mesh, connections):
    source = reference_adavn(case)
    prm = verify(source / "parameters.prm", data(source / "provenance.json")["parameters_sha256"])
    options = {
        "Vtk file path for mesh input": mesh,
        "Terminal connections CSV file": connections,
        "Inflow CSV file": inflow,
        "Output directory": "output",
    }
    rewrite_prm(prm, output / "adavn.prm",
                {("MetricFlowSystem<1, 3>", key): value for key, value in options.items()})


def adavn_inputs(output, mox_file):
    profile = data(mox_file)
    adavn_grid(profile["case"], output)
    inflow = output / "inflow.csv"
    run(sys.executable, PLATFORM / "filter_mox.py", profile["history"], inflow)
    adavn_parameters(profile["case"], output, inflow, output / "adavn_full.vtk",
                     output / "connections.csv")
    (output / "adavn-inputs.json").write_text(json.dumps({
        **profile,
        "mesh": str(output / "adavn_full.vtk"),
        "mapping": str(output / "mapping.json"),
    }, indent=2) + "\n")


def adavn_results(output, input_file, terminals, pvd):
    (output / "adavn-results.json").write_text(json.dumps({
        **data(input_file), "terminals": str(terminals), "pvd": str(pvd),
    }, indent=2) + "\n")


def liver_grid(output):
    # The archived CCO calibration fixes the topology and constant radii of #502.
    with (LIVER / "BUNDLE_SHA256SUMS").open() as manifest:
        entries = [line.split(maxsplit=1) for line in manifest if "  common/" in line]
    selected = 0
    for digest, name in entries:
        name = name.strip()
        if name == "common/liver.msh" or name.startswith("common/network/"):
            path = output / Path(name).relative_to("common")
            path.parent.mkdir(parents=True, exist_ok=True)
            copy_checked(LIVER / name, path, digest)
            selected += 1
    if selected != 27:
        raise ValueError(f"Expected tissue mesh, archive manifest and 25 parts; got {selected} files")
    # File node anchors the archive directory used by the downstream solver.
    (output / "liver-grid.sha256").write_text("".join(
        f"{sha(path)}  {path.relative_to(output)}\n"
        for path in sorted(output.rglob("*")) if path.is_file()
    ))


def liver_parameters(case, output, arterial, cava, mesh_receipt):
    directory = mesh_receipt.parent
    for line in mesh_receipt.read_text().splitlines():
        digest, name = line.split("  ", 1)
        verify(directory / name, digest)
    flow = "MetricFlowSystem<1, 3>"
    coupling = "MetricFlowX coupling"
    edits = {
        ("Elastodynamics", "Domain", "Grid generator"): directory / "liver.msh",
        ("Elastodynamics", "Output directory"): "solid",
        (flow, "Inflow CSV file"): arterial,
        (flow, "Vtk file path for mesh input"): "",
        (flow, "Output directory"): "flow",
        (coupling, "Archived network", "Directory"): directory / "network",
        (coupling, "Archived network", "Venous pressure CSV file"): cava,
        (coupling, "Flow history directory"): "flow-history",
    }
    rewrite_prm(LIVER / case / "original_metadata/parameters.prm", output / "liver.prm", edits)
    rewrite_prm(Path("/opt/ircad11-runtime/templates") / f"{case}.prm",
                output / "liver-startup.prm", edits)


def brain_beat(end_time, period, pvd, grid, mapping, template):
    """Use ExaBrain's checked cell reader on the newly simulated ADAVN frames."""
    sys.path.insert(0, str(BRAIN))
    import numpy as np
    from prepare import selection, source_segment, vtu_profile

    _, vessel, start, end, *_ = selection(template)
    # source_segment resolves the original mesh layout. Files here are the
    # hash-verified DAG inputs, independently of the newly generated output.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "network").mkdir()
        (root / "network/adavn_full.vtk").symlink_to(grid)
        (root / "network/mapping.json").symlink_to(mapping)
        names = {name: sha(root / name) for name in ("network/adavn_full.vtk", "network/mapping.json")}
        segment, _ = source_segment(root, {"inputs_sha256": names}, vessel)
    pvd = pvd.resolve()
    frames = ET.parse(pvd).findall(".//DataSet")
    times = np.array([float(frame.attrib["timestep"]) for frame in frames])
    if (len(times) < 2 or not np.isfinite(times).all() or times[0] != 0
            or not math.isclose(times[-1], end_time, abs_tol=1e-10)
            or not ((np.diff(times) > 0) & (np.diff(times) <= 0.01 + 1e-10)).all()):
        raise ValueError("Incomplete or unordered 0.01 s ADAVN history")
    beat = math.floor((end_time + 1e-10) / period)
    first, last = (beat - 1) * period, min(beat * period, times[-1])
    i, j = np.searchsorted(times, first, side="right") - 1, np.searchsorted(times, last)
    positions, profiles = None, []
    for frame in frames[i:j + 1]:
        pvtu = pvd.parent / frame.attrib["file"]
        parts = [pvd.parent / part.attrib["Source"] for part in ET.parse(pvtu).findall(".//Piece")]
        hashes = {part.name: sha(part) for part in parts}
        axial, area = vtu_profile(pvtu, pvd.parent, hashes, 8, vessel, segment)
        if positions is not None and not np.array_equal(positions, axial):
            raise ValueError("ADAVN axial grid changes during the selected beat")
        positions = axial
        profiles.append(area)
    if not positions[0] < start < end < positions[-1]:
        raise ValueError("ADAVN brain section is outside the lumen segment")
    section = np.r_[start, positions[(positions > start) & (positions < end)], end]
    sample = times[i:j + 1]
    full = np.r_[first, sample[(sample > first) & (sample < last)], last]
    area = np.array([np.interp(section, positions, profile) for profile in profiles])
    area = np.stack([np.interp(full, sample, column) for column in area.T], axis=1)
    seam = np.abs(area[-1] - area[0])
    if not ((seam <= 0.005 * area[0]) & (seam <= 0.05 * np.ptp(area, axis=0))).all():
        raise ValueError("ADAVN periodic seam exceeds the ExaBrain v3 tolerances")
    area[-1] = area[0]
    phase = full - first
    phase[-1] = period
    return phase, section - start, area


def brain_inputs(output, vessel_data):
    sys.path.insert(0, str(BRAIN))
    import numpy as np
    from annulus import write_annulus
    from prepare import selection, write_csv

    case = vessel_data["case"]
    source = CAMPAIGN / "brain" / CASES[case][2] / "case.prm"
    _, vessel, start, end, thickness, nr, nt, nz, mesh, forcing = selection(source)
    pvd, grid, mapping = (Path(vessel_data[key]) for key in ("pvd", "mesh", "mapping"))
    time, axial, area = brain_beat(vessel_data["end_time_s"], vessel_data["period_s"],
                                  pvd, grid, mapping, source)
    ref_axial, reference = np.loadtxt(CAMPAIGN / "brain/reference_radius.csv", delimiter=",",
                                    skiprows=1, unpack=True)
    if axial.shape != ref_axial.shape or not np.allclose(axial, ref_axial, rtol=0, atol=1e-12):
        raise ValueError("ADAVN output does not match the archived reference section")
    write_annulus(output / mesh, axial, reference, thickness, nr, nt, nz)
    write_csv(output / forcing, ("time_s", "axial_position_m", "area_m2"),
              ((t, s, a) for t, row in zip(time, area) for s, a in zip(axial, row)))
    write_csv(output / "reference_radius.csv", ("axial_position_m", "radius_m"), zip(axial, reference))
    (output / (forcing + ".selection")).write_text(
        " ".join(map(str, (case, vessel, start, end, thickness, nr, nt, nz, mesh))) + "\n"
    )
    rewrite_prm(source, output / "brain.prm", {("global", "input directory"): output})


def lung3d(output):
    sys.path.insert(0, str(PULMONARY))
    from dealiix.lung3d import CASE, SOURCE_SHA256

    snapshot = CAMPAIGN / "lung3d-source"
    if snapshot.is_dir():
        for name, digest in SOURCE_SHA256.items():
            filename = f"{name}.nii.gz"
            copy_checked(snapshot / filename, output / filename, digest)
        return

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        download(LUNG3D, root / "lung3d.zip")
        with zipfile.ZipFile(root / "lung3d.zip") as archive:
            for name, digest in SOURCE_SHA256.items():
                filename = f"{name}.nii.gz"
                with archive.open(f"{CASE}/{filename}") as source, (output / filename).open("wb") as target:
                    shutil.copyfileobj(source, target)
                verify(output / filename, digest)


def lung_grid(output, lobar_mask):
    source = LUNGS / "normoteso/provenance.json"
    provenance = data(source)["geometry"]
    copy_checked(LUNGS / "large.json", output / "large.json", provenance["sha256"])
    copy_checked(lobar_mask, output / "lobe.nii.gz",
                 provenance["original_nifti_sha256"]["lobe"])


def pulmonary_inputs(case, output, mox_csv, legend, grid, mode):
    sys.path.insert(0, str(PULMONARY))
    from dealiix.pulmonary_workflow import prepare
    import yaml

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / CASES[case][0]).symlink_to(mox_csv)
        (root / LEGEND).symlink_to(legend)
        prepare(root, case, "large", root / "deck", 0.01, geometry_path=grid)
        deck = yaml.safe_load((root / "deck/lung.4C.yaml").read_text())
        shutil.copyfile(root / "deck/boundary_pressures.csv", output / "boundary_pressures.csv")

    # The tracked corrected deck fixes the blood fraction at the three nodes
    # where the surface air pressure and volume blood constraints overlap.
    template = yaml.safe_load((LUNGS / CASES[case][1] / mode / "lung.4C.yaml").read_text())
    for key, section in deck.items():
        if not key.startswith("FUNCT") or not isinstance(section, list):
            continue
        variables = [item for item in section if isinstance(item, dict) and "TIMES" in item]
        if variables:
            if key not in template:
                raise ValueError(f"Missing tracked pressure function {key}")
            template[key] = section
    (output / "lung.4C.yaml").write_text(yaml.safe_dump(template, sort_keys=False, width=100000))


def check_pilot(output, lung_pvd, grid, labels):
    sys.path.insert(0, str(LUNGS))
    from analyze import Mesh, series
    import numpy as np

    native = lung_pvd.parent
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "large.json").symlink_to(grid)
        (root / "lobe.nii.gz").symlink_to(labels)
        mesh = Mesh(root)
        porofluid = series(native, "porofluid")
        structure = series(native, "structure")
        times = sorted(structure)
        if times != sorted(porofluid) or len(times) != 21 or not math.isclose(times[-1], 0.2):
            raise ValueError("4C pilot does not cover 0 to 0.20 s")
        for t in times:
            displacement, _ = mesh.nodal(structure[t], "displacement")
            ale, _ = mesh.nodal(porofluid[t], "ale-displacement")
            fraction, _ = mesh.nodal(porofluid[t], "phi_2")
            _, determinants = mesh.gradients(displacement)
            if (not np.isfinite(determinants).all() or np.min(determinants) <= 0
                    or not np.allclose(fraction, 0.1, rtol=0, atol=1e-10)
                    or np.max(np.abs(ale - displacement)) > 1e-8 * max(1, np.max(abs(displacement)))):
                raise ValueError(f"Pilot validation failed at {t} s")
    (output / "pilot-accepted.json").write_text(json.dumps({"steps": 20, "end_s": times[-1]}) + "\n")


def lung_history(profile, output, lung_pvd, grid, labels):
    sys.path.insert(0, str(LUNGS))
    from analyze import Mesh, series
    from postprocess import extract

    native = lung_pvd.parent
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "large.json").symlink_to(grid)
        (root / "lobe.nii.gz").symlink_to(labels)
        mesh = Mesh(root)
        times = sorted(series(native, "structure"))
        end_time = math.floor(profile["end_time_s"] * 100 + 1e-9) / 100
        if not times or not math.isclose(times[-1], end_time, abs_tol=1e-10):
            raise ValueError("4C structural history did not reach its declared end time")
        extract(mesh, native, CASES[profile["case"]][1], 5 * profile["period_s"])
        for name in ("local_F_all_times.csv", "selection.json", "gas_balance.csv"):
            shutil.copyfile(native / "analysis" / name, output / name)


def alveolar_transfer(case, output, history, selection, lobe):
    with tempfile.TemporaryDirectory() as directory:
        replay = Path(directory) / "cell"
        run(sys.executable, LUNGS / "prepare_alveolar.py", replay, "--case", CASES[case][1],
            "--history", history, "--selection", selection, "--lobe", lobe)
        generated = ("input.json", "cell.msh")
        for name in generated:
            shutil.copyfile(replay / name, output / name)
        provenance = {
            "case": case,
            "lobe": int(lobe),
            "reference_RAS": data(selection)["cells"][lobe],
            "inputs_sha256": {path.name: sha(path) for path in (history, selection)},
            "generated_sha256": {name: sha(output / name) for name in generated},
        }
        (output / "transfer.json").write_text(json.dumps(provenance, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage")
    parser.add_argument("output", type=Path)
    parser.add_argument("arguments", nargs="*")
    args = parser.parse_args()
    output, rest = args.output, args.arguments
    remaining = [Path(arg) for arg in rest]
    action = args.stage
    if action == "mox":
        mox(output, remaining[0])
    elif action == "adavn-inputs":
        adavn_inputs(output, remaining[0])
    elif action == "adavn-results":
        adavn_results(output, *remaining)
    elif action == "liver-grid":
        liver_grid(output)
    elif action == "hepatic":
        profile = data(remaining[0])
        run(sys.executable, PLATFORM / "filter_adavn.py", profile["terminals"], output / "inlet_ha.csv",
            output / "ivc_pressure.csv", str(profile["end_time_s"]))
        (output / "liver-profile.json").write_text(json.dumps({"case": profile["case"]}) + "\n")
    elif action == "liver-parameters":
        liver_parameters(data(remaining[0])["case"], output, *remaining[1:])
    elif action == "brain":
        brain_inputs(output, data(remaining[0]))
    elif action == "lung3d":
        lung3d(output)
    elif action == "lung-grid":
        lung_grid(output, remaining[0])
    elif action == "pulmonary":
        profile = data(remaining[0])
        pulmonary_inputs(profile["case"], output, Path(profile["history"]), Path(profile["legend"]),
                         remaining[1], rest[2])
    elif action == "pilot":
        check_pilot(output, *remaining)
    elif action == "lung-history":
        lung_history(data(remaining[0]), output, *remaining[1:])
    elif action == "alveolar-transfer":
        alveolar_transfer(data(remaining[0])["case"], output, *remaining[1:3], rest[3])
    else:
        parser.error(f"unknown stage: {action}")


if __name__ == "__main__":
    main()
