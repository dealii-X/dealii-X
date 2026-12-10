"""Extract branched physical centerlines from co-registered Lung3D masks."""

from itertools import product

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from skimage.morphology import skeletonize


_NEIGHBORS = tuple(offset for offset in product((-1, 0, 1), repeat=3) if offset > (0, 0, 0))
_BOUNDARY_OFFSETS = np.asarray(tuple(product((-1e-7, 1e-7), repeat=3)))
_HILAR_SHELL_MM = 24.0
_MAX_TERMINAL_TRIM_MM = 12.0
_MIN_BRANCH_MM = 4.0
_MAX_SEGMENT_MM = 8.0
_CENTERLINE_TOLERANCE_MM = 0.5


def _skeleton_graph(support, spacing):
    voxels = np.argwhere(skeletonize(support))
    indices = np.arange(len(voxels), dtype=np.int32)
    lookup = np.full(np.asarray(support.shape) + 2, -1, dtype=np.int32)
    padded = voxels + 1
    lookup[tuple(padded.T)] = indices
    starts, ends, lengths = [], [], []
    for offset in _NEIGHBORS:
        neighbor = lookup[tuple((padded + offset).T)]
        adjacent = neighbor >= 0
        starts.append(indices[adjacent])
        ends.append(neighbor[adjacent])
        length = np.linalg.norm(spacing * offset)
        lengths.append(np.full(np.count_nonzero(adjacent), length))
    graph = coo_matrix(
        (np.concatenate(lengths), (np.concatenate(starts), np.concatenate(ends))),
        shape=(len(voxels),) * 2,
    ).tocsr()
    return voxels, graph + graph.T


def _inside_lumen(points, lumen, spacing):
    coordinates = points / spacing
    supported = ndimage.map_coordinates(lumen, coordinates.T, order=0)
    # A native diagonal edge can pass through a shared voxel edge or corner.
    # Accept a boundary sample if it belongs to any incident foreground voxel.
    uncertain = np.flatnonzero(
        ~supported & np.any(np.isclose(coordinates % 1, 0.5, rtol=0, atol=1e-8), axis=1)
    )
    if len(uncertain):
        adjacent = coordinates[uncertain, None, :] + _BOUNDARY_OFFSETS
        supported[uncertain] = ndimage.map_coordinates(
            lumen, adjacent.reshape(-1, 3).T, order=0
        ).reshape(len(uncertain), -1).any(axis=1)
    return supported


def _chord_samples(start, end, spacing):
    subdivisions = max(2, int(np.ceil(4 * np.linalg.norm(end - start) / spacing.min())))
    return np.linspace(start, end, subdivisions + 1)


def _supported_chord(start, end, lumen, spacing):
    # A segment is inside the mask exactly when it is supported between
    # consecutive crossings of the faces of the native foreground voxels.
    begin = start / spacing
    finish = end / spacing
    fractions = [0.0, 1.0]
    for a, b in zip(begin, finish):
        if abs(a - b) > 1e-12:
            faces = np.arange(np.ceil(min(a, b) - 0.5), np.floor(max(a, b) - 0.5) + 1) + 0.5
            crossings = (faces - a) / (b - a)
            fractions.extend(crossings[(crossings > 1e-10) & (crossings < 1 - 1e-10)])
    fractions = np.sort(fractions)
    midpoints = (fractions[:-1] + fractions[1:]) / 2
    samples = start + np.r_[0, midpoints, 1][:, None] * (end - start)
    return _inside_lumen(samples, lumen, spacing).all()


def _simplify(points, lumen, spacing):
    """Retain short supported chords with a bounded centerline deviation."""
    retained = [0]
    start = 0
    while start + 1 < len(points):
        end = start
        for candidate in range(start + 1, len(points)):
            delta = points[candidate] - points[start]
            length = np.linalg.norm(delta)
            if length > _MAX_SEGMENT_MM or length <= 1e-10:
                break
            interior = points[start + 1:candidate] - points[start]
            fractions = np.clip(interior @ delta / length**2, 0, 1)
            errors = np.linalg.norm(interior - fractions[:, None] * delta, axis=1)
            if np.any(errors > _CENTERLINE_TOLERANCE_MM) or not _supported_chord(
                points[start], points[candidate], lumen, spacing
            ):
                break
            end = candidate
        if end == start:
            return None
        retained.append(end)
        start = end
    return points[retained]


