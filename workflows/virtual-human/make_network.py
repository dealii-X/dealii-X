#!/usr/bin/env python3
"""Emit the canonical Platform #277 graph and its Compose execution profile."""

import json
from pathlib import Path
import sys

ROOT = "/app/shared-data"
TYPE = "orchestrator::"
PYTHON = "RunPythonScript"
FILE, DEP = TYPE + "file", TYPE + "dependency"
ENV = dict(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1",
           OMPI_MCA_rmaps_base_oversubscribe="1", OMP_NUM_THREADS="1",
           OPENBLAS_NUM_THREADS="1", DEAL_II_NUM_THREADS="1")
CHOICES = ["baseline", "hypertension"]
GROUPS = (
    ("organs", "Organs", 2, 0),
    ("tissues", "Tissues", 2, 6),
    ("pre-processing", "Pre-processing", -2, 0),
    ("post-processing", "Post-processing", 6, 0),
)
POST_PROCESSING = {"pilot", "lung-history"}
ORGAN_ROWS = {None: -5, "circulation": 0, "liver": 6, "brain": 14, "lungs": 22}


def record(values):
    return {key: record(value) if isinstance(value, dict) else
            dict(value=str(value), default_value=str(value),
                 pattern="[Anything]", pattern_description="[Anything]", documentation="")
            for key, value in values.items()}


def signature(inputs, outputs):
    return {
        side: {name: {"name": name, "type": kind, **limit} for name, kind, limit in ports}
        for side, ports in (("inputs", inputs), ("outputs", outputs))
    }


PROGRAM = signature(
    [("After", DEP, {"max_connections": None}), ("Input files", FILE, {"max_connections": None})],
    [("Completed", DEP, {}), ("Output files", FILE, {})],
)
REMOTE = signature([("Produced by", FILE, {})], [("Read by", FILE, {})])
TRANSFER = signature([("Source file", FILE, {})], [("Destination file", FILE, {"max_connections": 1})])


def input_file(path):
    return f"{{input:{path}}}"


