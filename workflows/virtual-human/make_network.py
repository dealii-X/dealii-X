#!/usr/bin/env python3
"""Emit the canonical Platform #277 graph and its Compose execution profile."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote

from alveolar_replay import DEFAULT_LOBE, LOBES

ROOT = "/app/shared-data"
TYPE = "orchestrator::"
PYTHON = "RunPythonScript"
FILE = TYPE + "file"
ENV = dict(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1",
           OMPI_MCA_rmaps_base_oversubscribe="1", OMP_NUM_THREADS="1",
           OPENBLAS_NUM_THREADS="1", DEAL_II_NUM_THREADS="1")
CHOICES = ["baseline", "hypertension"]
PULMONARY_RUNS = ["pilot", "full run"]
CORAL = "/opt/dealiix/coral/Release/bin/Release/coral"
INPUT_REFERENCE = re.compile(r"\{(?:input|input_dir):([^{}]+)\}")
ORGANS = (
    ("circulation", "Systemic circulation · ADAN56", 1, 0),
    ("fourc", "4C · Lungs", 0, 5),
)
PHASES = (
    ("data", "Data acquisition and staging"),
    ("inputs", "Input preparation"),
    ("simulation", "Simulation"),
    ("results", "Post-processing"),
)
PULMONARY_PHASES = (
    ("data", "Data acquisition and staging"),
    ("inputs", "Mesh and mask checks"),
    ("preparation", "Input preparation"),
    ("pilot", "Pilot checks"),
    ("simulation", "Simulation"),
    ("results", "Post-processing"),
)
ALVEOLAR_PHASES = (
    ("alveolar-inputs", "Alveolar input preparation"),
    ("alveolar-simulation", "Alveolar simulation"),
)


def common_scope(first, second):
    depth = 0
    for left, right in zip(first, second):
        if left != right:
            break
        depth += 1
    return first[:depth]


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
    [("Input files", FILE, {"max_connections": None})],
    [("Output files", FILE, {})],
)
PROGRAM["dynamic_ports"] = {
    "inputs": {"type": FILE, "label": "Input file", "binding": "path", "replace": ["Input files"]},
    "outputs": {"type": FILE, "label": "Output file", "binding": "path", "replace": ["Output files"]},
}
REMOTE = signature([("Produced by", FILE, {})], [("Read by", FILE, {})])
TRANSFER = signature([("Source file", FILE, {})], [("Destination file", FILE, {"max_connections": 1})])


def input_file(path):
    return f"{{input:{path}}}"


class Network:
    def __init__(self):
        self.nodes = {}
        self.edges = {}
        self.locations = {}
        self.targets = {}
        self.registry = {
            TYPE + "RemoteFile": REMOTE,
            TYPE + "Transfer": TRANSFER,
            TYPE + PYTHON: PROGRAM,
        }
        self.targets[PYTHON] = dict(
            binary="/usr/bin/python3", target="compute", node_id=PYTHON,
            display_name="Python script", script_directory="/opt/virtual-human",
            environment=ENV, dependency_ports="false",
        )

    def node(self, kind, name, x, y, organ, *, phase=None, **configuration):
        key = str(len(self.nodes))
        self.nodes[key] = dict(kind="registered", type=TYPE + kind, name=name,
                               position={"x": 350 * x, "y": 120 * y},
                               configuration=configuration)
        self.locations[key] = (organ, phase) if phase else (organ,) if organ else ()
        return key

    def edge(self, source, out_port, target, in_port):
        self.edges[str(len(self.edges))] = dict(
            source={"node": source, "port": out_port}, target={"node": target, "port": in_port}
        )

    def selection(self, name, x, y, organ, phase, choices, default):
        key = self.node("Selection", name, x, y, organ, phase=phase)
        del self.nodes[key]["configuration"]
        self.nodes[key].update(choices=list(choices), value=default)
        self.registry.setdefault(TYPE + "Selection", signature(
            [], [("Selected value", "selection", {"choices": [*CHOICES, *LOBES, *PULMONARY_RUNS]})],
        ))
        return key

    def bind_selection(self, key, target, field):
        selection = self.nodes[key]
        node = self.nodes[target]
        node["configuration"].setdefault("parameters", {})[field] = selection["value"]
        path = ["parameters", field]
        node.setdefault("configuration_exposures", {"exposures": []})["exposures"].append({
            "path": path, "type": "selection", "choices": selection["choices"],
            "input": True, "output": False,
        })
        handle = quote(json.dumps(path, separators=(",", ":")), safe="")
        self.edge(key, "Selected value", target, f"parameter-input-{handle}")

    def stage(self, key, label, x, y, binary, args, *, organ, host="compute", ranks=1,
              display_name=None, section=None, phase="simulation"):
        target = dict(binary=binary, target=host, node_id=key, display_name=display_name or label,
                      environment=ENV, argv=dict(enumerate(args)), dependency_ports="false")
        if self.targets.setdefault(section or key, target) != target:
            raise ValueError(f"Conflicting executable settings for {section or key}")
        self.registry[TYPE + key] = PROGRAM
        return self.node(key, label, x, y, organ, phase=phase, mpi_enabled=ranks > 1, mpi_processes=ranks,
                         run_policy="if_missing")

    def python(self, label, x, y, action, *args, organ, host="compute",
               phase="inputs"):
        return self.node(
            PYTHON, label, x, y, organ, phase=phase if organ else None, host=host, script="stages.py",
            arguments=json.dumps([action, "{rundir}", *args]),
            run_policy="if_missing",
        )

    def file(self, path, source, consumers, x, y, *, transferred=False, target="auto",
             shared_label=None):
        scope = self.locations[source] if shared_label is None else ()
        organ = scope[0] if scope else None
        for consumer in consumers:
            scope = common_scope(scope, self.locations[consumer])
        producer = self.nodes[source]
        if producer["type"] == TYPE + PYTHON:
            collection = json.loads(producer["configuration"]["arguments"])[0]
        elif producer["type"] == TYPE + "Transfer":
            collection = "transfer-" + Path(path).name
        else:
            collection = producer["type"].removeprefix(TYPE).lower()
        artifact = self.node("RemoteFile", shared_label or path, x, y, organ, path=path,
                             input_file=bool(consumers), output_file=True, target=target,
                             location="workdir", workdir_collection="virtual-human-cache/" + collection)
        if scope:
            self.locations[artifact] = scope
        self.edge(source, "Destination file" if transferred else "Output files",
                  artifact, "Produced by")
        for consumer in consumers:
            is_transfer = self.nodes[consumer]["type"] == TYPE + "Transfer"
            self.edge(artifact, "Read by", consumer, "Source file" if is_transfer else "Input files")
        return artifact

    def ship(self, path, source, destination, x, y, consumer):
        scope = self.locations[source]
        transfer = self.node("Transfer", f"Transfer {path}", x, y, scope[0], run_policy="if_missing")
        self.locations[transfer] = scope
        self.file(path, source, [transfer], x - 0.4, y)
        self.file(path, transfer, [consumer], x + 0.4, y, transferred=True, target=destination)
        return transfer

    def grouped_workflow(self, coral_examples):
        root = {"nodes": {}, "edges": {}}
        scopes = {(): root}
        groups = {}
        locations = self.locations
        self.assign_file_ports()

        def add_group(path, label, x, y):
            group = dict(kind="group", id="-".join(path), name=label, position={"x": x, "y": y},
                         workflow={"nodes": {}, "edges": {}}, inputs={}, outputs={})
            scopes[path[:-1]]["nodes"][str(len(self.nodes) + len(groups))] = group
            groups[path] = group
            scopes[path] = group["workflow"]

        for organ, label, x, y in ORGANS:
            add_group((organ,), label, 350 * x, 120 * y)

        def add_phases(parent, phases):
            present = set(locations.values())
            active = [(phase, title) for phase, title in phases if parent + (phase,) in present]
            for index, (phase, title) in enumerate(active):
                add_group(parent + (phase,), title, 360 * index, 0)

        for organ, *_ in ORGANS:
            if organ != "fourc":
                add_phases((organ,), PHASES)
        add_group(("exadg",), "ExaDG · Alveolar", 1050, 600)
        add_phases(("fourc",), PULMONARY_PHASES)
        add_phases(("exadg",), ALVEOLAR_PHASES)

        artifacts = {}
        for key, node in self.nodes.items():
            path = locations[key]
            if len(path) == 1:
                index = artifacts.get(path, 0)
                node = {**node, "position": {"x": 360 * (index % 4), "y": 520 + 145 * (index // 4)}}
                artifacts[path] = index + 1
            scopes[path]["nodes"][key] = node

        for key, edge in self.edges.items():
            source, target = (locations[edge[side]["node"]] for side in ("source", "target"))
            shared_scope = common_scope(source, target)
            boundary_edge = {}
            for side, path, direction in (("source", source, "outputs"), ("target", target, "inputs")):
                endpoint = edge[side]
                for depth in range(len(path), len(shared_scope), -1):
                    group = groups[path[:depth]]
                    port = f'{endpoint["node"]}:{endpoint["port"]}'
                    group[direction][port] = endpoint
                    endpoint = {"node": group["id"], "port": port}
                boundary_edge[side] = endpoint
            scopes[shared_scope]["edges"][key] = boundary_edge

        first_example = len(self.nodes) + len(groups)
        for index, node in enumerate(coral_examples["nodes"].values(), start=first_example):
            root["nodes"][str(index)] = node
        for index, edge in enumerate(coral_examples["edges"].values(), start=len(self.edges)):
            root["edges"][str(index)] = edge

        layout = json.loads(Path(__file__).with_name("elastic-layout.json").read_text())
        for scope in scopes.values():
            for key, node in scope["nodes"].items():
                saved = layout.get(key)
                if saved and saved["name"] == node["name"]:
                    node["position"] = saved["position"]
        return root

    def assign_file_ports(self):
        file_inputs = {}
        for edge in self.edges.values():
            if edge["target"]["port"] == "Input files":
                file_inputs.setdefault(edge["target"]["node"], []).append(edge["source"]["node"])
        executable_arguments = {
            TYPE + target["node_id"]: target.get("argv", {}).values()
            for target in self.targets.values()
        }
        for key, sources in file_inputs.items():
            node = self.nodes[key]
            args = node["configuration"].get("arguments")
            args = json.loads(args) if args else executable_arguments[node["type"]]
            paths = [self.nodes[source]["configuration"]["path"] for source in sources]
            # Keep argument order, followed by files read through a solver deck.
            order = dict.fromkeys(path for arg in args for path in INPUT_REFERENCE.findall(arg))
            order.update(dict.fromkeys(paths))
            node["file_inputs"] = [{"port_id": f"input-file-{i}", "path": path}
                                   for i, path in enumerate(order, 1)]
        for edge in self.edges.values():
            if edge["target"]["port"] == "Input files":
                path = self.nodes[edge["source"]["node"]]["configuration"]["path"]
                ordered = self.nodes[edge["target"]["node"]]["file_inputs"]
                edge["target"]["port"] = next(port["port_id"] for port in ordered if port["path"] == path)


def host(address, directory):
    settings = dict(address=address, display_name="", ssh={"user": "root", "identity_file": "/run/tutorial-ssh/id_ed25519",
                    "known_hosts_file": f"{ROOT}/virtual-human/known-hosts/{address}"},
                    workdir=f"{ROOT}/virtual-human/{directory}", rundir=f"{ROOT}/virtual-human/stages",
                    visualizer_root=ROOT, mpi={"launcher": "/usr/bin/mpirun"})
    if address == "coral-ssh-slurm":
        settings["scheduler"] = "slurm"
    return settings


def execution_profile(network, destination, defaults):
    profile = {"backend": {"id": "orchestrator"}, "configuration": record(defaults)}
    if not destination.is_file():
        return profile

    previous = json.loads(destination.read_text())
    configuration = previous.get("configuration", {})
    if previous.get("backend", {}).get("id") != "orchestrator":
        return profile
    executables = {
        target["node_id"]["value"]: target for target in configuration.get("Executables", {}).values()
        if "node_id" in target
    }
    worker_types = {"compute": "ADAN56", "pulmonary": "FourC", "alveolar": "ExaDG"}
    if not set(worker_types.values()) <= executables.keys():
        return profile
    hosts = {name: executables[node_type]["target"]["value"] for name, node_type in worker_types.items()}
    files = {
        name: executables[node_type].get("file_target_id", executables[node_type]["node_id"])["value"]
        for name, node_type in worker_types.items() if name != "compute"
    }
    for node in network.nodes.values():
        settings = node.get("configuration", {})
        if node["type"] == TYPE + PYTHON:
            settings["host"] = hosts[settings["host"]]
        elif node["type"] == TYPE + "RemoteFile" and settings["target"] in files:
            settings["target"] = files[settings["target"]]
    for name, target in network.targets.items():
        node_id = target["node_id"]
        if node_id not in executables:
            section = record({**target, "target": hosts[target["target"]]})
            configuration["Executables"][name] = section
            executables[node_id] = section
        executables[node_id]["dependency_ports"] = record({"dependency_ports": "false"})["dependency_ports"]
        if "legacy_file_ports" in target:
            executables[node_id]["legacy_file_ports"] = record(target)["legacy_file_ports"]
        else:
            executables[node_id].pop("legacy_file_ports", None)
    for settings in configuration.get("Hosts", {}).values():
        settings.setdefault("display_name", record({"display_name": ""})["display_name"])
        if settings.get("address", {}).get("value") == "coral-ssh-slurm":
            settings.setdefault("scheduler", record({"scheduler": "slurm"})["scheduler"])
    parameters = configuration.setdefault("Parameters", record({"Parameters": {"target": hosts["compute"]}}))
    if "Parameters" in parameters:
        parameters["Parameters"]["dependency_ports"] = record({"dependency_ports": "false"})["dependency_ports"]
    return previous


def write_generated_workflow(output, graph):
    destination = output / "virtual-human.network.json"
    stamp = output / ".generated-network-sha256"
    generated = (json.dumps(graph, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if destination.exists():
        existing = destination.read_bytes()
        if existing != generated and (
            not stamp.exists() or stamp.read_text().strip() != hashlib.sha256(existing).hexdigest()
        ):
            print(f"Keeping saved workflow: {destination}")
            return
    destination.write_bytes(generated)
    stamp.write_text(hashlib.sha256(generated).hexdigest() + "\n")


def main(output):
    network = Network()
    py, solver, file = network.python, network.stage, network.file
    selection = network.selection("Pressure profile", -4, 0, None, None, CHOICES, CHOICES[0])
    mox = py("MOX heart mock", -3, 0, "mox", "{parameters_file}", organ=None)
    network.bind_selection(selection, mox, "condition")

    systemic_inputs = py("Prepare ADAN56 inputs", 0, 0, "systemic-inputs",
                        input_file("mox.json"), organ="circulation")
    mox_history = file("mox.json", mox, [systemic_inputs], -2, 0, shared_label="Selected MOX history")
    systemic = solver("ADAN56", "MetricFlowX · ADAN56 circulation", 2, 0,
                      "/opt/metricflowx-v3/bin/blood_flow", [input_file("adan56.prm")],
                      organ="circulation", ranks=8, display_name="MetricFlowX", section="MetricFlowX")
    file("adan56.prm", systemic_inputs, [systemic], 1, 0)
    file("output/terminals.csv", systemic, [], 3, 0)
    file("output/adan56.pvd", systemic, [], 3, 1)

    lung_transfer = network.node("Transfer", "Transfer MOX history to the lung worker", -1, 0, "fourc",
                                 phase="data", run_policy="if_missing")
    network.edge(mox_history, "Read by", lung_transfer, "Source file")
    lung_data = py("Download and verify the four Lung3D NIfTI masks", -2, 7,
                   "lung3d", organ="fourc", host="pulmonary", phase="data")
    lung_grid = py("Verify the Lung3D mesh and lobe mask", -1, 7, "lung-grid",
                   input_file("lobe.nii.gz"), organ="fourc", host="pulmonary")
    for row, mask in enumerate(("lobe", "airway", "artery", "vein"), 7):
        file(f"{mask}.nii.gz", lung_data, [lung_grid] if row == 7 else [], -1.5, row)

    run_selection = network.selection("4C run selection", -3, 5, None, None, PULMONARY_RUNS, "full run")
    lung_pre = py("Prepare the selected 4C run", 1, 0, "pulmonary-mox", input_file("mox.json"),
                  input_file("large.json"), "{parameters_file}", organ="fourc", host="pulmonary",
                  phase="preparation")
    network.bind_selection(run_selection, lung_pre, "runselection")
    lung = solver("FourC", "4C · deformable lung", 3, 0, "/opt/virtual-human/solve-fourc.sh",
                  [input_file("lung.4C.yaml")], organ="fourc", host="pulmonary", ranks=8, display_name="4C")
    file("lung.4C.yaml", lung_pre, [lung], 2, 0)
    file("boundary_pressures.csv", lung_pre, [], 2, 1)

    pilot = py("Validate the 0.20 s pilot run", 5, 0, "pilot", input_file("lung-structure.pvd"),
               input_file("large.json"), input_file("lobe.nii.gz"), organ="fourc",
               host="pulmonary", phase="pilot")
    history = py("Recover deformation gradients and gas balances", 5, 4, "lung-history",
                 input_file("mox.json"), input_file("lung-structure.pvd"),
                 input_file("large.json"), input_file("lobe.nii.gz"), organ="fourc",
                 host="pulmonary", phase="results")
    for stage, mode in ((pilot, "pilot"), (history, "full run")):
        network.bind_selection(run_selection, stage, "runselection")
        network.nodes[stage]["run_when"] = {"path": ["parameters", "runselection"], "equals": mode}
    file("lung-structure.pvd", lung, [pilot, history], 4, 0)
    file("lung-scatra.pvd", lung, [], 4, 1)
    file("lung-porofluid.pvd", lung, [], 4, 2)
    file("gas_balance.csv", history, [], 6, 4)

    extract = py("Prepare the selected alveolar replay", 7, 4, "alveolar-transfer",
                 input_file("alveolar-replay.zip"), "{parameters_file}",
                 organ="exadg", host="pulmonary", phase="alveolar-inputs")
    lobe = network.selection("Alveolar lobe", 6, 4, "exadg", "alveolar-inputs", LOBES, DEFAULT_LOBE)
    network.bind_selection(lobe, extract, "lobe")
    network.nodes[extract]["configuration"]["parameters"]["element_id_4C"] = 0
    replay = solver("ExaDG", "ExaDG · selected alveolus", 10, 4,
                    "/opt/virtual-human/solve-alveolar.sh",
                    [input_file("input.json"), input_file("cell.msh")],
                    organ="exadg", host="alveolar", ranks=2, display_name="ExaDG",
                    phase="alveolar-simulation")
    network.ship("input.json", extract, "alveolar", 9, 4, replay)
    network.ship("cell.msh", extract, "alveolar", 9, 5, replay)
    file("transfer.json", extract, [], 8, 5)
    file("selection.json", extract, [], 8, 6)
    file("local_F_all_times.csv", extract, [], 8, 7)
    file("output/cell_macroscopic_quantities.txt", replay, [], 11, 4)
    file("alveolar-replay.zip", history, [extract], 6, 5)
    file("mox.json", lung_transfer, [lung_pre, history], 0, 0, transferred=True, target="pulmonary")
    file("large.json", lung_grid, [lung_pre, pilot, history], 0, 7)
    file("lobe.nii.gz", lung_grid, [pilot, history], 0, 8)

    hosts = {"compute": host("coral-ssh-slurm", "compute"),
             "pulmonary": host("pulmonary-worker", "pulmonary"),
             "alveolar": host("alveolar-worker", "alveolar")}
    network.targets["FourC"]["file_target_id"] = "pulmonary"
    network.targets["ExaDG"]["file_target_id"] = "alveolar"
    for target in network.targets.values():
        target["legacy_file_ports"] = "true"
    for key, label, plugin_id, plugin in (
        ("CoralImmersX", "ImmersX CORAL", "immersx",
         "/opt/immersx/lib/immersx/coral/libcoral_backend_immersx_2.so"),
        ("CoralDealII", "deal.II CORAL", "dealii",
         "/opt/dealiix/coral/Release/lib/Release/libcoral_backend_dealii.so"),
    ):
        network.targets[key] = dict(
            binary=CORAL, target="compute", node_id=key, display_name=label,
            plugin=plugin, plugin_id=plugin_id, dependency_ports="false", environment=ENV,
        )
    configuration = {"runs_directory": f"{ROOT}/virtual-human/records",
                     "Hosts": hosts, "Executables": network.targets,
                     "Parameters": {"Parameters": {"target": "compute", "dependency_ports": "false"}}}
    profile = execution_profile(network, output / "backend.config.json", configuration)
    examples = json.loads(Path(__file__).with_name("coral-examples.json").read_text())
    # Keep the two plugin registries scoped to their delegated child graphs.
    registries = examples["registries"]
    registries["orchestrator"].update(network.registry)
    graph = {"version": 1, "registry": "orchestrator", "registries": registries,
             "workflow": network.grouped_workflow(examples["workflow"])}
    write_generated_workflow(output, graph)
    (output / "backend.config.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    destination = args.destination
    destination.mkdir(parents=True, exist_ok=True)
    main(destination)