def _centerline(path, positions, lumen, spacing):
    points = positions[path]
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    sample_arc = np.linspace(0, arc[-1], max(2, int(np.ceil(arc[-1] / 0.5)) + 1))
    resampled = np.column_stack([np.interp(sample_arc, arc, column) for column in points.T])
    smoothed = ndimage.gaussian_filter1d(resampled, 2, axis=0, mode="nearest")
    smoothed[[0, -1]] = points[[0, -1]]
    reduced = _simplify(smoothed, lumen, spacing)
    return reduced if reduced is not None else _simplify(points, lumen, spacing)


def _path_to_root(tip, root, predecessors):
    path = [int(tip)]
    while path[-1] != root:
        path.append(int(predecessors[path[-1]]))
    return np.array(path)


def _component_roots(name, exterior, leaves, components, radii, regions, requested):
    roots, tips = {}, {}
    for component in np.unique(components[leaves]):
        exterior_nodes = np.flatnonzero((components == component) & exterior)
        if len(exterior_nodes):
            roots[component] = exterior_nodes[np.argmax(radii[exterior_nodes])]
            tips[component] = leaves[components[leaves] == component]

    available = [
        {component for component, endpoints in tips.items() if np.any(regions[endpoints] == region)}
        for region in requested
    ]
    if not all(available):
        raise ValueError(f"{name}: no hilar skeleton reaches a selected tissue region")
    common = set.intersection(*available)
    if common:
        component = max(sorted(common), key=lambda c: (len(tips[c]), radii[roots[c]]))
        return {component: roots[component]}, {component: tips[component]}
    if name != "vein":
        raise ValueError(f"{name}: no single hilar skeleton serves all selected tissue regions")

    choices = {
        max(sorted(components_for_region), key=lambda c: (len(tips[c]), radii[roots[c]]))
        for components_for_region in available
    }
    return (
        {component: roots[component] for component in sorted(choices)},
        {component: tips[component] for component in sorted(choices)},
    )


def _supported_paths(graph, root, leaves, acceptable, regions):
    distances, predecessors = dijkstra(graph, indices=root, return_predecessors=True)
    source_paths = [_path_to_root(tip, root, predecessors) for tip in leaves]
    source_nodes = np.unique(np.concatenate(source_paths))
    source_children = np.bincount(predecessors[source_nodes[source_nodes != root]], minlength=len(distances))
    paths, trims = [], []
    for path in source_paths:
        splits = np.flatnonzero(source_children[path] > 1)
        branch = path[:splits[0]] if len(splits) else path[:-1]
        if not len(branch):
            continue
        branch_base = path[len(branch)]
        trim = distances[path[0]] - distances[branch]
        branch_length = distances[branch] - distances[branch_base]
        candidates = np.flatnonzero(
            acceptable[branch] & (regions[branch] == regions[path[0]])
            & (trim <= _MAX_TERMINAL_TRIM_MM) & (branch_length >= _MIN_BRANCH_MM)
        )
        if len(candidates):
            first = candidates[0]
            paths.append(path[first:])
            trims.append(float(trim[first]))
    return paths, trims


def _sections(root, paths):
    children = {}
    for path in paths:
        for child, parent in zip(path[:-1], path[1:]):
            children.setdefault(parent, set()).add(child)
    branches = [root]
    while branches:
        junction = branches.pop()
        for child in sorted(children.get(junction, ())):
            path = [junction, child]
            while len(children.get(path[-1], ())) == 1:
                path.append(next(iter(children[path[-1]])))
            branches.append(path[-1])
            yield path


