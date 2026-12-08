import importlib.util
import unittest


HAS_GEOMETRY_DEPS = all(
    importlib.util.find_spec(name) is not None for name in ("numpy", "scipy", "skimage")
)
if HAS_GEOMETRY_DEPS:
    import numpy as np

    from dealiix.lung3d_trees import extract_trees


@unittest.skipUnless(HAS_GEOMETRY_DEPS, "anatomical geometry dependencies are optional")
class Lung3dTrees(unittest.TestCase):
    def setUp(self):
        self.shape = (60, 46, 40)
        self.grid = np.moveaxis(np.indices(self.shape), 0, -1)
        self.tissue = np.zeros(self.shape, dtype=bool)
        self.tissue[12:58, 2:44, 2:38] = True
        self.airway = (
            self.tube((3, 22, 18), (21, 22, 18), 4)
            | self.tube((21, 22, 18), (50, 11, 18), 2)
            | self.tube((21, 22, 18), (50, 35, 18), 2)
        )
        self.affine = np.array([
            [0.0, -1.0, 0.0, 8.0],
            [1.0, 0.0, 0.0, -10.0],
            [0.0, 0.0, 1.0, 20.0],
            [0.0, 0.0, 0.0, 1.0],
        ])
        self.masks = {name: self.airway for name in ("airway", "artery", "vein")}

    def tube(self, start, end, radius):
        delta = np.subtract(end, start)
        local = self.grid - start
        fraction = np.clip(local @ delta / (delta @ delta), 0, 1)
        distance = np.linalg.norm(local - fraction[..., None] * delta, axis=-1)
        return distance <= radius

    def voxel_positions(self, tree, nodes):
        points = np.asarray(tree["points_mm"])[nodes]
        return np.rint((points - self.affine[:3, 3]) @ self.affine[:3, :3]).astype(int)

    def check_topology(self, tree, lumen, n_roots, n_terminals=2):
        points = np.asarray(tree["points_mm"])
        self.assertEqual(len(tree["roots"]), n_roots)
        self.assertEqual(len(tree["terminals"]), n_terminals)
        self.assertEqual(len(tree["edges"]), len(points) - n_roots)
        start, end = np.asarray(tree["edges"]).T
        self.assertGreater(np.asarray(tree["radii_mm"]).min(), 0)
        self.assertEqual(len(tree["radii_mm"]), len(start))
        self.assertEqual(set(tree["roots"]), set(range(len(points))) - set(end))
        self.assertEqual(set(tree["terminals"]), set(range(len(points))) - set(start))
        self.assertEqual(len(np.unique(end)), len(end))
        self.assertTrue(np.all(np.linalg.norm(points[start] - points[end], axis=1) <= 8))
        self.assertTrue(lumen[tuple(self.voxel_positions(tree, slice(None)).T)].all())
        fraction = np.linspace(0, 1, 13)[None, :, None]
        samples = points[start, None] + fraction * (points[end] - points[start])[:, None]
        voxels = (samples - self.affine[:3, 3]) @ self.affine[:3, :3]
        self.assertTrue(lumen[tuple(np.rint(voxels).astype(int).reshape(-1, 3).T)].all())
        self.assertFalse(self.tissue[tuple(self.voxel_positions(tree, tree["roots"]).T)].any())
        self.assertTrue(self.tissue[tuple(self.voxel_positions(tree, tree["terminals"]).T)].all())

    def test_registered_centerlines_and_roots(self):
        trees = extract_trees(self.tissue, self.affine, self.masks, terminal_inset_mm=5)
        for tree in trees.values():
            self.check_topology(tree, self.airway, n_roots=1)

    def test_preserves_separate_venous_roots_for_lobar_targets(self):
        region = np.where(self.tissue, np.where(self.grid[..., 1] < 23, 4, 5), 0)
        vein = self.tube((3, 11, 18), (50, 11, 18), 3) | self.tube((3, 35, 18), (50, 35, 18), 3)
        masks = {**self.masks, "vein": vein}
        trees = extract_trees(
            self.tissue, self.affine, masks, terminal_regions=region, terminal_inset_mm=5
        )
        for name, tree in trees.items():
            self.check_topology(tree, masks[name], n_roots=2 if name == "vein" else 1)
            voxel_indices = tuple(self.voxel_positions(tree, tree["terminals"]).T)
            self.assertEqual(sorted(region[voxel_indices]), [4, 5])

    def test_retains_bifurcations_and_trims_without_snapping(self):
        mask = (
            self.airway
            | self.tube((31, 18, 18), (43, 17, 29), 2)
            | self.tube((33, 27, 18), (45, 30, 8), 2)
        )

        def accept_terminal(points):
            # World Y is voxel X minus 10 mm under the registered affine.
            return points[:, 1] <= 38

        trees = extract_trees(
            self.tissue, self.affine, {name: mask for name in self.masks},
            terminal_membership=accept_terminal,
        )
        for tree in trees.values():
            self.check_topology(tree, mask, n_roots=1, n_terminals=4)
            children = np.bincount(np.asarray(tree["edges"])[:, 0])
            self.assertEqual(np.count_nonzero(children == 2), 3)
            self.assertTrue(accept_terminal(np.asarray(tree["points_mm"])[tree["terminals"]]).all())
            self.assertGreater(max(tree["terminal_trim_mm"]), 1)
