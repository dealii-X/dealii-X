"""Expose the atlas-to-4C preparation as independently inspectable stages."""

import argparse
import gzip
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

SHARED = Path("/app/shared-data/virtual-human")
ATLAS = SHARED / "compute/atlas-pulmonary"
sys.path[:0] = [str(SHARED / "atlas-meshing-python"), str(ATLAS / "implementation")]

import numpy as np
import pyvista as pv
import yaml
from scipy.spatial import cKDTree

from build_assets import NETWORKS, SIZES, choose_cell, write_gzip
from build_networks import boundaries, build
from demo_runtime import ASSETS, align_pvd, configuration, iheart_signal, save
from native_mesher import _require_closed_surface, _smooth_surface
from native_render import _anatomical_mesh
from pulmonary_split import load_adapter
from read_atlas import curves


SIDES = ((1, 2), (3, 4, 5))


def settings(path):
    values = json.loads(path.read_text())
    return {key: item.get("value") if isinstance(item, dict) else item for key, item in values.items()}


def extract_surfaces(output, image):
    labelled = pv.read(image)
    centers = labelled.cell_centers().points * 1000
    labels = np.asarray(labelled.cell_data["anatomical_id"])
    if set(labels) != set(range(1, 6)):
        raise ValueError("The atlas volume must identify all five lobes")
    spacing = 3.0
    origin = centers.min(axis=0)
    indices = np.rint((centers - origin) / spacing).astype(int)
    np.testing.assert_allclose(centers, origin + spacing * indices, rtol=0, atol=2e-6)
    grid = np.zeros(tuple(indices.max(axis=0) + 1), dtype=np.uint8)
    grid[tuple(indices.T)] = labels
    affine = np.eye(4)
    affine[:3, :3] *= spacing
    affine[:3, 3] = origin

    surfaces = []
    for side, lobes in enumerate(SIDES):
        vertices, faces = _smooth_surface(np.isin(grid, lobes), affine, smoothing_mm=3)
        _require_closed_surface(faces)
        surface = pv.PolyData(vertices, np.column_stack((np.full(len(faces), 3), faces)).ravel())
        surface.cell_data["lung_side"] = np.full(len(faces), side, dtype=np.int16)
        surfaces.append(surface)
    bilateral = surfaces[0].append_polydata(surfaces[1])
    bilateral.field_data["atlas_cell_centers_mm"] = centers
    bilateral.field_data["atlas_lobe_ids"] = labels
    bilateral.save(output / "lung-surfaces.vtp")


def volume_mesh(output, surface_file, mesh_parameters, airway_paths):
    import fast_simplification
    import tetgen

    resolution = settings(mesh_parameters)["resolution"]
    if resolution not in SIZES:
        raise ValueError(f"Unknown lung mesh resolution: {resolution}")
    target_faces, target_volume, _ = SIZES[resolution]
    source = pv.read(surface_file)
    centers = source.field_data["atlas_cell_centers_mm"]
    labels = source.field_data["atlas_lobe_ids"]
    triangles = source.faces.reshape(-1, 4)[:, 1:]
    geometry = {"points_mm": [], "tetrahedra": [], "cell_lobe_ids": [], "sides": []}
    for side, lobes in enumerate(SIDES):
        faces = triangles[source.cell_data["lung_side"] == side]
        used, local = np.unique(faces, return_inverse=True)
        points, faces = fast_simplification.simplify(source.points[used], local.reshape(-1, 3), target_count=target_faces)
        _require_closed_surface(faces)
        points, cells, *_ = tetgen.TetGen(points, faces).tetrahedralize(
            plc=True, quality=True, minratio=1.8, mindihedral=8,
            fixedvolume=True, maxvolume=target_volume, quiet=True, nobisect=True,
            steinerleft=12000,
        )
        corners = points[cells]
        determinants = np.linalg.det(corners[:, 1:] - corners[:, :1])
        if not np.isfinite(determinants).all() or np.any(abs(determinants) < 1e-7):
            raise ValueError("The volume mesh contains a degenerate tetrahedron")
        inverted = determinants < 0
        cells[inverted] = cells[inverted][:, [0, 2, 1, 3]]
        selected = np.isin(labels, lobes)
        nearest = cKDTree(centers[selected]).query(corners.mean(axis=1))[1]
        offset = len(geometry["points_mm"])
        geometry["points_mm"].extend(points.tolist())
        geometry["tetrahedra"].extend((cells + offset).tolist())
        geometry["cell_lobe_ids"].extend(labels[selected][nearest].tolist())
        geometry["sides"].append({"side": ("left", "right")[side], "start": offset,
                                  "end": offset + len(points), "tets": len(cells)})

    paths = curves(ATLAS, airway_paths)
    geometry["trees"] = {family: build(family, paths[family], geometry)[0] for family in NETWORKS}
    geometry["air_boundary"], geometry["anchor_boundary"] = boundaries(geometry, geometry["trees"])
    deck = yaml.safe_load(_anatomical_mesh(geometry))
    deck["DSURF-NODE TOPOLOGY"].extend(f"NODE {node + 1} DSURFACE 2" for node in geometry["anchor_boundary"])
    write_gzip(output / "lung-geometry.json.gz", json.dumps(geometry, separators=(",", ":")))
    write_gzip(output / "lung-mesh.4C.yml.gz", yaml.safe_dump(deck, sort_keys=False, width=100000))
    tetrahedra = np.asarray(geometry["tetrahedra"])
    volume = pv.UnstructuredGrid(
        np.column_stack((np.full(len(tetrahedra), 4), tetrahedra)).ravel(),
        np.full(len(tetrahedra), pv.CellType.TETRA, dtype=np.uint8),
        np.asarray(geometry["points_mm"]),
    )
    volume.cell_data["lobe_id"] = np.asarray(geometry["cell_lobe_ids"])
    volume.save(output / "lung-volume.vtu")
    save(output / "lung-mesh-information.json", {
        "size": resolution, "tissue_tetrahedra": len(geometry["tetrahedra"]),
        "network_coupled_tips": {family: len(tree["terminals"]) for family, tree in geometry["trees"].items()},
        "alveolar_sampling": choose_cell(geometry),
    })


