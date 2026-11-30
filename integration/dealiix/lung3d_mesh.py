"""TET4 tissue meshes from segmented lung masks in physical millimetres."""

from collections import Counter
from itertools import combinations


def _smooth_surface(mask, affine, smoothing_mm):
    import numpy as np
    from scipy.ndimage import binary_fill_holes, gaussian_filter
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from skimage.measure import marching_cubes

    linear = affine[:3, :3]
    spacing = np.linalg.norm(linear, axis=0)
    if np.any(spacing == 0):
        raise ValueError("Lung surface extraction requires nonzero NIfTI voxel spacing")
    basis = linear / spacing
    if not np.allclose(basis.T @ basis, np.eye(3)):
        raise ValueError("Lung surface extraction requires orthogonal NIfTI axes")
    indices = np.nonzero(mask)
    first = np.array([axis.min() for axis in indices])
    stop = np.array([axis.max() + 1 for axis in indices])
    region = tuple(slice(a, b) for a, b in zip(first, stop))
    padding = np.ceil(4 * smoothing_mm / spacing).astype(int) + 2
    padded = np.pad(binary_fill_holes(mask[region]), [(n, n) for n in padding])
    smooth = gaussian_filter(padded.astype(np.float32), smoothing_mm / spacing, mode="constant")
    vertices, faces, _, _ = marching_cubes(smooth, .5, spacing=spacing, allow_degenerate=False)
    vertices = vertices @ basis.T + linear @ (first - padding) + affine[:3, 3]

    # Remove tiny disconnected iso-surface components before simplification.
    sides = np.concatenate((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    graph = coo_matrix((np.ones(len(sides)), sides.T), shape=(len(vertices), len(vertices)))
    _, components = connected_components(graph, directed=False)
    owner = components[faces[:, 0]]
    faces = faces[owner == np.argmax(np.bincount(owner))]
    used, index = np.unique(faces, return_inverse=True)
    return vertices[used], index.reshape(-1, 3).astype(np.int32)


def _require_closed_surface(faces):
    edges = Counter(tuple(sorted(edge)) for face in faces for edge in combinations(face, 2))
    if set(edges.values()) != {2}:
        raise ValueError("Lung surface has open or nonmanifold edges")


def smooth_tetrahedra(mask, affine_mm, *, smoothing_mm, surface_triangles, target_tetra_volume_mm3):
    """Reconstruct, simplify and fill a closed lobe surface in physical coordinates."""
    import fast_simplification
    import numpy as np
    import tetgen

    mask = np.asarray(mask, dtype=bool)
    affine_mm = np.asarray(affine_mm, dtype=float)
    if mask.ndim != 3 or not mask.any() or affine_mm.shape != (4, 4) or not np.isfinite(affine_mm).all():
        raise ValueError("Expected a nonempty lung mask and a finite 4x4 affine")
    if smoothing_mm <= 0 or surface_triangles < 4 or target_tetra_volume_mm3 <= 0:
        raise ValueError("Lung meshing requires positive smoothing and tetrahedron volume targets")
    vertices, faces = _smooth_surface(mask, affine_mm, smoothing_mm)
    vertices, faces = fast_simplification.simplify(vertices, faces, target_count=surface_triangles)
    _require_closed_surface(faces)

    points, tetrahedra, *_ = tetgen.TetGen(vertices, faces).tetrahedralize(
        plc=True, quality=True, minratio=1.8, mindihedral=8, fixedvolume=True,
        maxvolume=target_tetra_volume_mm3, quiet=True, nobisect=True, steinerleft=12000,
    )
    corners = points[tetrahedra]
    jacobians = np.linalg.det(corners[:, 1:] - corners[:, :1])
    if not np.isfinite(jacobians).all() or np.any(abs(jacobians) < 1e-7):
        raise ValueError("Lung mesh contains a degenerate tetrahedron")
    inverted = jacobians < 0
    tetrahedra[inverted] = tetrahedra[inverted][:, [0, 2, 1, 3]]
    face_counts = Counter(tuple(sorted(face)) for cell in tetrahedra for face in combinations(cell, 3))
    if any(count > 2 for count in face_counts.values()):
        raise ValueError("Lung mesh contains a nonmanifold tetrahedron face")
    _require_closed_surface(face for face, count in face_counts.items() if count == 1)

    volumes = np.abs(jacobians) / 6
    lengths_squared = sum(np.sum((corners[:, a] - corners[:, b]) ** 2, axis=1)
                          for a, b in combinations(range(4), 2))
    mean_ratio = 12 * (3 * volumes) ** (2 / 3) / lengths_squared
    bounds = np.stack((points.min(axis=0), points.max(axis=0)))
    return {
        "points_mm": points.tolist(),
        "tetrahedra": tetrahedra.tolist(),
        "mesh_statistics": {
            "surface_triangles": int(len(faces)),
            "bounds_RAS_mm": bounds.tolist(),
            "extent_RAS_mm": (bounds[1] - bounds[0]).tolist(),
            "volume_ml": float(volumes.sum() / 1000),
            "tetra_volume_range_mm3": [float(volumes.min()), float(volumes.max())],
            "tetra_mean_ratio_min": float(mean_ratio.min()),
        },
    }


def air_reference_face(tissue, airway_root_mm):
    """Return an exterior triangle for the fixed-volume model's air pressure reference."""
    coordinates = tissue["points_mm"]
    counts = Counter(tuple(sorted(face)) for cell in tissue["tetrahedra"]
                     for face in combinations(cell, 3))

    def distance_squared(face):
        centroid = [sum(values) / 3 for values in zip(*(coordinates[i] for i in face))]
        return sum((x - y) ** 2 for x, y in zip(centroid, airway_root_mm))

    return list(max((face for face, incidence in counts.items() if incidence == 1),
                    key=distance_squared))


def point_membership(tissue, points_mm):
    """Return whether each point lies strictly inside exactly one tetrahedron."""
    import numpy as np

    corners = np.asarray(tissue["points_mm"])[tissue["tetrahedra"]]
    edges = (corners[:, 1:] - corners[:, :1]).transpose(0, 2, 1)
    inverse_edges = np.linalg.inv(edges)
    points = np.asarray(points_mm).reshape(-1, 3)
    membership = np.zeros(len(points), dtype=bool)
    for start in range(0, len(points), 64):
        batch = points[start:start + 64]
        displacement = batch[:, None, :] - corners[None, :, 0, :]
        weights = np.einsum("tij,ptj->pti", inverse_edges, displacement)
        interior = (weights.min(axis=2) > 1e-10) & (weights.sum(axis=2) < 1 - 1e-10)
        membership[start:start + 64] = np.count_nonzero(interior, axis=1) == 1
    return membership