class Network:
    def __init__(self):
        self.nodes = {}
        self.edges = {}
        self.organs = {}
        self.groups = {}
        self.targets = {}
        self.registry = {
            TYPE + "RemoteFile": REMOTE,
            TYPE + "Transfer": TRANSFER,
            TYPE + PYTHON: PROGRAM,
        }
        self.targets[PYTHON] = dict(
            binary="/usr/bin/python3", target="compute", node_id=PYTHON,
            display_name="Python script", script_directory="/opt/virtual-human",
            environment=ENV,
        )

    def node(self, kind, name, x, y, organ, *, group=None, **configuration):
        key = str(len(self.nodes))
        self.nodes[key] = dict(kind="registered", type=TYPE + kind, name=name,
                               position={"x": 350 * x, "y": 120 * y},
                               configuration=configuration)
        self.organs[key] = organ
        self.groups[key] = group
        return key

    def edge(self, source, out_port, target, in_port):
        self.edges[str(len(self.edges))] = dict(
            source={"node": source, "port": out_port}, target={"node": target, "port": in_port}
        )

    def stage(self, key, label, x, y, binary, args, *, organ, host="compute", ranks=1,
              cached=False, display_name=None, section=None):
        target = dict(binary=binary, target=host, node_id=key, display_name=display_name or label,
                      environment=ENV, argv=dict(enumerate(args)))
        if self.targets.setdefault(section or key, target) != target:
            raise ValueError(f"Conflicting executable settings for {section or key}")
        self.registry[TYPE + key] = PROGRAM
        group = "tissues" if key == "ExaDG" else "organs"
        return self.node(key, label, x, y, organ, group=group, mpi_enabled=ranks > 1, mpi_processes=ranks,
                         run_policy="if_missing" if cached else "always")

    def python(self, label, x, y, action, *args, organ, host="compute", cached=False):
        return self.node(
            PYTHON, label, x, y, organ, host=host, script="stages.py",
            group="post-processing" if action in POST_PROCESSING else "pre-processing",
            arguments=json.dumps([action, "{rundir}", *args]),
            run_policy="if_missing" if cached else "always",
        )

    def file(self, path, source, consumers, x, y, *, cached=False, transferred=False, target="auto",
             shared_label=None):
        organ = self.organs[source] if shared_label is None else None
        artifact = self.node("RemoteFile", shared_label or path, x, y, organ, path=path,
                             group=self.groups[source] if shared_label is None else None,
                             input_file=bool(consumers), output_file=True, target=target,
                             location="workdir" if cached else "rundir")
        self.edge(source, "Destination file" if transferred else "Output files",
                  artifact, "Produced by")
        for consumer in consumers:
            is_transfer = self.nodes[consumer]["type"] == TYPE + "Transfer"
            self.edge(artifact, "Read by", consumer, "Source file" if is_transfer else "Input files")
        return artifact

    def ship(self, path, source, destination, x, y, consumer):
        transfer = self.node("Transfer", f"Transfer {path}", x, y, self.organs[source],
                             group=self.groups[source])
        self.file(path, source, [transfer], x - 0.4, y)
        self.file(path, transfer, [consumer], x + 0.4, y, transferred=True, target=destination)
        return transfer

    def grouped_workflow(self):
        root = {"nodes": {}, "edges": {}}
        groups = {}
        membership = self.groups.copy()
        input_files = {}
        for edge in self.edges.values():
            if edge["target"]["port"] == "Input files":
                input_files.setdefault(edge["target"]["node"], []).append(edge["source"]["node"])
        # A group cannot bind the same child input both internally and externally.
        # Place a mixed set of files on the parent canvas as a single input boundary.
        changed = True
        while changed:
            changed = False
            for consumer, files in input_files.items():
                group = membership[consumer]
                inside = [node for node in files if group is not None and membership[node] == group]
                if inside and len(inside) < len(files):
                    for node in inside:
                        membership[node] = None
                    changed = True

        for offset, (group_id, label, x, y) in enumerate(GROUPS, len(self.nodes)):
            group = dict(kind="group", id=group_id, name=label,
                         position={"x": 350 * x, "y": 120 * y},
                         workflow={"nodes": {}, "edges": {}}, inputs={}, outputs={})
            root["nodes"][str(offset)] = groups[group_id] = group
        root_files = 0
        for key, node in self.nodes.items():
            group = membership[key]
            scope = root if group is None else groups[group]["workflow"]
            position = node["position"].copy()
            if group is None:
                position = {"x": 350 * (root_files % 5 - 2), "y": 840 + 160 * (root_files // 5)}
                root_files += 1
            else:
                position["y"] += 120 * ORGAN_ROWS[self.organs[key]]
            scope["nodes"][key] = {**node, "position": position}

        for key, edge in self.edges.items():
            source_group, target_group = (membership[edge[side]["node"]] for side in ("source", "target"))
            if source_group == target_group:
                scope = root if source_group is None else groups[source_group]["workflow"]
                scope["edges"][key] = edge
                continue
            boundary_edge = {}
            for side, group, direction in (("source", source_group, "outputs"),
                                           ("target", target_group, "inputs")):
                endpoint = edge[side]
                if group is not None:
                    port = f'{endpoint["node"]}:{endpoint["port"]}'
                    groups[group][direction][port] = endpoint
                    endpoint = {"node": group, "port": port}
                boundary_edge[side] = endpoint
            root["edges"][key] = boundary_edge
        return root


def host(address, directory):
    return dict(address=address, ssh={"user": "root", "identity_file": "/run/tutorial-ssh/id_ed25519",
                                          "known_hosts_file": f"{ROOT}/virtual-human/known-hosts/{address}"},
                workdir=f"{ROOT}/virtual-human/{directory}", rundir=f"{ROOT}/virtual-human/stages",
                visualizer_root=ROOT, mpi={"launcher": "/usr/bin/mpirun"})


def main(output):
    network = Network()
    py, solver, file = network.python, network.stage, network.file
    selection = network.node("Selection", "Pressure profile", -4, 0, None, group="pre-processing")
    del network.nodes[selection]["configuration"]
    network.nodes[selection].update(choices=CHOICES, value=CHOICES[0])
    network.registry[TYPE + "Selection"] = signature([], [("Selected value", "selection", {"choices": CHOICES})])
    mox = py("MOX heart mock", -3, 0, "mox", "{parameters_file}", organ=None)
    network.nodes[mox]["configuration"]["parameters"] = {"condition": CHOICES[0]}
    network.nodes[mox]["configuration_exposures"] = {"exposures": [{
        "path": ["parameters", "condition"], "type": "selection", "choices": CHOICES,
        "input": True, "output": False,
    }]}
    network.edge(selection, "Selected value", mox,
                 "parameter-input-%5B%22parameters%22%2C%22condition%22%5D")

    lung_transfer = network.node("Transfer", "Transfer MOX history to the lung worker", -1, 0, "lungs",
                                 group="post-processing")
    file("mox.json", mox, [lung_transfer], -2, 0, shared_label="Selected MOX history")
    lung_data = py("Download and verify the four Lung3D NIfTI masks", -2, 7,
                   "lung3d", organ="lungs", host="pulmonary", cached=True)
    lung_grid = py("Verify the Lung3D mesh and lobe mask", -1, 7, "lung-grid",
                   input_file("lobe.nii.gz"), organ="lungs", host="pulmonary")
    for row, mask in enumerate(("lobe", "airway", "artery", "vein"), 7):
        file(f"{mask}.nii.gz", lung_data, [lung_grid] if row == 7 else [], -1.5, row, cached=True)

    lung_readers, grid_readers = [], []
    for mode, row in (("pilot", 0), ("full", 4)):
        lung_pre = py(f"Prepare cardiopulmonary forcing and {mode} input",
                      1, row, "pulmonary", input_file("mox.json"), input_file("large.json"),
                      mode, organ="lungs", host="pulmonary")
        lung_readers.append(lung_pre)
        grid_readers.append(lung_pre)
        lung = solver("FourC", f"4C · deformable lung ({mode})", 3, row,
                      "/opt/virtual-human/solve-fourc.sh", [input_file("lung.4C.yaml")],
                      organ="lungs", host="pulmonary", ranks=8, display_name="4C")
        file("lung.4C.yaml", lung_pre, [lung], 2, row)
        file("boundary_pressures.csv", lung_pre, [], 2, row + 1)
        if mode == "pilot":
            pilot = py("Validate the 0.20 s pilot run", 5, row, "pilot",
                       input_file("lung-structure.pvd"), input_file("large.json"),
                       input_file("lobe.nii.gz"), organ="lungs", host="pulmonary")
            grid_readers.append(pilot)
            file("lung-structure.pvd", lung, [pilot], 4, row)
            file("pilot-accepted.json", pilot, [], 6, row)
        else:
            network.edge(pilot, "Completed", lung, "After")
            history = py("Recover deformation gradients and gas balances", 5, row,
                         "lung-history", input_file("mox.json"),
                         input_file("lung-structure.pvd"), input_file("large.json"),
                         input_file("lobe.nii.gz"), organ="lungs", host="pulmonary")
            lung_readers.append(history)
            grid_readers.append(history)
            file("lung-structure.pvd", lung, [history], 4, row)
            file("gas_balance.csv", history, [], 6, row)
            alveoli = []
            for index, lobe in enumerate(("4", "5")):
                ar = row + 2 * index
                extract = py(f"Transfer F(t) and generate a cell for lobe {lobe}",
                             7, ar, "alveolar-transfer", input_file("mox.json"),
                             input_file("local_F_all_times.csv"), input_file("selection.json"),
                             lobe, organ="lungs", host="pulmonary")
                alveoli.append(extract)
                lung_readers.append(extract)
                replay = solver("ExaDG", f"ExaDG · alveolus (lobe {lobe})", 10, ar,
                                "/opt/virtual-human/solve-alveolar.sh",
                                [input_file("input.json"), input_file("cell.msh")],
                                organ="lungs", host="alveolar", ranks=2, display_name="ExaDG")
                network.ship("input.json", extract, "alveolar", 9, ar, replay)
                network.ship("cell.msh", extract, "alveolar", 9, ar + 1, replay)
                file("transfer.json", extract, [], 8, ar + 1)
                file("output/cell_macroscopic_quantities.txt", replay, [], 11, ar)
            file("local_F_all_times.csv", history, alveoli, 6, row + 1)
            file("selection.json", history, alveoli, 6, row + 2)
            file("lung-scatra.pvd", lung, [], 4, row + 1)
            file("lung-porofluid.pvd", lung, [], 4, row + 2)
    file("mox.json", lung_transfer, lung_readers, 0, 0, transferred=True, target="pulmonary")
    file("large.json", lung_grid, grid_readers, 0, 7)
    file("lobe.nii.gz", lung_grid, [pilot, history], 0, 8)

    hosts = {"compute": host("coral-ssh-slurm", "compute"),
             "pulmonary": host("pulmonary-worker", "pulmonary"),
             "alveolar": host("alveolar-worker", "alveolar")}
    network.targets["FourC"]["file_target_id"] = "pulmonary"
    network.targets["ExaDG"]["file_target_id"] = "alveolar"
    configuration = {"runs_directory": f"{ROOT}/virtual-human/records",
                     "Hosts": hosts, "Executables": network.targets}
    profile = {"backend": {"id": "orchestrator"}, "configuration": record(configuration)}
    graph = {"version": 1, "registry": "orchestrator", "registries": {"orchestrator": network.registry},
             "workflow": network.grouped_workflow()}
    for name, item in (("virtual-human.network.json", graph), ("backend.config.json", profile)):
        (output / name).write_text(json.dumps(item, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    destination = Path(sys.argv[1])
    destination.mkdir(parents=True, exist_ok=True)
    main(destination)