def prepare_boundary(output, request_file, heart_file, normal_pressure, severe_pressure):
    request = configuration(request_file)
    source = normal_pressure if request["condition"] == "normal_pressure" else severe_pressure
    recorded = np.genfromtxt(source, delimiter=",", names=True)
    time = recorded["t_s"]
    start, end = request["start_s"], request["end_s"]
    if not (time[0] == 0 <= start < end <= time[-1]) or not np.all(np.diff(time) > 0):
        raise ValueError(f"{source}: arterial data do not cover the simulation window")
    heart_time, heart_pressure = zip(*iheart_signal(heart_file, request, "pVENPUL"))
    requested = np.union1d(time, (start, end))
    arterial = np.interp(requested, time, recorded["p_arterial_Pa"])
    venous = np.interp(requested, time, recorded["pVENPUL_MOX_Pa"])
    inside = (requested >= start) & (requested <= end)
    # Keep the source history outside the run, but derive the applied venous
    # pressure directly from the selected iHeart trace inside the run.
    venous[inside] = np.interp(requested[inside], heart_time, heart_pressure) * 133.322
    if not np.all(np.isfinite(arterial[inside])) or not np.all(np.isfinite(venous[inside])):
        raise ValueError("Non-finite pulmonary boundary pressures")
    with (output / "lung-boundary.csv").open("w") as stream:
        np.savetxt(stream, np.column_stack((requested, arterial, venous)), fmt="%.17g",
                   delimiter=",", header="t_s,p_arterial_Pa,pVENPUL_MOX_Pa", comments="")


def prepare_explicit_deck(output, request_file, material_file, mesh_info_file, mesh_file,
                          boundary_file, normal_template, severe_template):
    case = configuration(request_file)["condition"]
    template = normal_template if case == "normal_pressure" else severe_template
    with TemporaryDirectory(dir=output) as source:
        common = Path(source)
        with gzip.open(common / f"{case}.csv.gz", "wb") as stream:
            stream.write(boundary_file.read_bytes())
        (common / f"{case}-full.yaml").symlink_to(template)
        prepare_deck(output, request_file, material_file, mesh_info_file, mesh_file, common=common)


