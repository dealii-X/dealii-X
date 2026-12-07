#!/usr/bin/env python3
"""Stage adapters for MOX, ADAN56 and Lung3D."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from alveolar_replay import replay_site, write_bundle

CAMPAIGN = Path("/campaign")
LUNGS = CAMPAIGN / "lungs/4c-lung-deform-fixednu.55c0jsl6"
PULMONARY = Path("/opt/vh-sources/lung/integration")
ADAN56_MESH = Path("/opt/vh-sources/adan56/network.vtk")
CASES = {
    "normal_pressure": ("electromechanics.csv", "normoteso", 8.0, 0.8),
    "severe_hypertension": ("electromechanics_SH_severe.csv", "iperteso", 11.636, 8 / 11),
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
    member, _, end_time, period = CASES[case]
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


def copy_checked(source, destination, expected):
    shutil.copyfile(verify(source, expected), destination)


def systemic_inputs(output, mox_file):
    sys.path.insert(0, str(PULMONARY))
    from dealiix.mox import cardiac_inputs

    profile = data(mox_file)
    receipt = cardiac_inputs(Path(profile["history"]).parent, profile["case"], output)
    (output / "network").mkdir()
    shutil.copyfile(ADAN56_MESH, output / "network/network.vtk")
    template = PULMONARY / "examples/heart_circulation/parameters/adan56.prm.in"
    # The solver writes the PVD and terminal table in its own stage directory.
    parameters = (template.read_text().replace("@DATA_DIR@/output", "output")
                  .replace("@DATA_DIR@", str(output.resolve()))
                  .replace("@REFINEMENTS@", "3")
                  .replace("@FINAL_TIME@", format(receipt["time_end_s"], ".12g"))
                  .replace("@OUTPUT_INTERVAL@", "0.01"))
    (output / "adan56.prm").write_text(parameters)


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
    pressure_tables = 0
    for key, section in deck.items():
        if not key.startswith("FUNCT") or not isinstance(section, list):
            continue
        variables = [item for item in section if isinstance(item, dict) and "TIMES" in item]
        if variables:
            if key in template:
                raise ValueError(f"Pressure function {key} already set in template")
            pressure_tables += 1
            template[key] = section
    if pressure_tables != 2:
        raise ValueError(f"Expected arterial and venous pressure tables, found {pressure_tables}")
    (output / "lung.4C.yaml").write_text(yaml.safe_dump(template, sort_keys=False, width=100000))


def check_pilot(lung_pvd, grid, labels):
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
    print(
        f"4C pilot validated: {len(times) - 1} steps, final time {times[-1]:g} s. "
        "Mesh motion, blood fraction and deformation checks passed.",
        flush=True,
    )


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
        campaign_case = CASES[profile["case"]][1]
        respiratory_period = 5 * profile["period_s"]
        # Post-process a private view. The complete native simulation may be
        # shared by readers that selected the same cached generation.
        results = root / "results"
        results.mkdir()
        for source in native.iterdir():
            if source.name != "analysis":
                (results / source.name).symlink_to(source)
        extract(mesh, results, campaign_case, respiratory_period)
        shutil.copyfile(results / "analysis/gas_balance.csv", output / "gas_balance.csv")
        write_bundle(output / "alveolar-replay.zip", results / "analysis", profile["case"],
                     campaign_case, respiratory_period)


def alveolar_transfer(output, bundle, parameters):
    with tempfile.TemporaryDirectory() as directory:
        workdir = Path(directory)
        replay = workdir / "cell"
        case, campaign_case, lobe, cell = replay_site(bundle, data(parameters), workdir, output)
        run(sys.executable, LUNGS / "prepare_alveolar.py", replay, "--case", campaign_case,
            "--history", output / "local_F_all_times.csv", "--selection", output / "selection.json",
            "--lobe", lobe)
        generated = ("input.json", "cell.msh")
        for name in generated:
            shutil.copyfile(replay / name, output / name)
        provenance = {
            "case": case,
            "lobe": int(lobe),
            "reference_RAS": cell,
            "inputs_sha256": {bundle.name: sha(bundle), parameters.name: sha(parameters)},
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
    elif action == "systemic-inputs":
        systemic_inputs(output, remaining[0])
    elif action == "lung3d":
        lung3d(output)
    elif action == "lung-grid":
        lung_grid(output, remaining[0])
    elif action == "pulmonary-mox":
        profile = data(remaining[0])
        selection = data(remaining[2])["runselection"]["value"]
        mode = {"pilot": "pilot", "full run": "full"}[selection]
        print(f"Preparing 4C mode: {selection}", flush=True)
        pulmonary_inputs(profile["case"], output, Path(profile["history"]), Path(profile["legend"]),
                         remaining[1], mode)
    elif action == "pilot":
        check_pilot(*remaining)
    elif action == "lung-history":
        lung_history(data(remaining[0]), output, *remaining[1:])
    elif action == "alveolar-transfer":
        alveolar_transfer(output, *remaining)
    else:
        parser.error(f"unknown stage: {action}")


if __name__ == "__main__":
    main()
