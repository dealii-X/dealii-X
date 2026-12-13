#!/usr/bin/env python3
"""Verify and expose the native Z-Anatomy paper campaign in Platform."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET


ATLAS_REVISION = "69a462699601928c00ae2d7a619c65f6a2290571"
CASE_IDS = ("normal_pressure", "severe_hypertension")
END_TIMES = dict(zip(CASE_IDS, (8.0, 11.636)))
SYSTEMIC = {
    "normal_pressure": {
        "pvd": "18345fe3ba939e82b03d3633669df1e03579bfd506fc0519bd0128c25faef450",
        "network.vtk": "fce14dd761aa7d8d2e3e632ffd1276a276ee70e255b7020aa151ff4d038c88a2",
        "terminal_connections.csv": "5e5f8df2a62782f7603cf9b7c573ba04d0acb072b4564b4b7c5e02000074c0d9",
        "case.prm": "6b7016b41d124c7647d680fdb6769fdecc261662aab8285996d342a59bbd1a81",
        "frames": 801,
    },
    "severe_hypertension": {
        "pvd": "50f10dade59452ef8abc61b906dd800e677b24527f080b230b3f661f29ec8c30",
        "network.vtk": "c2c100e38fba75753123e6987866f445043a208b79fa88c31fb8d8a677c86679",
        "terminal_connections.csv": "aa38e1e7374fcd24edd5d7cf846328e28025969bd4b9e08a18d6d85f6e5cfcae",
        "case.prm": "bc55a3aaf68f06d09eea1f61fb4068c093e351ff19f757028bf0b68938d5dabe",
        "frames": 1165,
    },
}
MOX_FILES = {
    "normal_pressure": ("electromechanics.csv", "cc28a7411f1f473d4df6dae06a0cfa094629de4acc85ca1b453f0033ac1cdf1c"),
    "severe_hypertension": ("electromechanics_SH_severe.csv", "c01b0dd135042db4b195025dd2874912033331babd39198b1df6622027fd5291"),
}
MOX_PARAMETERS = "f23ea436a9ec8c907b9899ed9cf1dc235f28f540d98b1cbac793e45eced54b81"
FOURC_GEOMETRY = "4e43ce6404692bbfc3fb84de0cefeca6ebd714745274419db9ed712521ee2090"
BRAIN_CCO_MANIFEST = "ec3ad59157d2f61120b1b6ee29ee7d7a9ee6909c222ae611685243b50daa2478"
DATA_ROOT = Path("/paper-data")


def digest(path):
    with path.open("rb") as stream:
        value = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def data(path):
    return json.loads(path.read_text())


def receipt(output, name, value):
    (output / name).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def check_file(path, expected=None):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Missing or incomplete campaign file: {path}")
    if expected is not None and digest(path) != expected:
        raise ValueError(f"Unexpected campaign checksum: {path}")
    return path


def within(parent, value):
    target = value.resolve(strict=True)
    if not target.is_relative_to(parent.resolve(strict=True)):
        raise ValueError(f"Campaign reference leaves its case directory: {value}")
    return target


def publish_series(source, destination, bounds, *, expected_end=None, expected_count=None, hashes=None,
                   expected_times=None, native_index=None, native_clock=None):
    """Make a portable PVD index without copying the native grids."""
    bounds = bounds.resolve(strict=True)

    def checked_member(path):
        relative = path.relative_to(bounds).as_posix()
        return check_file(path, hashes[relative] if hashes is not None else None)

    collection = ET.parse(check_file(source))
    datasets = collection.findall("./Collection/DataSet")
    stored_times = [float(item.get("timestep")) for item in datasets]
    if not stored_times or not all(math.isfinite(time) for time in stored_times):
        raise ValueError(f"{source}: empty or invalid time series")
    times = stored_times if native_clock is None else native_clock
    if native_clock is not None and (len(stored_times) != len(times) or any(
            shown != float(format(exact, '.6g')) and not math.isclose(shown, exact, abs_tol=5e-6, rel_tol=0)
            for shown, exact in zip(stored_times, times, strict=True))):
        raise ValueError(f"{source}: timestamps differ from the rounded native clock")
    if any(b < a for a, b in zip(times, times[1:])):
        raise ValueError(f"{source}: native times are out of order")
    if expected_count is not None and len(times) != expected_count:
        raise ValueError(f"{source}: expected {expected_count} frames, found {len(times)}")
    if expected_times is not None and times != expected_times:
        raise ValueError(f"{source}: output times differ from the audited native clock")
    if expected_end is not None and not math.isclose(times[-1], expected_end, abs_tol=1e-8):
        raise ValueError(f"{source}: expected complete series through {expected_end} s, found {times[-1]} s")

    native_members = None
    if native_index is not None:
        original = ET.parse(native_index).findall("./Collection/DataSet")
        native_members = [within(bounds, native_index.parent / row.attrib["file"]) for row in original]
        if len(datasets) != len(native_members):
            raise ValueError(f"{source}: replay and native indices differ in frame count")
    verified = set()
    for i, frame in enumerate(datasets):
        native_grid = within(bounds, source.parent / frame.attrib["file"])
        if native_members is not None and native_grid != native_members[i]:
            raise ValueError(f"{source}: replay frame {i} does not match the native index")
        if native_grid not in verified:
            checked_member(native_grid)
            if native_grid.suffix in {".pvtu", ".pvtp", ".pvts", ".pvtr", ".pvti"}:
                children = ET.parse(native_grid).findall(".//Piece[@Source]")
                if not children:
                    raise ValueError(f"{native_grid}: missing partition references")
                for piece in children:
                    checked_member(within(bounds, native_grid.parent / piece.attrib["Source"]))
            verified.add(native_grid)
        frame.set("file", str(native_grid))
        if native_clock is not None:
            frame.set("timestep", format(times[i], '.17g'))
    collection.write(destination, encoding="utf-8", xml_declaration=True)
    coverage = {"frames": len(times), "first_s": times[0], "last_s": times[-1], "source_sha256": digest(source)}
    if native_clock is not None:
        coverage["rounded_duplicate_count"] = len(stored_times) - len(set(stored_times))
    return coverage


def mox(root, case, output):
    filename, expected = MOX_FILES[case]
    history = check_file(root / "mox" / filename, expected)
    parameters = check_file(root / "mox" / "circulatory_parameters.csv", MOX_PARAMETERS)
    shutil.copyfile(history, output / "mox-history.csv")
    shutil.copyfile(parameters, output / "mox-circulatory-parameters.csv")
    receipt(output, "mox.json", {
        "case": case, "mox_history_sha256": expected,
        "mox_parameters_sha256": MOX_PARAMETERS, "atlas_revision": ATLAS_REVISION,
    })


def circulation(root, selection, output):
    case = selection["case"]
    expected = SYSTEMIC[case]
    source = root / "systemic" / case
    status = data(source / "status.json")
    if status["state"] != "calibrated" or status["returncode"] != 0:
        raise ValueError(f"{source}: fit is not calibrated and complete")
    for name in ("network.vtk", "terminal_connections.csv", "case.prm"):
        shutil.copyfile(check_file(source / name, expected[name]), output / name)
    series = check_file(source / "output" / "zav.pvd", expected["pvd"])
    coverage = publish_series(series, output / "z-anatomy-systemic.pvd", source,
                              expected_end=END_TIMES[case], expected_count=expected["frames"])
    shutil.copyfile(check_file(source / "waveform-validation.json"), output / "waveform-validation.json")
    ports = root / "inputs" / "ports" / case
    forcing = data(check_file(ports / "provenance.json"))
    if (forcing.get("case") != case or forcing.get("systemic_native_pvd_sha256") != expected["pvd"]
            or forcing.get("source_mox_history_sha256") != selection["mox_history_sha256"]):
        raise ValueError(f"{ports}: downstream inputs do not come from the selected detailed fit")
    shutil.copyfile(check_file(ports / "downstream.csv", forcing["downstream_sha256"]), output / "downstream.csv")
    receipt(output, "ports-provenance.json", forcing)
    receipt(output, "systemic.json", {
        **selection, "systemic_native_pvd_sha256": expected["pvd"],
        "downstream_sha256": forcing["downstream_sha256"],
        "model": "Z-Anatomy detailed", "beds": 540, "computational_cells": 9707, **coverage,
    })


def organ_source(root, key, selection):
    case = selection["case"]
    source = root / key / case
    provenance = data(check_file(source / "provenance.json"))
    if (provenance.get("case") != case or
            provenance.get("systemic_native_pvd_sha256") != selection["systemic_native_pvd_sha256"]):
        raise ValueError(f"{source}: expected forcing from the selected detailed Z-Anatomy case")
    return source, provenance


def regional_mre(root, selection):
    case = selection["case"]
    archive = root / "brain-mre-coral"
    replay = archive / "replay" / case
    ready = replay / "source.json"
    if not ready.is_file():
        return None

    record = data(check_file(ready))
    source, provenance = organ_source(archive, "brain-immersx", selection)
    verified = data(check_file(archive / "receipts/brain-immersx" / f"{case}.json"))["sha256"]
    check_file(source / "provenance.json", verified["provenance.json"])
    completion = data(check_file(source / "completion.json", verified["completion.json"]))
    profile = digest(check_file(root / "brain-materials.json"))
    audit_receipt = archive / "receipts/analysis/brain-immersx" / f"{case}.json"
    audit_checksum = data(check_file(audit_receipt))["sha256"]["verification.json"]
    audit = data(check_file(archive / "analysis/brain-immersx" / case / "verification.json", audit_checksum))
    if (completion["case"] != case or completion["frontend"] != "CORAL" or completion["returncode"] != 0
            or any(item["material_profile_sha256"] != profile for item in (record, completion, provenance))
            or any(item["systemic_native_pvd_sha256"] != selection["systemic_native_pvd_sha256"]
                   for item in (record, completion, audit))
            or record["case"] != case
            or record["native_window_s"] != [0.0, provenance["native_end_s"]]
            or record["exact_native_indices"] != audit["exact_native_indices"]
            or record["audit_sha256"] != audit_checksum):
        raise ValueError(f"{source}: the MRE replay does not match the selected material profile and forcing")
    check_file(source / "brain-materials.json", profile)
    check_file(source / "parameters.prm", provenance["solver_deck_sha256"])
    meshes = [name for name, checksum in verified.items()
              if Path(name).suffix == ".vtk" and checksum == provenance["regional_geometry_sha256"]]
    if len(meshes) != 1:
        raise ValueError(f"{source}: expected one verified MRE reference mesh")
    mesh = check_file(within(source, source / meshes[0]), provenance["regional_geometry_sha256"])
    return archive, replay, record, verified, mesh


def hepatic_clock(source, hashes):
    clocks = []
    for name in ("solid/energies.csv", "flow/mass_conservation.csv"):
        with check_file(source / name, hashes[name]).open(newline="") as ledger:
            rows = csv.reader(ledger)
            next(rows)
            clock = [float(row[0]) for row in rows if row]
        if (not clock or clock[0] != 0 or not all(math.isfinite(t) for t in clock)
                or any(right <= left for left, right in zip(clock, clock[1:]))):
            raise ValueError(f"{source / name}: invalid hepatic solver clock")
        clocks.append(clock)
    if clocks[0] != clocks[1]:
        raise ValueError(f"{source}: the tissue and vascular solver clocks differ")
    return clocks[0]


def organ(root, key, selection, output):
    regional = regional_mre(root, selection) if key == "brain-immersx" else None
    if regional:
        root, replay, replay_receipt, hashes, material_mesh = regional
    source, provenance = organ_source(root, key, selection)
    case = selection["case"]
    completion_file = check_file(source / "completion.json")
    completion = data(completion_file)
    if (completion.get("case") != case or completion.get("returncode") != 0
            or completion.get("systemic_native_pvd_sha256") != selection["systemic_native_pvd_sha256"]):
        raise ValueError(f"{source}: expected a successful native run of the selected detailed case")
    if key == "brain":
        audit_path = root / "analysis" / key / "complete.json"
        audit = data(check_file(audit_path))
        audited_systemic = audit.get("source", {}).get(case)
    else:
        audit_path = root / "analysis" / key / case / "verification.json"
        audit = data(check_file(audit_path))
        audited_systemic = audit.get("systemic_native_pvd_sha256")
    if (audit.get("returncode", 0) != 0 or audited_systemic != selection["systemic_native_pvd_sha256"]
            or (key != "brain" and audit.get("case") != case)):
        raise ValueError(f"{source}: the independent audit used another case or failed")
    liver_times = None
    if key == "liver":
        native_receipt = data(check_file(root / "receipts/liver" / f"{case}.json"))
        liver_hashes = native_receipt["sha256"]
        audit_receipt = data(check_file(root / "receipts/analysis/liver" / f"{case}.json"))
        check_file(completion_file, liver_hashes["completion.json"])
        check_file(source / "provenance.json", liver_hashes["provenance.json"])
        check_file(audit_path, audit_receipt["sha256"]["verification.json"])
        if completion.get("trajectory", {}).get("kind") == "uninterrupted conservative numerical area flux at junctions":
            native_selection = audit_receipt.get("native_selection", {})
            if (native_selection.get("native_completion_sha256") != liver_hashes["completion.json"]
                    or native_selection.get("verification_sha256") != audit_receipt["sha256"]["verification.json"]):
                raise ValueError(f"{source}: the hepatic audit belongs to a different native run")
        liver_times = hepatic_clock(source, liver_hashes)
    expected_end = END_TIMES[case] if key == "liver" else None
    paths = {
        "liver": {"liver-solid.pvd": "solid/solid.pvd", "liver-flow.pvd": "flow/flow.pvd",
                  "liver-pressure-jump.pvd": "flow/pressure_jump.pvd"},
        "brain": {"exa-brain.pvd": "output/solution.pvd"},
        "brain-immersx": {"brain-solid.pvd": "solid/solid.pvd", "brain-flow.pvd": "flow/flow.pvd",
                          "brain-pressure-jump.pvd": "flow/pressure_jump.pvd"},
    }
    if key != "liver":
        expected_end = float(provenance["native_end_s"])
        if not math.isfinite(expected_end) or expected_end <= 0:
            raise ValueError(f"{source}: invalid completed case endpoint")
    index = replay if regional else source
    expected_count = replay_receipt["native_fields"]["native_frames"] if regional else (
        len(liver_times) if liver_times is not None else None)
    coverage = {}
    materials = {}
    if regional:
        clocks = []
        for ledger in ("solid/energies.csv", "flow/mass_conservation.csv"):
            with check_file(source / ledger, hashes[ledger]).open(newline="") as stream:
                rows = csv.reader(stream)
                next(rows)
                clocks.append([float(row[0]) for row in rows if row])
        if clocks[0] != clocks[1] or len(clocks[0]) != expected_count:
            raise ValueError(f"{source}: inconsistent regional brain solver clocks")
        materials = {
            "reference_mesh": "brain-material-mesh.vtk",
            "reference_mesh_sha256": digest(material_mesh),
            "coefficient_table": "brain-materials.json",
            "coefficient_table_sha256": provenance["material_profile_sha256"],
            "cell_counts_by_material_id": provenance["material_cell_counts"],
        }
    for name, path in paths[key].items():
        native_index = check_file(source / path, hashes[path]) if regional else None
        if liver_times is not None:
            check_file(source / path, liver_hashes[path])
        coverage[name] = publish_series(
            index / path, output / name, source, expected_end=expected_end, expected_count=expected_count,
            hashes=hashes if regional else None, expected_times=clocks[0] if regional else None, native_index=native_index,
            native_clock=liver_times,
        )
        if liver_times is not None and any(
                coverage[name][field] != audit["exact_native_indices"][path][field]
                for field in ("frames", "last_s", "rounded_duplicate_count")):
            raise ValueError(f"{source / path}: the replay clock differs from the independent hepatic audit")
    if regional:
        shutil.copyfile(material_mesh, output / materials["reference_mesh"])
        shutil.copyfile(source / "brain-materials.json", output / materials["coefficient_table"])
    receipt(output, f"{key}-results.json", {
        "provenance": provenance, "series": coverage, "scientific_audit_sha256": digest(audit_path),
        **({"regional_materials": materials} if materials else {}),
    })


def corrected_lung_path(case):
    return Path("analysis/lungs-corrected-scalar-map") / case / "platform-replay"


def corrected_lung_replay(root, case):
    folder = root / corrected_lung_path(case)
    if not (folder / "verification.json").is_file():
        return None
    verified = data(check_file(folder / "verification.json"))
    if (verified["case"] != case or verified["geometry_sha256"] != FOURC_GEOMETRY
            or verified["scalar_clone_map"] != {"3": 6, "4": 9}
            or not math.isclose(verified["native_end_s"], END_TIMES[case], rel_tol=0, abs_tol=1e-8)):
        raise ValueError(f"{folder}: corrected lung replay does not match the selected paper case")
    return folder, verified


def lungs(root, selection, output):
    case = selection["case"]
    source = root / "lungs" / case
    pulmonary = data(check_file(root / "pulmonary" / case / "pulmonary-check.json"))
    subset = root / "mox-pulmonary-subset"
    subset_receipt = data(check_file(subset / "provenance.json"))
    mox_filename = MOX_FILES[case][0]
    original = subset_receipt[mox_filename]
    check_file(subset / mox_filename, original["subset_sha256"])
    portable_protocol = root / "lung-protocol" / f"{case}.json"
    protocol = data(check_file(portable_protocol if portable_protocol.is_file()
                               else source / "full" / "input-receipt.json"))
    pressure = check_file(root / "pulmonary" / case / "pulmonary.csv", protocol["pressure_csv_sha256"])
    if (original["source_sha256"] != selection["mox_history_sha256"] or
            pulmonary["heart_sha256"] != original["subset_sha256"] or
            protocol["geometry_sha256"] != FOURC_GEOMETRY):
        raise ValueError(f"{source}: expected the bilateral Z-Anatomy lung and selected MOX waveform")
    replay = source / ("full" if case == "normal_pressure" else "aligned")
    hashes = None
    expected_count = None
    provenance = {"scalar_clone_map": {"3": 9, "4": 6}}
    corrected = corrected_lung_replay(root, case)
    if corrected:
        replay, verified = corrected
        if verified["pulmonary_csv_sha256"] != digest(pressure):
            raise ValueError(f"{replay}: corrected replay uses different pulmonary forcing")
        source = replay
        hashes = verified["files"]
        roots = data(check_file(replay / "root-check.json", hashes["root-check.json"]))
        if (roots["passed"] is not True or roots["native_frames_checked"] != verified["native_output_frames"]
                or not math.isclose(roots["end_s"], END_TIMES[case], rel_tol=0, abs_tol=1e-8)):
            raise ValueError(f"{replay}: corrected replay has an inconsistent root-pressure audit")
        expected_count = roots["atlas_frames"]
        provenance = {
            "scalar_clone_map": verified["scalar_clone_map"],
            "corrected_replay_verification_sha256": digest(replay / "verification.json"),
            "source_corrected_manifest_sha256": verified["source_corrected_manifest_sha256"],
        }
    results = {}
    for name in ("tissue", "networks"):
        series = f"atlas-fields/{name}.pvd"
        index = check_file(replay / series, hashes[series] if hashes is not None else None)
        results[name] = publish_series(index, output / f"lungs-{name}.pvd", source,
                                       expected_end=END_TIMES[case], expected_count=expected_count, hashes=hashes)
    for name in ("root-series.csv", "lobe-volume.csv"):
        shutil.copyfile(check_file(replay / name, hashes[name] if hashes is not None else None), output / name)
    receipt(output, "lung-results.json", {
        **selection, "model": "4C bilateral Z-Anatomy", "geometry_sha256": FOURC_GEOMETRY,
        "pulmonary_csv_sha256": digest(pressure), "series": results, **provenance,
    })


def alveoli(root, selection, output):
    case = selection["case"]
    source = root / "alveoli" / case
    complete = data(check_file(source / "completion.json"))
    end = END_TIMES[case]
    if (complete["case"] != case or complete["returncode"] != 0
            or not math.isclose(complete["actual_end_s"], end, abs_tol=1e-8)):
        raise ValueError(f"{source}: the paired alveolar solve did not complete")
    for path, expected in complete["source_deformation_archives_sha256"].items():
        if Path(path).parts[0] != case:
            raise ValueError(f"{source}: alveolar gradient uses another pressure profile")
        check_file(within(root / "lungs" / case, root / "lungs" / path), expected)
    if complete["lobe"] != 5 or complete["element_index_zero_based"] != 1482:
        raise ValueError(f"{source}: alveolar gradient is from a different pulmonary element")
    protocol = data(check_file(source / "input.json", complete["solver_input_sha256"]))
    check_file(source / "cell.msh", complete["mesh_sha256"])
    audit_path = root / "analysis" / "alveoli" / case / "verification.json"
    audit = data(check_file(audit_path))
    if (audit.get("case") != case or audit.get("returncode") != 0
            or not math.isclose(audit["native_end_s"], end, abs_tol=1e-8)
            or audit["cardiopulmonary_source_sha256"] != complete["source_deformation_archives_sha256"]):
        raise ValueError(f"{source}: expected a successful audit of the selected periodic cell")
    macro = check_file(source / "output" / "cell_macroscopic_quantities.txt",
                       audit["macroscopic_output_sha256"])
    provenance = {}
    corrected = corrected_lung_replay(root, case)
    if corrected:
        folder, verified = corrected
        path = check_file(folder / "deformation-audit.json", verified["files"]["deformation-audit.json"])
        comparison = data(path)
        roundoff = 64 * math.ulp(1.0)
        if (comparison["case"] != case
                or comparison["source_archive_verification_sha256"] != verified["source_archive_verification_sha256"]
                or comparison["reference_exadg_input_sha256"] != complete["solver_input_sha256"]
                or comparison["exadg_macroscopic_output"]["sha256"] != audit["macroscopic_output_sha256"]
                or comparison["tetrahedron_index_zero_based"] != complete["element_index_zero_based"]
                or comparison["lobe"] != complete["lobe"]
                or not all(0 <= comparison[key] <= roundoff for key in
                           ("peak_abs_delta_F", "peak_abs_delta_F_on_exadg_step_grid"))):
            raise ValueError(f"{folder}: corrected 4C driver requires a matching ExaDG run")
        provenance["corrected_deformation_audit_sha256"] = digest(path)
    shutil.copyfile(macro, output / "alveolar-quantities.txt")
    shutil.copyfile(check_file(source / "deformation.csv"), output / "alveolar-deformation.csv")

    interval = float(protocol["Application"]["OutputInterval"])
    steps = round(end / interval)
    if not math.isclose(steps * interval, end, abs_tol=1e-8):
        raise ValueError(f"{source}: no exact registered alveolar output clock")
    root_tag = ET.Element("VTKFile", type="Collection", version="0.1", byte_order="LittleEndian")
    series = ET.SubElement(root_tag, "Collection")
    for index in range(steps + 1):
        grid = within(source, source / "output" / "vtu" / f"cell_{index:04d}.pvtu")
        parts = ET.parse(check_file(grid)).findall(".//Piece[@Source]")
        if not parts:
            raise ValueError(f"{grid}: empty parallel alveolar frame")
        for part in parts:
            check_file(within(source, grid.parent / part.attrib["Source"]))
        ET.SubElement(series, "DataSet", timestep=f"{min(index * interval, end):.12g}",
                      group="", part="0", file=str(grid))
    ET.ElementTree(root_tag).write(output / "alveolar-cell.pvd", encoding="utf-8", xml_declaration=True)
    if steps + 1 != audit["native_field_frames"]:
        raise ValueError(f"{source}: field count differs from the independent audit")
    receipt(output, "alveolar-results.json", {
        **complete, "published_frames": steps + 1, "scientific_audit_sha256": digest(audit_path), **provenance,
    })


def brain_parameters(root, selection, output):
    regional = regional_mre(root, selection)
    archive = root
    native_checksums = {}
    if regional:
        archive, _, _, native_checksums, regional_mesh = regional
    source, provenance = organ_source(archive, "brain-immersx", selection)
    parameters = check_file(source / "parameters.prm").read_text()
    mount_values = {
        "Grid generator": "mesh.vtk",
        "Directory": "network",
        "Inflow CSV file": "inflow-M1.csv",
        "Venous pressure CSV file": "outflow-jugular.csv",
    }
    inputs = {}
    for key, name in mount_values.items():
        pattern = rf"^([ \t]*set {re.escape(key)}[ \t]*=[ \t]*)(\S.*?)[ \t]*$"
        matches = list(re.finditer(pattern, parameters, flags=re.MULTILINE))
        if len(matches) != 1:
            raise ValueError(f"{source}: expected one {key} in the native PRM")
        # Mesh basenames may retain the upstream descriptive names.
        original = Path(matches[0][2])
        target = source / (original.name if key == "Grid generator" and (source / original.name).is_file()
                           else name)
        if key == "Directory":
            target = root / "inputs" / "brain-immersx" / "network"
            inputs[key] = digest(check_file(target / "manifest", BRAIN_CCO_MANIFEST))
        else:
            expected = native_checksums[target.name] if regional else None
            inputs[key] = digest(check_file(within(source, target), expected))
            if regional and key == "Grid generator" and target.resolve() != regional_mesh:
                raise ValueError(f"{source}: CORAL input selects a different material mesh")
        parameters = re.sub(pattern, lambda match: match[1] + str(target), parameters, flags=re.MULTILINE)
    (output / "brain-coral.prm").write_text(parameters)
    receipt(output, "brain-coral-inputs.json", {
        "provenance": provenance, "native_inputs_sha256": inputs,
        "parameter_sha256": digest(output / "brain-coral.prm"),
    })


def prepare_mounts(root, destination, brain_source=None):
    root = root.resolve(strict=True)
    mounts = []

    def mount(path, relative):
        mounts.append({
            "type": "bind", "source": str(path), "target": str(DATA_ROOT / relative),
            "read_only": True, "bind": {"create_host_path": False},
        })

    # Resolve archive links on the host. Mount each case directly so a
    # parent bind cannot hide its case and input mounts inside Compose.
    locations = [Path("mox"), Path("mox-pulmonary-subset"), Path("inputs/brain-immersx/network"),
                 Path("analysis/brain")]
    locations.extend(Path(group) / case for group in
                     ("systemic", "liver", "brain", "brain-immersx", "lungs", "pulmonary", "alveoli",
                      "inputs/ports", "analysis/liver", "analysis/brain-immersx", "analysis/alveoli")
                     for case in CASE_IDS)
    mre = Path("brain-mre-coral")
    for case in CASE_IDS:
        if (root / mre / "replay" / case / "source.json").is_file():
            locations.extend(mre / group / case for group in ("brain-immersx", "analysis/brain-immersx", "replay"))
            receipt_path = mre / "receipts/brain-immersx" / f"{case}.json"
            mount(check_file(root / receipt_path).resolve(), receipt_path)
            audit_receipt = mre / "receipts/analysis/brain-immersx" / f"{case}.json"
            mount(check_file(root / audit_receipt).resolve(), audit_receipt)
    if (root / "brain-materials.json").is_file():
        mount((root / "brain-materials.json").resolve(), Path("brain-materials.json"))
    for relative in locations:
        candidate = root / relative
        if candidate.is_dir():
            mount(candidate.resolve(), relative)
    for case in CASE_IDS:
        corrected = corrected_lung_path(case)
        if (root / corrected / "verification.json").is_file():
            mount((root / corrected).resolve(), corrected)
        for ledger in ("receipts/liver", "receipts/analysis/liver"):
            liver_receipt = Path(ledger) / f"{case}.json"
            if (root / liver_receipt).is_file():
                mount((root / liver_receipt).resolve(), liver_receipt)
        protocol = root / "lungs" / case / "full" / "input-receipt.json"
        receipt_target = Path("lung-protocol") / f"{case}.json"
        if protocol.is_file():
            mount(protocol.resolve(), receipt_target)
    services = {
        name: {"volumes": mounts} for name in ("coral-ssh-slurm", "coral-visualizer")
    }
    if brain_source is not None:
        brain_source = brain_source.resolve(strict=True)
        check_file(brain_source / "app.cc",
                   "08a606a461fa524bf819556f879712e9340da4a513351fc2ffd500b854642280")
        services["coral-ssh-slurm"].update({
            "image": "dealiix/virtual-human-execution:z-anatomy-paper-brain-coral",
            "build": {"target": "brain-coral-execution",
                      "additional_contexts": {"brain-native-source": str(brain_source)}},
        })
    receipt(destination.parent, destination.name, {"services": services})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DATA_ROOT)
    actions = parser.add_subparsers(dest="action", required=True)
    mounts = actions.add_parser("mounts")
    mounts.add_argument("destination", type=Path)
    mounts.add_argument("--brain-source", type=Path)
    for action in ("mox", "circulation", "liver", "brain", "brain-immersx", "lungs", "alveoli", "brain-parameters"):
        command = actions.add_parser(action)
        command.add_argument("output", type=Path)
        command.add_argument("source", type=Path)
    args = parser.parse_args()
    if args.action == "mounts":
        prepare_mounts(args.root, args.destination, args.brain_source)
        return
    args.output.mkdir(parents=True, exist_ok=True)
    selection = data(args.source)
    if args.action == "mox":
        mox(args.root, selection["condition"]["value"], args.output)
    elif args.action in ("liver", "brain", "brain-immersx"):
        organ(args.root, args.action, selection, args.output)
    else:
        {"circulation": circulation, "lungs": lungs, "alveoli": alveoli, "brain-parameters": brain_parameters}[
            args.action](args.root, selection, args.output)


if __name__ == "__main__":
    main()
