"""Prepare or run the one-way MOX → ADAVN → 4C pulmonary example."""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

import numpy as np

from .adavn_pulmonary import solve_pulmonary_arterial_pressure
from .fourc_lung import CELLS_PER_SIDE, render_fourc
from .lung3d import PROFILES
from .mox import catalog, read_history, verified_file
from .sources import sha256


INTEGRATION = Path(__file__).resolve().parents[1]
TEMPLATE = INTEGRATION / "examples/pulmonary_exchange/lung.4C.yaml.in"
LEGEND = "4_chambers_electromechanics_legend.md"


def prepare(assets, case, size, output, time_step_s, duration_s=None, geometry_path=None):
    geometry = None
    if geometry_path is not None:
        geometry = json.loads(geometry_path.read_text())
        if size not in PROFILES or geometry.get("size") != size:
            raise ValueError("Select the size matching the supplied Lung3D geometry")
    elif size not in CELLS_PER_SIDE:
        raise ValueError(f"Select a Lung3D geometry for {size} with --geometry")

    definition = catalog()["cases"][case]
    source = verified_file(assets, definition["filename"])
    legend = verified_file(assets, LEGEND)
    history = read_history(source, extra_fields=("QPV", "pLA", "pVENPUL", "pARPUL"))
    times = history["time"]
    history_end = float(times[-1])
    duration_s = history_end if duration_s is None else duration_s
    if not math.isfinite(time_step_s) or not 0 < time_step_s <= duration_s <= history_end:
        raise ValueError("Require a positive time step and an end time within the MOX history")
    steps = math.floor(math.nextafter(duration_s / time_step_s, math.inf))
    sample_times = time_step_s * np.arange(steps + 1)
    sample_times[-1] = min(sample_times[-1], duration_s)

    pa_per_mmhg = catalog()["pressure_conversion_Pa_per_mmHg"]
    arterial = solve_pulmonary_arterial_pressure(
        times, history["QPV"], history["pLA"] * pa_per_mmhg,
        initial_arterial_pressure_pa=float(history["pARPUL"][0] * pa_per_mmhg),
        initial_venous_pressure_pa=float(history["pVENPUL"][0] * pa_per_mmhg),
    )
    arterial = np.interp(sample_times, times, arterial)
    venous = np.interp(sample_times, times, history["pVENPUL"] * pa_per_mmhg)
    reference = np.interp(sample_times, times, history["pARPUL"] * pa_per_mmhg)
    period = definition["period_s"]
    deck = render_fourc(
        TEMPLATE.read_text(), size=size, times_s=sample_times,
        arterial_pressure_pa=arterial, venous_pressure_pa=venous,
        cardiac_period_s=period, time_step_s=time_step_s, steps=steps, geometry=geometry,
    )

    output.mkdir(parents=True, exist_ok=False)
    (output / "lung.4C.yaml").write_text(deck)
    with (output / "boundary_pressures.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("time_s", "arterial_ADAVN_Pa", "venous_MOX_Pa", "arterial_MOX_reference_Pa"))
        writer.writerows(zip(sample_times, arterial, venous, reference))
    source_manifest = json.loads((INTEGRATION / "sources.json").read_text())
    fourc = next(entry for entry in source_manifest["components"] if entry["name"] == "4c")
    receipt = {
        "status": "PREPARED",
        "case": case,
        "size": size,
        "tissue_cells": len(geometry["tetrahedra"]) if geometry else CELLS_PER_SIDE[size] ** 2,
        "expected_coupling_pairs": (
            sum(len(tree["terminals"]) for tree in geometry["trees"].values()) if geometry else 6
        ),
        "geometry": {
            **geometry["source"], "sha256": sha256(geometry_path)
        } if geometry else {"source": "4C synthetic two-dimensional regression"},
        "source_history_end_s": history_end,
        "simulated_end_s": float(sample_times[-1]),
        "steps": steps,
        "time_step_s": time_step_s,
        "cardiac_period_s": period,
        "respiratory_period_s": 5 * period,
        "pressure_conversion_Pa_per_mmHg": pa_per_mmhg,
        "arterial_boundary": "ADAVN pulmonary arterial compartment, driven by MOX QPV and pLA",
        "venous_boundary": "MOX pVENPUL",
        "pressure_datum": "MOX pressure datum retained, no offset applied",
        "initialization": "MOX arterial and venous pressures at t=0, capillary midpoint, zero ADAVN outflows",
        "arterial_pressure_Pa": [float(arterial.min()), float(arterial.max())],
        "venous_pressure_Pa": [float(venous.min()), float(venous.max())],
        "arterial_minus_venous_Pa": [
            float((arterial - venous).min()), float((arterial - venous).max())
        ],
        "reverse_pressure_gradient_samples": int(np.count_nonzero(arterial < venous)),
        "source_sha256": {path.name: sha256(path) for path in (source, legend)},
        "fourc_source_revision": fourc["candidate_sha"],
        "template_sha256": sha256(TEMPLATE),
        "generated_sha256": {
            name: sha256(output / name) for name in ("lung.4C.yaml", "boundary_pressures.csv")
        },
    }
    write_receipt(output, receipt)
    return receipt


def write_receipt(output, receipt):
    (output / "provenance.json").write_text(json.dumps(receipt, indent=2) + "\n")


def summarize_fourc(output, final_time_s):
    """Verify the final 4C output and report ranges in the networks and tissue."""
    collections = {
        "artery": {"pressure": "pressure_kPa", "ele_volflow": "flow_mm3_s"},
        "artery_scatra": {"phi_1": "oxygen_mass_fraction", "phi_2": "carbon_dioxide_mass_fraction"},
        "scatra": {
            "phi_1": "air_oxygen_mass_fraction", "phi_2": "blood_oxygen_mass_fraction",
            "phi_3": "air_carbon_dioxide_mass_fraction", "phi_4": "blood_carbon_dioxide_mass_fraction",
        },
    }
    ranges = {}
    for collection, fields in collections.items():
        datasets = ET.parse(output / f"lung-{collection}.pvd").findall(".//DataSet")
        final = max(datasets, key=lambda item: float(item.attrib["timestep"]))
        if not math.isclose(float(final.attrib["timestep"]), final_time_s, rel_tol=0, abs_tol=1e-9):
            raise ValueError(f"Incomplete 4C output for {collection}")
        parallel_file = output / final.attrib["file"]
        values = {name: [] for name in fields}
        for piece in ET.parse(parallel_file).findall(".//Piece"):
            tree = ET.parse(parallel_file.parent / piece.attrib["Source"])
            for array in tree.findall(".//DataArray"):
                name = array.get("Name")
                if name in values:
                    values[name].extend(map(float, (array.text or "").split()))
        for name, samples in values.items():
            if not samples or not all(map(math.isfinite, samples)):
                raise ValueError(f"Missing or nonfinite 4C field: {name}")
        ranges[collection] = {fields[name]: [min(samples), max(samples)]
                              for name, samples in values.items()}
    return ranges


def run_fourc(output, receipt, binary, ranks, launcher):
    executable = shutil.which(binary)
    if not executable:
        raise ValueError(f"Cannot find the 4C executable: {binary}")
    command = [os.path.abspath(executable), "lung.4C.yaml", "lung"]
    if ranks > 1:
        command = [*shlex.split(launcher), "-n", str(ranks), *command]
    receipt.update(status="RUNNING", ranks=ranks, command=command)
    write_receipt(output, receipt)
    start = time.perf_counter()
    try:
        log_path = output / "fourc.log"
        with log_path.open("w") as log:
            subprocess.run(command, cwd=output, stdout=log, stderr=subprocess.STDOUT, check=True)
        pairs = re.findall(
            r"(\d+) Artery-to-PoroMultiphaseScatra coupling pairs are active", log_path.read_text()
        )
        expected = receipt["expected_coupling_pairs"]
        if pairs != [str(expected)] * 2:
            raise ValueError(f"Expected {expected} active flow and scalar coupling pairs, found {pairs}")
        receipt["active_coupling_pairs"] = expected
        ranges = summarize_fourc(output, receipt["simulated_end_s"])
        receipt["final_discrete_network_ranges"] = ranges["artery"] | ranges["artery_scatra"]
        receipt["final_tissue_scalar_ranges"] = ranges["scatra"]
        receipt["final_mass_fractions_in_unit_interval"] = all(
            0.0 <= minimum <= maximum <= 1.0
            for minimum, maximum in (ranges["artery_scatra"] | ranges["scatra"]).values()
        )
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as error:
        receipt.update(status="FAILED", error=str(error))
        raise
    else:
        receipt["status"] = "COMPLETED"
    finally:
        receipt["elapsed_wall_s"] = time.perf_counter() - start
        write_receipt(output, receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True, help="Verified MOX asset directory")
    parser.add_argument("--case", choices=tuple(catalog()["cases"]), required=True)
    parser.add_argument("--size", choices=tuple(dict.fromkeys((*CELLS_PER_SIDE, *PROFILES))), default="tiny")
    parser.add_argument("--geometry", type=Path, help="Anatomical JSON from dealiix.lung3d")
    parser.add_argument("--output", type=Path, required=True, help="New directory for this run")
    parser.add_argument("--time-step", type=float, default=0.01)
    parser.add_argument("--duration", type=float, help="Stop early for a smoke test")
    parser.add_argument("--fourc", help="Run 4C with this executable. Omit to prepare the files.")
    parser.add_argument("--ranks", type=int, default=1)
    parser.add_argument("--launcher", default=os.environ.get("MPIEXEC", "mpiexec"))
    args = parser.parse_args()
    if args.ranks < 1:
        parser.error("--ranks must be positive")
    try:
        receipt = prepare(
            args.assets, args.case, args.size, args.output, args.time_step, args.duration, args.geometry
        )
        if args.fourc:
            run_fourc(args.output, receipt, args.fourc, args.ranks, args.launcher)
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
