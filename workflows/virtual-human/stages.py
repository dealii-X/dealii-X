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
PLATFORM = Path("/opt/vh-sources/platform/tools/orchestrator/examples/circulation")
PULMONARY = Path("/opt/vh-sources/lung/integration")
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


def mox(output):
    sys.path.insert(0, str(PULMONARY))
    from dealiix.mox import catalog, verified_file

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        download(ASSETS, root / "assets.zip")
        members = [entry["filename"] for entry in catalog()["cases"].values()] + [LEGEND]
        with zipfile.ZipFile(root / "assets.zip") as archive:
            for name in members:
                with archive.open(name) as source, (root / name).open("wb") as target:
                    shutil.copyfileobj(source, target)
                shutil.copyfile(verified_file(root, name), output / name)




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
    files = data(Path(__file__).with_name("assets.json"))["pulmonary"]["files"]
    mesh = LUNGS / "large.json"
    copy_checked(mesh, output / "large.json", files[str(mesh.relative_to(CAMPAIGN))])
    copy_checked(lobar_mask, output / "lobe.nii.gz", files["lung3d-source/lobe.nii.gz"])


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
            if key in template:
                raise ValueError(f"Duplicate pressure function {key}")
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


def lung_history(case, output, lung_pvd, grid, labels):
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
        end_time = math.floor(CASES[case][3] * 100 + 1e-9) / 100
        if not times or not math.isclose(times[-1], end_time, abs_tol=1e-10):
            raise ValueError("4C structural history did not reach its declared end time")
        extract(mesh, native, CASES[case][1], 5 * CASES[case][4])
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
    parser.add_argument("arguments", nargs="*")
    args = parser.parse_args()
    stage, *rest = args.arguments
    case, output = stage, Path(rest.pop(0))
    remaining = [Path(arg) for arg in rest]
    action = args.stage
    if action == "mox":
        mox(output)
    elif action == "qav":
        run(sys.executable, PLATFORM / "filter_mox.py", remaining[0], output / "inflow.csv")
    elif action == "lung3d":
        lung3d(output)
    elif action == "lung-grid":
        lung_grid(output, remaining[0])
    elif action == "pulmonary":
        pulmonary_inputs(case, output, *remaining[:3], rest[3])
    elif action == "pilot":
        check_pilot(output, *remaining)
    elif action == "lung-history":
        lung_history(case, output, *remaining)
    elif action == "alveolar-transfer":
        alveolar_transfer(case, output, *remaining[:2], rest[2])
    else:
        parser.error(f"unknown stage: {action}")


if __name__ == "__main__":
    main()
