#!/usr/bin/env python3
"""Prepare and publish the brain inputs and outputs around the Coral C++ solver."""

import argparse
import csv
import hashlib
import shutil
import sys
from pathlib import Path

from demo_runtime import ASSETS, align_pvd, configuration, data, member, save


ATLAS = ASSETS / "brain"
REPORT = "brain-inputs.json"


def atlas_inputs(output, settings):
    """Select the scientific assets for the requested simulation size."""
    request = configuration(settings)
    shared = (ATLAS / "common").resolve(strict=True)
    manifest = data(ATLAS / request["size"] / "manifest.json")
    geometry = member(shared, manifest["geometry"])
    materials = member(shared, "materials.json")
    for file, digest in (
        (geometry, manifest["geometry_sha256"]),
        (materials, manifest["material_profile_sha256"]),
    ):
        with file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"{file.name} differs from its atlas manifest")
    network = (shared / manifest["network"]).resolve(strict=True)
    member(shared, network / "manifest")

    shutil.copyfile(geometry, output / "brain-anatomy.vtk")
    shutil.copyfile(materials, output / "brain-regional-materials.json")
    shutil.copyfile(member(shared, manifest["template"]), output / "brain-base.prm")
    shutil.copyfile(Path(__file__).with_name("brain-coral.network.json"),
                    output / "brain-coral.network.json")
    save(output / REPORT, {
        **request,
        "atlas": manifest,
        "cco_network": str(network),
        "mpi_ranks": manifest["mpi_ranks"],
    })


def forcing(output, inputs, ports):
    sys.path.insert(0, str(ATLAS))
    from run import slice_trace, write_trace

    spec = data(inputs)
    trace = slice_trace(ports, spec["start_s"], spec["end_s"])
    scale = spec["atlas"]["m1_flow_scale"]
    write_trace(output / "inflow-M1.csv", "flow_m3_s",
                ((time, flow * scale) for time, flow, _ in trace))
    write_trace(output / "outflow-jugular.csv", "pressure_Pa",
                ((time, pressure) for time, _, pressure in trace))


def parameter_deck(inputs, materials, template, outflow, anatomy, inflow, venous):
    sys.path.insert(0, str(ATLAS))
    from brain_materials import apply_materials, load_profile
    from run import set_parameters

    spec = data(inputs)
    window = spec["end_s"] - spec["start_s"]
    manifest = spec["atlas"]
    # The first value is the initial static venous pressure in the native deck.
    with outflow.open() as stream:
        pressure = float(next(csv.DictReader(stream))["pressure_Pa"])
    return set_parameters(apply_materials(template.read_text(), load_profile(materials)), {
        "Grid generator": anatomy,
        "Initial refinement": manifest["initial_refinement"],
        "Directory": spec["cco_network"],
        "Final time": format(window, ".17g"),
        "Time interval between each output": format(min(.005, window), ".17g"),
        "Maximum step size": format(min(.005, window), ".17g"),
        "Initial step size": format(min(6.25e-7, window / 10), ".17g"),
        "Inflow CSV file": inflow,
        "Venous pressure CSV file": venous,
        "Venous pressure": format(pressure, ".17g"),
    })


def parameter_file(output, inputs, anatomy, materials, template, inflow, outflow):
    (output / "brain-coral.prm").write_text(parameter_deck(
        inputs, materials, template, outflow, anatomy.resolve(strict=True),
        inflow.resolve(strict=True), outflow.resolve(strict=True),
    ))


def parameter_template(output, inputs, materials, template, outflow):
    """Derive case values while letting the Parameters node bind the input files."""
    (output / "brain-case-template.prm").write_text(parameter_deck(
        inputs, materials, template, outflow, "{input:anatomy}",
        "{input:m1}", "{input:jugular}",
    ))


def publish(output, inputs, solid, flow, pressure_jump):
    spec = data(inputs)
    names = ("brain-solid.pvd", "brain-flow.pvd", "brain-pressure-jump.pvd")
    sources = (solid, flow, pressure_jump)
    for source, name in zip(sources, names, strict=True):
        source = source.resolve(strict=True)
        align_pvd(source, output / name, source.parent.parent,
                  spec["start_s"], spec["end_s"])
    save(output / "brain-execution.json", {
        "stage": "brain",
        "solver": "Coral C++ / ImmersX–MetricFlowX",
        "case": spec["condition"],
        "size": spec["size"],
        "source_time_window_s": [spec["start_s"], spec["end_s"]],
        "mpi_ranks": spec["mpi_ranks"],
        "assets_manifest": spec["atlas"],
        "produced_files": dict(zip(names, map(str, sources), strict=True)),
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for command, handler, fields in (
        ("atlas", atlas_inputs, ("settings",)),
        ("forcing", forcing, ("inputs", "ports")),
        ("parameters", parameter_file,
         ("inputs", "anatomy", "materials", "template", "inflow", "outflow")),
        ("parameter-template", parameter_template, ("inputs", "materials", "template", "outflow")),
        ("publish", publish, ("inputs", "solid", "flow", "pressure_jump")),
    ):
        mode = commands.add_parser(command)
        mode.add_argument("output", type=Path)
        for field in fields:
            mode.add_argument(field, type=Path)
        mode.set_defaults(handler=handler, fields=fields)
    args = parser.parse_args()
    args.handler(args.output, *(getattr(args, field) for field in args.fields))


if __name__ == "__main__":
    main()