def _network(name, lumen, outside, inside, regions, requested, origin, affine, spacing,
             terminal_inset_mm, terminal_membership):
    support = lumen & (outside <= _HILAR_SHELL_MM)
    voxels, graph = _skeleton_graph(support, spacing)
    index = tuple(voxels.T)
    clearance = ndimage.distance_transform_edt(lumen, sampling=spacing)
    radii = clearance[index]
    _, components = connected_components(graph)
    regions_at_nodes = regions[index]
    leaves = np.flatnonzero((np.diff(graph.indptr) == 1) & np.isin(regions_at_nodes, requested))
    roots, targets = _component_roots(
        name, outside[index] >= 3, leaves, components, radii, regions_at_nodes, requested,
    )
    acceptable = (inside[index] >= terminal_inset_mm) & np.isin(regions_at_nodes, requested)
    if terminal_membership is not None:
        points_mm = (voxels[acceptable] + origin) @ affine[:3, :3].T + affine[:3, 3]
        acceptable[acceptable] = terminal_membership(points_mm)

    positions = voxels * spacing
    point_indices, edges, segment_radii, local_roots, terminals, terminal_labels = {}, [], [], [], [], []
    all_trims = []
    for component, root in roots.items():
        paths, trims = _supported_paths(graph, root, targets[component], acceptable, regions_at_nodes)
        if not paths:
            raise ValueError(f"{name}: no segmented terminal has sufficient support in the tissue mesh")
        all_trims.extend(trims)
        for section in _sections(root, paths):
            centerline = _centerline(section, positions, support, spacing)
            if centerline is None:
                raise ValueError(f"{name}: native centerline has a chord outside the segmented lumen")
            indices = [point_indices.setdefault(tuple(point), len(point_indices)) for point in centerline]
            for start, end, start_point, end_point in zip(
                indices[:-1], indices[1:], centerline[:-1], centerline[1:],
            ):
                samples = _chord_samples(start_point, end_point, spacing)
                radius = np.median(ndimage.map_coordinates(clearance, (samples / spacing).T, order=1))
                edges.append([start, end])
                segment_radii.append(float(radius))
        local_roots.append(point_indices[tuple(positions[root])])
        terminals.extend(point_indices[tuple(positions[path[0]])] for path in paths)
        terminal_labels.extend(int(regions_at_nodes[path[0]]) for path in paths)

    if set(terminal_labels) != set(requested):
        raise ValueError(f"{name}: no supported terminal remains in one selected tissue region")
    coordinates = (np.asarray(list(point_indices)) / spacing + origin) @ affine[:3, :3].T + affine[:3, 3]
    return {
        "points_mm": coordinates.tolist(),
        "edges": edges,
        "radii_mm": segment_radii,
        "root": local_roots[0],
        "roots": local_roots,
        "terminals": terminals,
        "terminal_regions": terminal_labels,
        "source_endpoints": len(leaves),
        "terminal_trim_mm": all_trims,
    }


def extract_trees(lobe, affine_mm, masks, *, terminal_regions=None, terminal_inset_mm=2,
                  terminal_membership=None):
    """Extract rooted anatomical branches from the native lumen voxel skeletons.

    Retain lobe endpoints on hilar components, then prune short terminal spurs
    and trim exposed ends along the same skeleton. If provided, the vectorized
    `terminal_membership` predicate receives candidate endpoints in physical RAS
    millimetres and returns a Boolean mask for containment in the tissue mesh.
    """
    if lobe.ndim != 3 or lobe.dtype != bool or not lobe.any():
        raise ValueError("Expected a nonempty three-dimensional Boolean tissue mask")
    affine = np.asarray(affine_mm, dtype=float)
    if affine.shape != (4, 4) or not np.isfinite(affine).all():
        raise ValueError("Expected a finite four-by-four physical NIfTI affine")
    linear = affine[:3, :3]
    spacing = np.linalg.norm(linear, axis=0)
    if np.any(spacing <= 0) or not np.allclose(linear.T @ linear, np.diag(spacing**2)):
        raise ValueError("Centerline extraction requires orthogonal NIfTI voxel axes")
    if not np.isfinite(terminal_inset_mm) or terminal_inset_mm <= 0:
        raise ValueError("The terminal inset must be finite and positive")
    names = ("airway", "artery", "vein")
    if set(masks) != set(names) or any(mask.shape != lobe.shape for mask in masks.values()):
        raise ValueError("Expected three registered airway, artery and vein masks")

    if terminal_regions is not None:
        if terminal_regions.shape != lobe.shape:
            raise ValueError("Terminal-region labels must match the tissue mask")
        requested = np.unique(terminal_regions[lobe]).tolist()
        if min(requested) <= 0:
            raise ValueError("Expected positive terminal-region labels within the selected tissue")
    else:
        requested = [1]
    bounds = ndimage.find_objects(lobe, max_label=1)[0]
    margin = np.ceil((_HILAR_SHELL_MM + 6) / spacing).astype(int)
    roi = tuple(slice(max(0, axis.start - extra), min(length, axis.stop + extra))
                for axis, extra, length in zip(bounds, margin, lobe.shape))
    origin = np.array([axis.start for axis in roi])
    tissue = lobe[roi]
    regions = np.where(tissue, terminal_regions[roi], 0) if terminal_regions is not None else tissue
    outside = ndimage.distance_transform_edt(~tissue, sampling=spacing)
    inside = ndimage.distance_transform_edt(tissue, sampling=spacing)
    return {
        name: _network(
            name, np.asarray(masks[name][roi], dtype=bool), outside, inside, regions,
            requested, origin, affine, spacing, terminal_inset_mm, terminal_membership,
        )
        for name in names
    }