def prepare_deck(output, request_file, material_file, mesh_info_file, mesh_file, heart_file=None, *, common=None):
    adapter = load_adapter()
    mesh_info = json.loads(mesh_info_file.read_text())
    request = configuration(request_file)
    request["size"] = mesh_info["size"]
    case, start, end = (request[key] for key in ("condition", "start_s", "end_s"))
    steps = max(1, math.ceil((end - start) / 0.01 - 1e-12))
    assets = ASSETS / "pulmonary"
    manifest = {**mesh_info, "fourc_mesh_file": str(mesh_file)}
    deck = adapter.fourc_input(
        manifest, assets, common or assets / "inputs", case, output, start, end, (end - start) / steps, steps
    )
    model = yaml.safe_load(deck.read_text())
    if heart_file is not None:
        time, pressure = zip(*iheart_signal(heart_file, request, "pVENPUL"))
        venous = model["FUNCT6"][1]
        # iHeart pressures are in mmHg, while the 4C deck uses kPa.
        values = np.interp(np.asarray(venous["TIMES"]) + start, time, pressure) * 0.133322
        venous["VALUES"] = values.tolist()
        initial = (model["FUNCT5"][1]["VALUES"][0] + float(values[0])) / 2
        model["FUNCT1"][2]["SYMBOLIC_FUNCTION_OF_SPACE_TIME"] = str(initial)
    material = settings(material_file)
    young, poisson = float(material["young_kpa"]), float(material["poisson_ratio"])
    if not math.isfinite(young) or young <= 0 or not -1 < poisson < 0.5:
        raise ValueError("Set a positive tissue Young's modulus and a Poisson ratio between -1 and 0.5")
    tissue = next(item["MAT_Struct_StVenantKirchhoff"] for item in model["MATERIALS"] if item["MAT"] == 20)
    tissue.update(YOUNG=young, NUE=poisson)
    deck.write_text(yaml.safe_dump(model, sort_keys=False, width=100000))
    save(output / "lung-case.json", {"request": request, "steps": steps,
         "sampling": mesh_info["alveolar_sampling"], "material": {"young_kpa": young, "poisson_ratio": poisson}})


def run_fourc(output, deck, case_file):
    import shutil

    adapter = load_adapter()
    native = output / "lung"
    native.mkdir()
    shutil.copyfile(deck, native / "lung.4C.yaml")
    adapter.execute(adapter.fourc_command(native), native, "solver.log")
    case = json.loads(case_file.read_text())
    start, end = (case["request"][key] for key in ("start_s", "end_s"))
    frames = adapter.collection(native / "lung-structure.pvd")
    times = np.asarray([time for time, _ in frames])
    np.testing.assert_allclose(times, np.linspace(0, end - start, case["steps"] + 1), atol=adapter.TOL, rtol=0)
    adapter.publish_collection(output / "lungs-tissue.pvd", ((time + start, path) for time, path in frames), start)


def publish_lung_series(output, native_series, case_file):
    adapter = load_adapter()
    case = json.loads(case_file.read_text())
    start, end = (case["request"][key] for key in ("start_s", "end_s"))
    times = [time for time, _ in adapter.collection(native_series)]
    np.testing.assert_allclose(times, np.linspace(0, end - start, case["steps"] + 1), atol=adapter.TOL, rtol=0)
    align_pvd(native_series, output / "lungs-tissue.pvd", native_series.parent, start, end)


def sample_deformation(output, series, geometry_file, case_file):
    adapter = load_adapter()
    case = json.loads(case_file.read_text())
    request = case["request"]
    with gzip.open(geometry_file, "rt") as stream:
        geometry = json.load(stream)
    sample = case["sampling"]["cell_index_zero_based"]
    corners = np.asarray(geometry["points_mm"])[geometry["tetrahedra"][sample]]
    frames = adapter.collection(series)
    times = np.array([time - request["start_s"] for time, _ in frames])
    duration = request["end_s"] - request["start_s"]
    expected = np.linspace(0, duration, case["steps"] + 1)
    np.testing.assert_allclose(times, expected, atol=adapter.TOL, rtol=0)
    gradients = adapter.deformation(frames, corners)
    manifest = ASSETS / "pulmonary" / request["size"] / "manifest.json"
    save(output / "alveolar-deformation.json", {
        "version": 1, "request": request, "manifest_sha256": adapter.sha256(manifest),
        "times": expected.tolist(), "gradients": gradients.tolist(),
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="stage", required=True)
    for name, run, inputs in (
        ("surfaces", extract_surfaces, ("image",)),
        ("volume", volume_mesh, ("surface", "mesh_parameters", "airway_paths")),
        ("boundary", prepare_boundary, ("request", "heart", "normal_pressure", "severe_pressure")),
        ("deck", prepare_deck, ("request", "material", "mesh_info", "mesh")),
        ("explicit-deck", prepare_explicit_deck,
         ("request", "material", "mesh_info", "mesh", "boundary", "normal_template", "severe_template")),
        ("solve", run_fourc, ("deck", "case")),
        ("publish", publish_lung_series, ("native_series", "case")),
        ("deformation", sample_deformation, ("series", "geometry", "case")),
    ):
        command = commands.add_parser(name)
        command.add_argument("output", type=Path)
        for field in inputs:
            command.add_argument(field, type=Path)
        if name == "deck":
            command.add_argument("heart", type=Path, nargs="?")
        command.set_defaults(run=run, inputs=inputs)
    args = parser.parse_args()
    inputs = [getattr(args, field).resolve(strict=True) for field in args.inputs]
    if args.stage == "deck" and args.heart is not None:
        inputs.append(args.heart.resolve(strict=True))
    args.run(args.output.resolve(), *inputs)


if __name__ == "__main__":
    main()
