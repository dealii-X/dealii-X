#!/usr/bin/env python3
"""Prepare the dynamic sections included by the native 4C lung input file."""

import argparse
from copy import deepcopy
import gzip
import json
import math
from pathlib import Path

import numpy as np
import yaml

from demo_runtime import configuration, save
from pulmonary_split import load_adapter


COUPLING = (
    "DESIGN 1D ARTERY/AIRWAY TO POROFLUID NONCONF COUPLING CONDITIONS",
    "DESIGN 1D ARTERY/AIRWAY TO SCATRA NONCONF COUPLING CONDITIONS",
)
TIMING = ("IO/RUNTIME VTK OUTPUT", "porofluid_elasticity_scatra_dynamic", "SCALAR TRANSPORT DYNAMIC")
FORCING = ("FUNCT1", "FUNCT5", "FUNCT6", "FUNCT10")
DYNAMIC = {"TITLE", "MATERIALS", *COUPLING, *TIMING, *FORCING}


def read_yaml(source):
    return yaml.safe_load(source.read_text())


def write_yaml(output, sections):
    output.write_text(yaml.safe_dump(sections, sort_keys=False, width=100000))


def mesh(output, generated_mesh, mesh_info_file, reference):
    adapter = load_adapter()
    info = json.loads(mesh_info_file.read_text())
    templates = read_yaml(reference)
    with gzip.open(generated_mesh, "rt") as stream:
        sections = yaml.safe_load(stream)
    for key in COUPLING:
        by_family = {}
        for entry in templates[key]:
            value = {name: field for name, field in entry.items() if name != "E"}
            family = "airway" if value.get("COUPLING_TYPE") == "AIRWAY" else "blood"
            if family in by_family and by_family[family] != value:
                raise ValueError(f"Inconsistent {family} coupling in {key}")
            by_family[family] = value
        expanded = [by_family["airway" if name == "airway" else "blood"]
                    for name in adapter.FAMILIES for _ in range(info["network_coupled_tips"][name])]
        sections[key] = [dict(E=index, **deepcopy(entry)) for index, entry in enumerate(expanded, 4)]
    sections["TITLE"] = [f"Z-Anatomy bilateral lung tissue and pulmonary vascular/airway centerlines ({info['size']})"]
    write_yaml(output, sections)


def forcing(output, case_file, pressures, normal_reference, severe_reference):
    adapter = load_adapter()
    request = json.loads(case_file.read_text())["request"]
    reference = normal_reference if request["condition"] == "normal_pressure" else severe_reference
    native = read_yaml(reference)
    data = np.genfromtxt(pressures, delimiter=",", names=True)
    times = data["t_s"]
    start, end = request["start_s"], request["end_s"]
    if not (times[0] == 0 <= start < end <= times[-1]) or not np.all(np.diff(times) > 0):
        raise ValueError("Invalid signed MOX pulmonary time support")
    selected = np.r_[start, times[(times > start) & (times < end)], end]
    # Guard the right endpoint against floating-point accumulation in 4C.
    relative = np.r_[selected - start, (end - start) + adapter.TOL]
    sections = {key: native[key] for key in ("FUNCT1", "FUNCT10")}
    for function, column in adapter.PRESSURES.items():
        values = np.interp(selected, times, data[column]) / 1000
        if not np.all(np.isfinite(values)):
            raise ValueError(f"Non-finite {column} boundary data")
        sections[function] = [{"SYMBOLIC_FUNCTION_OF_SPACE_TIME": "p"}, {
            "VARIABLE": 0, "NAME": "p", "TYPE": "linearinterpolation",
            "NUMPOINTS": len(relative), "TIMES": relative.tolist(),
            "VALUES": np.r_[values, values[-1]].tolist(),
        }]
    initial = sum(sections[key][1]["VALUES"][0] for key in adapter.PRESSURES) / len(adapter.PRESSURES)
    sections["FUNCT1"][2]["SYMBOLIC_FUNCTION_OF_SPACE_TIME"] = str(initial)
    airway = sections["FUNCT10"][0]
    airway["SYMBOLIC_FUNCTION_OF_SPACE_TIME"] = airway["SYMBOLIC_FUNCTION_OF_SPACE_TIME"].replace(
        "*t/", f"*(t+{start:.17g})/"
    )
    write_yaml(output, sections)


def material_values(parameters):
    raw = json.loads(parameters.read_text())
    material = {key: value["value"] if isinstance(value, dict) else value for key, value in raw.items()}
    young, poisson = float(material["young_kpa"]), float(material["poisson_ratio"])
    if not math.isfinite(young) or young <= 0 or not -1 < poisson < 0.5:
        raise ValueError("Set a positive tissue Young's modulus and a Poisson ratio between -1 and 0.5")
    return young, poisson


def materials(output, parameters, reference):
    young, poisson = material_values(parameters)
    entries = read_yaml(reference)["MATERIALS"]
    tissue = next(item["MAT_Struct_StVenantKirchhoff"] for item in entries if item["MAT"] == 20)
    tissue.update(YOUNG=young, NUE=poisson)
    write_yaml(output, {"MATERIALS": entries})


def timing(output, case_output, settings, mesh_info_file, materials_file, reference):
    request = configuration(settings)
    mesh_info = json.loads(mesh_info_file.read_text())
    request["size"] = mesh_info["size"]
    duration = request["end_s"] - request["start_s"]
    steps = max(1, math.ceil(duration / 0.01 - 1e-12))
    native = read_yaml(reference)
    sections = {key: native[key] for key in TIMING}
    integration = sections["porofluid_elasticity_scatra_dynamic"]
    integration["total_simulation_time"] = duration
    integration["time_integration"].update(number_of_time_steps=steps, time_step_size=duration / steps)
    integration["output"].update(restart_data_every=steps, result_data_every=1)
    sections["SCALAR TRANSPORT DYNAMIC"].update(MAXTIME=duration, NUMSTEP=steps)
    sections["IO/RUNTIME VTK OUTPUT"]["INTERVAL_STEPS"] = 1
    write_yaml(output, sections)
    young, poisson = material_values(materials_file)
    save(case_output, {"request": request, "steps": steps, "sampling": mesh_info["alveolar_sampling"],
                       "material": {"young_kpa": young, "poisson_ratio": poisson}})


def template(output, normal_reference, severe_reference):
    normal, severe = read_yaml(normal_reference), read_yaml(severe_reference)
    static = {key: value for key, value in normal.items() if key not in DYNAMIC}
    if static != {key: value for key, value in severe.items() if key not in DYNAMIC}:
        raise ValueError("The two cases must agree on their static 4C sections")
    includes = [f"{{input:{name}}}" for name in ("mesh", "forcing", "timing", "materials")]
    write_yaml(output, {"INCLUDES": includes, **static})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for run, fields in (
        (mesh, ("output", "generated_mesh", "mesh_info", "reference")),
        (forcing, ("output", "case", "pressures", "normal_reference", "severe_reference")),
        (materials, ("output", "parameters", "reference")),
        (timing, ("output", "case_output", "settings", "mesh_info", "materials", "reference")),
        (template, ("output", "normal_reference", "severe_reference")),
    ):
        command = commands.add_parser(run.__name__)
        for field in fields:
            command.add_argument(field, type=Path)
        command.set_defaults(run=run, fields=fields)
    options = parser.parse_args()
    options.run(*(getattr(options, field) for field in options.fields))


if __name__ == "__main__":
    main()
