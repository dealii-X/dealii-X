"""Prepare and inspect the inputs and results of a native MetricFlowX stage."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import runpy
import shutil

from demo_runtime import ASSETS, align_pvd, configuration, iheart_signal, save


def anatomy(output, settings):
    case = configuration(settings)
    tier = ASSETS / "cardiosystemic" / case["size"]
    definition = json.loads((tier / "tier.json").read_text())
    calibration = definition["cases"][case["condition"]]
    for name in ("network.vtk", "terminal_connections.csv", "base.prm"):
        source = tier / case["condition"] / name
        with source.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        if checksum != calibration["files_sha256"][name]:
            raise ValueError(f"{name} differs from the calibrated anatomy manifest")
        shutil.copyfile(source, output / name)
    save(output / "atlas-selection.json", {
        **case,
        "revision": definition["atlas_revision"],
        "ports": calibration["ports"],
        "refinement": definition["global_refinements"],
        "degree": definition["degree"],
        "initial_state": definition["initial_state_source"],
    })


def inflow(output, settings, heart):
    case = configuration(settings)
    aortic_flow = iheart_signal(heart, case, "QAV")
    with (output / "inflow.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("time_s", "flow_m3_s"))
        writer.writerows((time - case["start_s"], value * 1e-6) for time, value in aortic_flow)


def deck_for_case(selection, template, overrides):
    case = configuration(selection)
    atlas = json.loads(selection.read_text())
    source = template.read_text()
    duration = case["end_s"] - case["start_s"]
    replace = runpy.run_path(str(ASSETS / "cardiosystemic" / "run.py"))["replace_parameter"]
    for key, value in {
        "Final time": format(duration, ".17g"),
        "Time interval between each output": format(min(0.01, duration / 2), ".17g"),
        "Initial step size": format(min(1e-5, duration / 20), ".17g"),
        "Number of global refinement": atlas["refinement"],
        "Finite element degree": atlas["degree"],
        "Initial state source": atlas["initial_state"],
        **overrides,
    }.items():
        source = replace(source, key, value)
    return source


def deck_template(output, selection, template):
    """Set run-dependent time and atlas values before Coral writes the final PRM."""
    (output / "systemic-case-template.prm").write_text(
        deck_for_case(selection, template, {})
    )


def deck(output, selection, template, mesh, terminals, waveform):
    (output / "systemic.prm").write_text(deck_for_case(selection, template, {
        "Vtk file path for mesh input": str(mesh),
        "Terminal connections CSV file": str(terminals),
        "Inflow CSV file": str(waveform),
        "Initial time": "0",
        "Write flow regime diagnostics": "false",
    }))


def sample(output, selection, mesh, result, probe_settings=None):
    from systemic_probe_sampler import extract_series, extraction_plan

    case = configuration(selection)
    atlas = json.loads(selection.read_text())
    adapter = runpy.run_path(str(ASSETS / "cardiosystemic" / "run.py"))
    native = result.parent.parent
    locations, columns = extraction_plan(atlas["ports"], probe_settings)
    geometry = adapter["port_geometry"](mesh, locations)
    frames = extract_series(result, output / "downstream.csv", geometry, columns,
                            adapter["find_sample"], case["start_s"], case["end_s"])
    align_pvd(result, output / "z-anatomy-systemic.pvd", native, case["start_s"], case["end_s"])
    save(output / "cardiosystemic-execution.json", {
        **case, "atlas": atlas, "frames": frames, "native_result": str(result),
        "probes": {column: {"vessel_id": point[0], "side": point[1], "quantity": quantity}
                   for column, (point, quantity) in columns.items()},
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="stage", required=True)
    for name, run, args in (
        ("anatomy", anatomy, ()),
        ("inflow", inflow, ("heart",)),
        ("deck", deck, ("template", "mesh", "terminals", "waveform")),
        ("deck-template", deck_template, ("template",)),
        ("sample", sample, ("mesh", "result")),
    ):
        command = commands.add_parser(name)
        command.add_argument("output", type=Path)
        command.add_argument("settings", type=Path)
        for key in args:
            command.add_argument(key, type=Path)
        if name == "sample":
            command.add_argument("--probe-settings", type=Path)
        command.set_defaults(run=run, arguments=args)
    options = parser.parse_args()
    extra = {}
    if getattr(options, "probe_settings", None) is not None:
        extra["probe_settings"] = options.probe_settings.resolve(strict=True)
    options.run(
        options.output.resolve(), options.settings.resolve(strict=True),
        *(getattr(options, arg).resolve(strict=True) for arg in options.arguments),
        **extra,
    )


if __name__ == "__main__":
    main()
