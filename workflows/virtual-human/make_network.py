#!/usr/bin/env python3
"""Emit a Coral workflow and its Compose execution profile."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

from paper_assets import CASE_IDS
from demo_runtime import SIZES, REQUIRED

ROOT = "/app/shared-data"
TYPE = "orchestrator::"
PYTHON = "RunPythonScript"
FILE = TYPE + "file"
ENV = dict(OMPI_ALLOW_RUN_AS_ROOT="1", OMPI_ALLOW_RUN_AS_ROOT_CONFIRM="1",
           OMPI_MCA_rmaps_base_oversubscribe="1", OMP_NUM_THREADS="1",
           OPENBLAS_NUM_THREADS="1", DEAL_II_NUM_THREADS="1")
BRAIN_MODES = ["archived", "run with CORAL"]
ORGANS = (
    ("heart", "Heart · MOX iHEART", -1, 0),
    ("circulation", "Systemic · detailed Z-Anatomy", 1, 0),
    ("liver", "Liver · ImmersX", 3, -2),
    ("brain", "Brain · ExaBrain M1 and ImmersX", 3, 0),
    ("fourc", "Lungs · 4C bilateral Z-Anatomy", 1, 2),
    ("alveoli", "Alveolar cell · ExaDG", 3, 2),
)
PHASES = (
    ("data", "Data and provenance"),
    ("inputs", "Input preparation"),
    ("simulation", "Simulation"),
    ("results", "Native results"),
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


PROGRAM = signature([], [])
PROGRAM["dynamic_ports"] = {
    "inputs": {"type": FILE, "label": "Input file", "binding": "alias"},
    "outputs": {"type": FILE, "label": "Output file", "binding": "alias"},
}
REMOTE = signature([("Produced by", FILE, {})], [("Read by", FILE, {})])


def file_alias(path):
    return re.sub(r"[^a-zA-Z0-9_]", "_", path)


def input_file(path):
    return f"{{input:{file_alias(path)}}}"


class Network:
    def __init__(self, organs=ORGANS, file_node="RemoteFile"):
        self.organs = organs
        self.file_node = file_node
        self.nodes = {}
        self.edges = {}
        self.locations = {}
        self.targets = {}
        self.registry = {
            TYPE + self.file_node: REMOTE,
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
            [], [("Selected value", "selection", {"choices": [*CASE_IDS, *BRAIN_MODES, *SIZES]})],
        ))
        return key

    def number(self, name, x, y, value):
        key = str(len(self.nodes))
        self.nodes[key] = dict(kind="registered", type="double", name=name,
                               position={"x": 350 * x, "y": 120 * y},
                               configuration={"value": value, "output_value": "{value}"})
        self.locations[key] = ()
        self.registry.setdefault("double", signature(
            [("value", "double", {"configuration_path": ["value"]})], [("self", "double", {})],
        ))
        return key

    def bind_selection(self, key, target, field):
        selection = self.nodes[key]
        node = self.nodes[target]
        configuration = node["configuration"]
        if node["type"] == TYPE + "Parameters":
            configuration = configuration.setdefault("parameters", {})
        configuration[field] = selection["value"]
        self.bind_parameter(key, "Selected value", target, field, "selection", choices=selection["choices"])

    def bind_parameter(self, source, port, target, field, kind, **settings):
        inputs = self.nodes[target].setdefault("instance_ports", {}).setdefault("inputs", [])
        path = ["parameters", field] if self.nodes[target]["type"] == TYPE + "Parameters" else [field]
        inputs.append(dict(port_id=field, name=field, type=kind, configuration_path=path, **settings))
        self.edge(source, port, target, field)

    def parameters(self, name, organ, phase, x=0, y=0):
        self.registry.setdefault(TYPE + "Parameters", signature(
            [("template", FILE, {"min_connections": 0, "max_connections": 1}),
             ("schema", FILE, {"min_connections": 0, "max_connections": 1})],
            [("Output files", FILE, {"max_connections": 1})],
        ))
        return self.node("Parameters", name, x, y, organ, phase=phase)

    def stage(self, key, label, x, y, binary, args, *, organ, host="compute", ranks=1,
              display_name=None, section=None, phase="simulation"):
        target = dict(binary=binary, target=host, node_id=key, display_name=display_name or label,
                      environment=ENV, argv=dict(enumerate(args)), dependency_ports="false",
                      instance_file_ports="true")
        if self.targets.setdefault(section or key, target) != target:
            raise ValueError(f"Conflicting executable settings for {section or key}")
        self.registry[TYPE + key] = PROGRAM
        return self.node(key, label, x, y, organ, phase=phase, mpi_enabled=ranks > 1, mpi_processes=ranks,
                         run_policy="if_missing")

    def python(self, label, x, y, action, *args, organ, host="compute",
               phase="inputs", script="paper_assets.py"):
        return self.node(
            PYTHON, label, x, y, organ, phase=phase if organ else None, host=host, script=script,
            arguments=json.dumps([action, "{rundir}", *args]),
            run_policy="always",
        )

    def file(self, path, source, consumers, x, y, *, label=None):
        scope = self.locations[source]
        for consumer in consumers:
            scope = common_scope(scope, self.locations[consumer])
        producer = self.nodes[source]
        parameters = producer["type"] == TYPE + "Parameters"
        if producer["type"] == TYPE + PYTHON:
            collection = json.loads(producer["configuration"]["arguments"])[0]
        else:
            collection = producer["type"].removeprefix(TYPE).lower()
        artifact = self.node(self.file_node, label or path, x, y, scope[0] if scope else None,
                             path=path, input_file=bool(consumers), output_file=True,
                             target="auto", location="rundir" if parameters else "workdir")
        if not parameters:
            self.nodes[artifact]["configuration"]["workdir_collection"] = "z-anatomy-paper/" + collection
        self.locations[artifact] = scope
        port = "Output files" if parameters else self.file_port(source, "outputs", path)
        self.edge(source, port, artifact, "Produced by")
        for consumer in consumers:
            self.edge(artifact, "Read by", consumer, self.file_port(consumer, "inputs", path))
        return artifact

    def file_port(self, key, side, path):
        ports = self.nodes[key].setdefault("file_" + side, [])
        alias = file_alias(path)
        ports.append({"id": alias, "port_id": alias})
        return alias

    def grouped_workflow(self):
        root = {"nodes": {}, "edges": {}}
        scopes = {(): root}
        groups = {}
        locations = self.locations

        def add_group(path, label, x, y):
            group = dict(kind="group", type="coral::Network", id="-".join(path), name=label,
                         position={"x": x, "y": y},
                         workflow={"nodes": {}, "edges": {}}, inputs={}, outputs={})
            scopes[path[:-1]]["nodes"][str(len(self.nodes) + len(groups))] = group
            groups[path] = group
            scopes[path] = group["workflow"]

        for organ, label, x, y in self.organs:
            add_group((organ,), label, 350 * x, 120 * y)

        def add_phases(parent, phases):
            present = set(locations.values())
            active = [(phase, title) for phase, title in phases if parent + (phase,) in present]
            for index, (phase, title) in enumerate(active):
                add_group(parent + (phase,), title, 360 * index, 0)

        for organ, *_ in self.organs:
            add_phases((organ,), PHASES)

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

        return root


def host(address, directory):
    settings = dict(address=address, display_name="", ssh={"user": "root", "identity_file": "/run/tutorial-ssh/id_ed25519",
                    "known_hosts_file": f"{ROOT}/virtual-human/known-hosts/{address}"},
                    workdir=f"{ROOT}/virtual-human/{directory}", rundir=f"{ROOT}/virtual-human/stages",
                    visualizer_root=ROOT, mpi={"launcher": "/usr/bin/mpirun"})
    if address == "coral-ssh-slurm":
        settings["scheduler"] = "slurm"
    return settings


def write_generated_workflow(output, graph):
    filename = os.environ.get("VH_NETWORK_FILE", "virtual-human.network.json")
    if not filename or Path(filename).name != filename or not filename.endswith(".network.json"):
        raise ValueError("VH_NETWORK_FILE must be a .network.json filename")
    destination = output / filename
    stamp = output / (".generated-network-sha256" if filename == "virtual-human.network.json"
                      else f".{filename}.sha256")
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


def paper_replay(output):
    network = Network()
    py, solver, file = network.python, network.stage, network.file
    selection = network.selection("MOX pressure profile", -3, 0, None, None, CASE_IDS, CASE_IDS[0])
    settings = network.parameters("MOX settings", "heart", "data", -2)
    network.bind_selection(selection, settings, "condition")
    mox = py("Verify recorded MOX inputs", 0, 0, "mox", input_file("mox-settings.json"), organ="heart", phase="data")
    file("mox-settings.json", settings, [mox], -1, 0)
    file("mox-history.csv", mox, [], 2, 0)
    file("mox-circulatory-parameters.csv", mox, [], 2, 1)

    systemic = py("Read the MOX-calibrated 540-bed circulation", 0, 0, "circulation",
                  input_file("mox.json"), organ="circulation", phase="results")
    lungs = py("Read native 4C lung results", 0, 0, "lungs", input_file("mox.json"),
               organ="fourc", phase="results")
    alveoli = py("Read native alveolar replay", 0, 0, "alveoli", input_file("lung-results.json"),
                 organ="alveoli", phase="results")
    file("mox.json", mox, [systemic, lungs], 0, 0, label="Selected MOX campaign")

    liver = py("Read native liver results", 0, 0, "liver", input_file("systemic.json"),
               organ="liver", phase="results")
    brain = py("Read native ExaBrain M1 results", 0, 0, "brain", input_file("systemic.json"),
               organ="brain", phase="results")
    whole_brain = py("Read native whole-brain results", 0, 2, "brain-immersx",
                     input_file("systemic.json"), organ="brain", phase="results")
    brain_inputs = py("Prepare detailed-network brain inputs for CORAL", 0, 0, "brain-parameters",
                      input_file("systemic.json"), organ="brain")
    brain_mode = network.selection("Whole-brain execution", 0, 3, "brain", "inputs",
                                   BRAIN_MODES, BRAIN_MODES[0])
    network.targets[PYTHON]["config"] = {"brain_mode": BRAIN_MODES[0]}
    network.bind_selection(brain_mode, brain_inputs, "brain_mode")
    network.nodes[brain_inputs]["run_when"] = {"path": ["brain_mode"], "equals": BRAIN_MODES[1]}

    file("systemic.json", systemic, [liver, brain, whole_brain, brain_inputs], 1, 0,
         label="Detailed circulation provenance")
    for row, name in enumerate(("z-anatomy-systemic.pvd", "waveform-validation.json",
                                "network.vtk", "terminal_connections.csv", "case.prm",
                                "downstream.csv", "ports-provenance.json"), 1):
        file(name, systemic, [], 2, row)
    for row, name in enumerate(("liver-solid.pvd", "liver-flow.pvd", "liver-pressure-jump.pvd",
                                "liver-results.json"), 1):
        file(name, liver, [], 2, row)
    for row, name in enumerate(("exa-brain.pvd", "brain-results.json")):
        file(name, brain, [], 2, row)
    for row, name in enumerate(("brain-solid.pvd", "brain-flow.pvd", "brain-pressure-jump.pvd",
                                "brain-immersx-results.json", "brain-material-mesh.vtk",
                                "brain-materials.json"), 2):
        file(name, whole_brain, [], 2, row)
    file("lung-results.json", lungs, [alveoli], 2, 0, label="Bilateral 4C deformation provenance")
    for row, name in enumerate(("lungs-tissue.pvd", "lungs-networks.pvd", "root-series.csv", "lobe-volume.csv"), 1):
        file(name, lungs, [], 2, row)
    for row, name in enumerate(("alveolar-cell.pvd", "alveolar-deformation.csv",
                                "alveolar-quantities.txt", "alveolar-results.json"), 1):
        file(name, alveoli, [], 2, row)

    solve_brain = solver("BrainCoral", "CORAL · ImmersX MetricFlowX elastodynamics", 0, 0,
                         "/bin/bash", ["/opt/virtual-human/solve-brain-coral.sh", input_file("brain-coral.prm")],
                         organ="brain", ranks=8, display_name="CORAL brain")
    file("brain-coral.prm", brain_inputs, [solve_brain], 2, 0)
    file("brain-coral-inputs.json", brain_inputs, [], 2, 1)
    for row, name in enumerate(("solid/solid.pvd", "flow/flow.pvd", "flow/pressure_jump.pvd"), 1):
        file(name, solve_brain, [], 2, row)

    write_profile(output, network)


def executable_demo(output, native_assets=None):
    labels = {"heart": "Heart · MOX forcing", "circulation": "Systemic · Z-Anatomy",
              "brain": "Brain · CORAL / ImmersX"}
    files = "LocalFile" if native_assets is not None else "RemoteFile"
    network = Network(tuple((key, labels.get(key, label), x, y) for key, label, x, y in ORGANS), files)

    def stage(label, action, *arguments, organ):
        return network.python(label, 0, 0, action, *arguments, organ=organ,
                              phase="simulation", script="demo_runtime.py")

    condition = network.selection("MOX pressure profile", -3, -2, None, None, CASE_IDS, CASE_IDS[0])
    size = network.selection("Simulation size", -3, 0, None, None, SIZES, "tiny")
    window = network.parameters("Simulation window in seconds", "heart", "simulation")
    network.bind_selection(condition, window, "condition")
    network.bind_selection(size, window, "size")
    request = network.nodes[window]
    for key, label, y, value in (("start_s", "Start time (s)", 2, "0.10"),
                                 ("end_s", "End time (s)", 4, "0.105")):
        control = network.number(label, -3, y, value)
        request["configuration"]["parameters"][key] = value
        network.bind_parameter(control, "self", window, key, "double")

    settings = input_file("demo-request.json")
    ports = input_file("downstream.csv")
    system = stage("Solve Z-Anatomy circulation with MOX forcing", "cardiosystemic", settings, organ="circulation")
    liver = stage("Solve coupled ImmersX–MetricFlowX liver", "liver", settings, ports, organ="liver")
    brain = stage("Solve regional brain with CORAL and ImmersX", "brain", settings, ports, organ="brain")
    lung = stage("Solve lung and alveolar wall with 4C and ExaDG", "pulmonary", settings, organ="fourc")
    network.file("demo-request.json", window, [system, liver, brain, lung], 0, 0,
                 label="MOX case, size and time window")
    network.file("downstream.csv", system, [liver, brain], 1, 0,
                 label="Computed hepatic and cerebral ports")
    for name, node in (("cardiosystemic", system), ("liver", liver), ("brain", brain), ("pulmonary", lung)):
        outputs = [value for value in REQUIRED[name] if value != "downstream.csv"]
        for row, value in enumerate((*outputs, f"{name}-execution.json"), 1):
            artifact = network.file(value, node, [], 2, row)
            if value == "alveolar-cell.pvd":
                network.locations[artifact] = ("alveoli", "results")
            elif value == "mox-heart.csv":
                network.locations[artifact] = ("heart", "results")
    write_profile(output, network, native_assets=native_assets)


def write_profile(output, network, native_assets=None):
    configuration = {
        "runs_directory": f"{ROOT}/virtual-human/records",
        "Hosts": {"compute": host("coral-ssh-slurm", "compute")},
        "Executables": network.targets,
        "Parameters": {"Parameters": {"target": "compute", "dependency_ports": "false"}},
    }
    if native_assets is not None:
        workspace = output.resolve()
        settings = {"address": "", "workdir": str(workspace), "rundir": str(workspace / "stages"),
                    "visualizer_root": str(workspace), "mpi": {"launcher": "mpirun"}}
        configuration.update(runs_directory=str(workspace / "records"), Hosts={"compute": settings})
        target = network.targets[PYTHON]
        target["script_directory"] = str(Path(__file__).resolve().parent)
        target["environment"] = {**target["environment"], "DEALIIX_DEMO_ASSETS": str(native_assets.resolve(strict=True))}
        # The native profile may live in a site environment with already installed solvers.
        for name in ("PYTHONPATH", "DEALIIX_LIVER_BINARY", "DEALIIX_LIVER_MPI_LAUNCHER", "DEALIIX_MPI",
                     "FOURC_EXECUTABLE", "FOURC_IMAGE", "FOURC_EXTRA_GID", "FOURC_RANKS",
                     "EXADG_ALVEOLAR_EXECUTABLE", "EXADG_RANKS",
                     "VH_METRICFLOWX_EXECUTABLE", "VH_METRICFLOWX_MPI", "VH_DEMO_MPIRUN",
                     "VH_CORAL_EXECUTABLE", "VH_BRAIN_CORAL_PLUGIN", "VH_BRAIN_CORAL_LAUNCHER"):
            if name in os.environ:
                target["environment"][name] = os.environ[name]
    profile = {"backend": {"id": "orchestrator"}, "configuration": record(configuration)}
    graph = {"version": 1, "registry": "orchestrator", "registries": {"orchestrator": network.registry},
             "workflow": network.grouped_workflow(), "backend_configuration": profile}
    write_generated_workflow(output, graph)
    (output / "backend.config.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--paper-replay", action="store_true", help="Generate the archived scientific workflow")
    mode.add_argument("--native-assets", type=Path, help="Run the demo on this host with the extracted assets")
    args = parser.parse_args()
    destination = args.destination
    destination.mkdir(parents=True, exist_ok=True)
    if args.paper_replay:
        paper_replay(destination)
    else:
        executable_demo(destination, native_assets=args.native_assets)
