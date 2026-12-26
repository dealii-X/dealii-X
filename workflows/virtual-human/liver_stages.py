#!/usr/bin/env python3
"""Prepare and inspect the inputs and outputs of the native liver executable."""

import argparse
import csv
import importlib.util
import json
from pathlib import Path
import re
import shutil

from demo_runtime import ASSETS, align_pvd, configuration


def adapter():
    path = ASSETS / "liver" / "run.py"
    spec = importlib.util.spec_from_file_location("liver_asset_adapter", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load the liver asset adapter at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def anatomy(output, settings):
    """Select the scientific tier and publish the exact solver inputs."""
    from meshio import read, write

    reference = adapter()
    request = configuration(settings)
    root = (ASSETS / "liver").resolve(strict=True)
    tier = root / request["size"]
    config = json.loads((tier / "tier.json").read_text())

    def selected(path):
        source = (tier / path).resolve(strict=True)
        if not source.is_relative_to(root):
            raise ValueError(f"{path}: selected liver asset is outside {root}")
        return source

    mesh, vascular = (selected(config[key]) for key in ("mesh", "network"))
    if reference.digest(mesh) != config["mesh_sha256"]:
        raise ValueError(f"{mesh}: mesh differs from the selected tier")
    if reference.digest(vascular / "manifest") != config["network_manifest_sha256"]:
        raise ValueError(f"{vascular}: vascular manifest differs from the selected tier")
    deck = selected(config["decks"][request["condition"]])
    shutil.copyfile(mesh, output / "liver.msh")
    shutil.copytree(vascular, output / "vascular", dirs_exist_ok=True)
    shutil.copyfile(deck, output / "liver-template.prm")
    write(output / "liver-anatomy.vtu", read(mesh))
    reference.payload(output / "liver-case.json", {
        **request,
        "model": config["model"],
        "solid_global_refinement": config["solid_global_refinement"],
        "reference_mpi_ranks": config["mpi_ranks"],
        "mesh_sha256": config["mesh_sha256"],
        "network_manifest_sha256": config["network_manifest_sha256"],
        "source_deck_sha256": reference.digest(deck),
    })


def boundary(output, case, systemic):
    """Project the systemic channels onto the liver clock without changing sign."""
    reference = adapter()
    request = configuration(case)
    trace = reference.source_window(systemic, request["start_s"], request["end_s"])
    reference.write_trace(output / "inlet_ha.csv", "flow_m3_s", trace, 1)
    reference.write_trace(output / "ivc_pressure.csv", "pressure_Pa", trace, 2)


def parameter_deck(case, template, ivc_pressure, mesh, vascular, inflow, venous):
    """Set the selected case, time window and initial pressure in the deck."""
    reference = adapter()
    request = configuration(case)
    detail = json.loads(case.read_text())
    deck = template.read_text()
    start = request["start_s"]
    if start:
        pattern = r"(?m)(^\s*subsection Robin boundary\s*\n\s*set Function expression\s*=)([^\n]+)"
        deck, count = re.subn(
            pattern, lambda m: m[1] + re.sub(r"\bt\b", f"(t+{start:.17g})", m[2]), deck,
        )
        if count != 1:
            raise ValueError("Expected one time-dependent Robin boundary")
    duration = request["end_s"] - start
    with ivc_pressure.open(newline="") as stream:
        pressure = float(next(csv.DictReader(stream))["pressure_Pa"])
    bindings = {
        "Grid generator": (mesh,),
        "Initial refinement": (detail["solid_global_refinement"],),
        "Output directory": ("solid", "flow"),
        "Inflow CSV file": (inflow,),
        "Venous pressure CSV file": (venous,),
        "Venous pressure": (f"{pressure:.17g}",),
        "Initial time": (0,),
        "Final time": (f"{duration:.17g}",),
        "Time interval between each output": (f"{min(0.005, duration):.17g}",),
        "Directory": (vascular,),
        "Flow history directory": ("flow-history",),
        "Maximum order of BDF": (1,),
    }
    for key, values in bindings.items():
        deck = reference.replace_setting(deck, key, *values)
    return deck


def parameters(output, case, template, mesh, vascular_manifest, inflow, ivc_pressure):
    (output / "liver.prm").write_text(parameter_deck(
        case, template, ivc_pressure, mesh.resolve(strict=True),
        vascular_manifest.resolve(strict=True).parent,
        inflow.resolve(strict=True), ivc_pressure.resolve(strict=True),
    ))


def parameter_template(output, case, template, ivc_pressure):
    """Leave mesh, CCO and waveform references for the Parameters node to resolve."""
    (output / "liver-case-template.prm").write_text(parameter_deck(
        case, template, ivc_pressure, "{input:mesh}", "{input_dir:vascular_manifest}",
        "{input:inflow}", "{input:pressure}",
    ))


def publish(output, case, prm, solid, flow, pressure_jump):
    """Check all native results before exposing the absolute-time PVD files."""
    reference = adapter()
    request = configuration(case)
    native = solid.resolve(strict=True).parent.parent
    sources = {
        "liver-solid.pvd": solid,
        "liver-flow.pvd": flow,
        "liver-pressure-jump.pvd": pressure_jump,
    }
    for name, source in sources.items():
        if source.resolve(strict=True) != native / reference.OUTPUTS[name]:
            raise ValueError(f"{source}: collection is outside the native liver run")
    outputs = reference.verify_output(native, request["end_s"] - request["start_s"])
    for name, source in sources.items():
        align_pvd(source.resolve(strict=True), output / name, native,
                  request["start_s"], request["end_s"])
    reference.payload(output / "liver-execution.json", {
        **json.loads(case.read_text()),
        "stage": "liver",
        "native_parameter_sha256": reference.digest(prm),
        "outputs": outputs,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    groups = parser.add_subparsers(dest="action", required=True)
    for action, files in (
        (anatomy, ("settings",)),
        (boundary, ("case", "systemic")),
        (parameters, ("case", "template", "mesh", "vascular_manifest", "inflow", "ivc_pressure")),
        (parameter_template, ("case", "template", "ivc_pressure")),
        (publish, ("case", "prm", "solid", "flow", "pressure_jump")),
    ):
        command = groups.add_parser(action.__name__)
        command.set_defaults(function=action, files=files)
        command.add_argument("output", type=Path)
        for file in files:
            command.add_argument(file, type=Path)
    args = parser.parse_args()
    args.function(args.output, *(getattr(args, name) for name in args.files))


if __name__ == "__main__":
    main()
