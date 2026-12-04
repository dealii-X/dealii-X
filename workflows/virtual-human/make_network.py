#!/usr/bin/env python3
"""Emit the canonical Platform #277 graph and its Compose execution profile."""

import json
from pathlib import Path
import sys

ROOT = "/app/shared-data"
TYPE = "orchestrator::"
FILE, DEP = TYPE + "file", TYPE + "dependency"
ENV = dict(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1",
           OMPI_MCA_rmaps_base_oversubscribe="1", OMP_NUM_THREADS="1",
           OPENBLAS_NUM_THREADS="1", DEAL_II_NUM_THREADS="1")
CASES = (
    ("normal_pressure", "electromechanics.csv", "Normal pressure"),
    ("severe_hypertension", "electromechanics_SH_severe.csv", "Severe hypertension"),
)
ORGANS = (
    ("heart", "Heart · MOX inputs", -3, 0),
    ("circulation", "Systemic circulation", 0, 0),
    ("liver", "Liver · IRCAD11", 6, 0),
    ("brain", "Brain · ExaBrain", 6, 16),
    ("lungs", "Lungs · 4C and ExaDG", -3, 5),
)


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
        self.targets = {}
        self.registry = {TYPE + "RemoteFile": REMOTE, TYPE + "Transfer": TRANSFER}

    def node(self, kind, name, x, y, organ, **configuration):
        key = str(len(self.nodes))
        self.nodes[key] = dict(kind="registered", type=TYPE + kind, name=name,
                               position={"x": 350 * x, "y": 120 * y},
                               configuration=configuration)
        self.organs[key] = organ
        return key

    def edge(self, source, out_port, target, in_port):
        self.edges[str(len(self.edges))] = dict(
            source={"node": source, "port": out_port}, target={"node": target, "port": in_port}
        )

    def stage(self, key, label, x, y, binary, args, *, organ, host="compute", ranks=1, cached=False):
        self.targets[key] = dict(binary=binary, target=host, node_id=key, display_name=label,
                                 environment=ENV, argv=dict(enumerate(args)))
        self.registry[TYPE + key] = PROGRAM
        return self.node(key, label, x, y, organ, mpi_enabled=ranks > 1, mpi_processes=ranks,
                         run_policy="if_missing" if cached else "always")

    def python(self, key, label, x, y, action, case, *args, organ, host="compute", cached=False):
        return self.stage(key, label, x, y, "/usr/bin/python3",
                          ["/opt/virtual-human/stages.py", action, case, "{rundir}", *args],
                          organ=organ, host=host, cached=cached)

    def file(self, path, source, consumers, x, y, *, cached=False, transferred=False, target="auto",
             shared_label=None):
        organ = self.organs[source] if shared_label is None else None
        artifact = self.node("RemoteFile", shared_label or path, x, y, organ, path=path,
                             input_file=bool(consumers), output_file=True, target=target,
                             location="workdir" if cached else "rundir")
        self.edge(source, "Destination file" if transferred else "Output files",
                  artifact, "Produced by")
        for consumer in consumers:
            is_transfer = self.nodes[consumer]["type"] == TYPE + "Transfer"
            self.edge(artifact, "Read by", consumer, "Source file" if is_transfer else "Input files")
        return artifact

    def ship(self, path, source, destination, x, y, consumer):
        transfer = self.node("Transfer", f"Transfer {path}", x, y, self.organs[source])
        self.file(path, source, [transfer], x - 0.4, y)
        self.file(path, transfer, [consumer], x + 0.4, y, transferred=True, target=destination)
        return transfer

    def grouped_workflow(self):
        root = {"nodes": {}, "edges": {}}
        groups = {}
        for offset, (organ, label, x, y) in enumerate(ORGANS, len(self.nodes)):
            group = dict(kind="group", id=organ, name=label,
                         position={"x": 350 * x, "y": 120 * y},
                         workflow={"nodes": {}, "edges": {}}, inputs={}, outputs={})
            root["nodes"][str(offset)] = groups[organ] = group
        for key, node in self.nodes.items():
            organ = self.organs[key]
            scope = root if organ is None else groups[organ]["workflow"]
            scope["nodes"][key] = node

        for key, edge in self.edges.items():
            source_organ, target_organ = (self.organs[edge[side]["node"]] for side in ("source", "target"))
            if source_organ == target_organ:
                scope = root if source_organ is None else groups[source_organ]["workflow"]
                scope["edges"][key] = edge
                continue
            boundary_edge = {}
            for side, organ, direction in (("source", source_organ, "outputs"),
                                            ("target", target_organ, "inputs")):
                endpoint = edge[side]
                if organ is not None:
                    port = f'{endpoint["node"]}:{endpoint["port"]}'
                    groups[organ][direction][port] = endpoint
                    endpoint = {"node": organ, "port": port}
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
    mox = py("MOX", "Download and verify MOX time series", -1, 0, "mox", "both",
             organ="heart", cached=True)
    lung_data = py("Lung3DData", "Download and verify the four Lung3D NIfTI masks", -2, 9,
                   "lung3d", "both", organ="lungs", host="pulmonary", cached=True)
    lung_grid = py("LungGrid", "Verify the Lung3D mesh and lobe mask", -1, 9, "lung-grid", "both",
                   input_file("lobe.nii.gz"), organ="lungs", host="pulmonary")
    for i, mask in enumerate(("lobe", "airway", "artery", "vein")):
        file(f"{mask}.nii.gz", lung_data, [lung_grid] if i == 0 else [], -1.5, 9 + i, cached=True)
    legend_shipments, grid_consumers = [], []
    for index, (case, history, label) in enumerate(CASES):
        suffix = ("Normal", "Severe")[index]
        y = 18 * index
        tag = f" · {label}"
        pulmonary = []
        for mode, row in (("pilot", y + 9), ("full", y + 12)):
            lung_pre = py("Pulmonary" + suffix + mode, f"Prepare cardiopulmonary forcing and {mode} input" + tag,
                          4, row, "pulmonary", case, input_file(history),
                          input_file("4_chambers_electromechanics_legend.md"),
                          input_file("large.json"), mode, organ="lungs", host="pulmonary")
            pulmonary.append(lung_pre)
            grid_consumers.append(lung_pre)
            lung = solver("FourC" + suffix + mode, f"Run the 4C deformable lung model ({mode})" + tag, 6, row,
                          "/opt/virtual-human/solve-fourc.sh", [input_file("lung.4C.yaml")],
                          organ="lungs", host="pulmonary", ranks=8)
            file("lung.4C.yaml", lung_pre, [lung], 5, row)
            file("boundary_pressures.csv", lung_pre, [], 5, row + 1)
            if mode == "pilot":
                check = py("PilotCheck" + suffix, "Validate the 0.20 s pilot run" + tag, 8, row,
                           "pilot", case, input_file("lung-structure.pvd"),
                           input_file("large.json"), input_file("lobe.nii.gz"),
                           organ="lungs", host="pulmonary")
                grid_consumers.append(check)
                file("lung-structure.pvd", lung, [check], 7, row)
                file("pilot-accepted.json", check, [], 9, row)
                pilot = check
            else:
                network.edge(pilot, "Completed", lung, "After")
                extract_history = py("LungHistory" + suffix, "Recover deformation gradients and gas balances" + tag,
                                     8, row, "lung-history", case, input_file("lung-structure.pvd"),
                                     input_file("large.json"), input_file("lobe.nii.gz"),
                                     organ="lungs", host="pulmonary")
                grid_consumers.append(extract_history)
                file("lung-structure.pvd", lung, [extract_history], 7, row)
                file("gas_balance.csv", extract_history, [], 9, row)
                alveoli = []
                for i, lobe in enumerate(("4", "5")):
                    ar = row + 2 * i
                    extract = py("AlveolarInputs" + suffix + lobe,
                                 f"Transfer F(t) and generate an alveolar cell for lobe {lobe}" + tag, 10, ar,
                                 "alveolar-transfer", case, input_file("local_F_all_times.csv"),
                                 input_file("selection.json"), lobe, organ="lungs", host="pulmonary")
                    alveoli.append(extract)
                    replay = solver("ExaDG" + suffix + lobe, f"Run ExaDG for an alveolus in lobe {lobe}" + tag,
                                    13, ar, "/opt/virtual-human/solve-alveolar.sh",
                                    [input_file("input.json"), input_file("cell.msh")],
                                    organ="lungs", host="alveolar", ranks=2)
                    network.ship("input.json", extract, "alveolar", 12, ar, replay)
                    network.ship("cell.msh", extract, "alveolar", 12, ar + 1, replay)
                    file("transfer.json", extract, [], 9, ar + 1)
                    file("output/cell_macroscopic_quantities.txt", replay, [], 14, ar)
                file("local_F_all_times.csv", extract_history, alveoli, 9, row + 1)
                file("selection.json", extract_history, alveoli, 9, row + 2)
                file("lung-scatra.pvd", lung, [], 7, row + 1)
                file("lung-porofluid.pvd", lung, [], 7, row + 2)
        transfer = network.node("Transfer", "Transfer the MOX time series to the lung worker" + tag,
                                2, y + 8, "lungs")
        file(history, mox, [transfer], 0, y, cached=True)
        file(history, transfer, pulmonary, 3, y + 8, transferred=True, target="pulmonary")
        legend_shipments.extend(pulmonary)

    legend = "4_chambers_electromechanics_legend.md"
    transfer = network.node("Transfer", "Transfer MOX metadata", 0, 8, "lungs")
    file(legend, mox, [transfer], 0, 7, cached=True)
    file(legend, transfer, legend_shipments, 1, 8, transferred=True, target="pulmonary")
    for i, name in enumerate(("large.json", "lobe.nii.gz")):
        readers = [node for node in grid_consumers if i == 0 or
                   network.nodes[node]["type"].startswith((TYPE + "LungHistory", TYPE + "PilotCheck"))]
        file(name, lung_grid, readers, 0, 9 + i)

    hosts = {"compute": host("coral-ssh-slurm", "compute"),
             "pulmonary": host("pulmonary-worker", "pulmonary"),
             "alveolar": host("alveolar-worker", "alveolar")}
    network.targets["LungGrid"]["file_target_id"] = "pulmonary"
    network.targets["ExaDGNormal4"]["file_target_id"] = "alveolar"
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
