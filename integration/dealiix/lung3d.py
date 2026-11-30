"""Verify and prepare anatomical geometry from the pinned Lung3D case."""

import argparse
import json
from pathlib import Path

import numpy as np

from .sources import sha256


CASE = "lung3d_00002"
DATASET = "https://zenodo.org/records/20114109"
PROFILES = {
    "tiny": ((5,), 2.5, 220, 3000),
    "small": ((5,), 2.5, 420, 1500),
    "large": ((4, 5), 4.5, 240, 3500),
}
SOURCE_SHA256 = {
    "lobe": "440983e98540baea838e693bab29c626e7c6aa2699237b6a12d02c252dcf6e8b",
    "artery": "01b93964786710008f7e255a805931e80fa5a326bb7b204d6f8e11ab2fd4e8b9",
    "vein": "7a992d3d8c4cd6b627e72c9da9d7ad7fc8449f35f51aeb6b32fe6770c1d816eb",
    "airway": "f4e85a9c90b95ab6fd708bc49b8b5b5595c9d43f5659a6419fb250a9364547ce",
}


def load_case(source):
    import nibabel

    images = {}
    for name, expected in SOURCE_SHA256.items():
        path = source / f"{name}.nii.gz"
        if sha256(path) != expected:
            raise ValueError(f"Lung3D {CASE} checksum mismatch: {path}")
        images[name] = nibabel.load(path)
    lobes = images.pop("lobe")
    if any(
        image.shape != lobes.shape or image.header.get_xyzt_units()[0] != "mm"
        or not np.array_equal(image.affine, lobes.affine)
        for image in (lobes, *images.values())
    ):
        raise ValueError("Lung3D masks require co-registered coordinates in millimetres")
    masks = {name: np.asanyarray(image.dataobj) != 0 for name, image in images.items()}
    return np.asanyarray(lobes.dataobj), masks, lobes.affine


def build_geometry(source, size):
    from .lung3d_mesh import air_reference_face, point_membership, smooth_tetrahedra
    from .lung3d_trees import extract_trees

    lobes, masks, affine = load_case(source)
    labels, smoothing, triangles, tetra_volume = PROFILES[size]
    lobe_mask = np.isin(lobes, labels)
    terminal_regions = np.where(lobe_mask, lobes, 0)
    # Select identical anatomical terminal locations for both lobe resolutions.
    grids = {}
    for name, (lobar_labels, sigma, faces, volume) in PROFILES.items():
        if lobar_labels == labels:
            grids[name] = smooth_tetrahedra(
                lobe_mask, affine, smoothing_mm=sigma, surface_triangles=faces,
                target_tetra_volume_mm3=volume,
            )

    def common_membership(points):
        return np.logical_and.reduce([point_membership(grid, points) for grid in grids.values()])

    trees = extract_trees(
        lobe_mask, affine, masks, terminal_regions=terminal_regions, terminal_membership=common_membership
    )
    tissue = grids[size]
    airway = trees["airway"]
    voxel_extent = np.ptp(np.nonzero(lobe_mask), axis=1) + 1
    return {
        **tissue,
        "trees": trees,
        "air_boundary": air_reference_face(tissue, airway["points_mm"][airway["root"]]),
        "size": size,
        "source": {
            "dataset": DATASET,
            "case": CASE,
            "license": "CC BY 4.0",
            "lobes": labels,
            "surface_smoothing_mm": smoothing,
            "target_surface_triangles": triangles,
            "target_tetra_volume_mm3": tetra_volume,
            "segmented_extent_ras_mm": (np.abs(affine[:3, :3]) @ voxel_extent).tolist(),
            "segmented_volume_ml": float(lobe_mask.sum() * abs(np.linalg.det(affine[:3, :3])) / 1000),
            "original_nifti_sha256": SOURCE_SHA256,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help=f"Directory of {CASE} masks")
    parser.add_argument("--size", required=True, choices=tuple(PROFILES))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file for the geometry")
    try:
        geometry = build_geometry(args.source, args.size)
        with args.output.open("x") as stream:
            json.dump(geometry, stream, separators=(",", ":"), allow_nan=False)
            stream.write("\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
