# Virtual Human authoring

The executable demo opens with five nodes. **Simulation settings** supplies the MOX case, atlas size and absolute time window. The other four nodes are groups for **Heart and circulation**, **Liver**, **Brain**, and **Lungs and alveoli**. The first solver already produces the heart trace and drives the systemic network. The pulmonary adapter already runs 4C and ExaDG together.

The former demo had 12 nodes at the root and 40 across its groups. This version has five at the root and 11 in total. Two File nodes transport the settings document and the downstream pressure waveforms. The Parameters node writes the settings document. Each solver adapter reads and validates it. Fixed result files and receipts are declared by the executables and stay in the stage directory, where relative PVD references continue to resolve. The dashboard has the same four groups, with shared settings and run controls beside them.

The archived paper replay is a separate workflow with its own scientific checks. The demo retains the dataset sources, checksum and time-window checks, solver invocations, and result receipts. The old request command is still accepted by the Python adapter for archived workflows.

## Rebuild with MCP

Use the Platform checkout pinned by this branch. Provide Python with the orchestrator dependencies and install the Platform npm dependencies before invoking its MCP tools. The following uses an empty asset directory. Preflight checks the graph and the registered commands. It does not open the simulation data or run the commands.

~~~sh
mkdir -p /tmp/vh-authoring-assets
node workflows/virtual-human/author-demo.mjs /tmp/vh-authoring-mcp \
  --platform /path/to/dealiiX-platform \
  --python /path/to/backend-venv/bin/python \
  --native-assets /tmp/vh-authoring-assets
~~~

Choose a fresh destination. The driver installs the definitions via the MCP administration server, then adds groups, stages, settings, ports, wires, exposures and dashboard widgets via the workflow server. The result is a separate backend profile and workflow. The driver ends with backend preflight.

## Rebuild in the desktop

Start from an empty graph. Load the backend settings preset in **Settings → Backend Settings → Import from file**. Place **Parameters**, expose its four fields as inputs, then add four groups. Put each corresponding solver inside its group. Inside **Heart and circulation**, add the two File nodes with location **rundir** and enable both input and output on each. Connect the settings File to the systemic solver. Connect the downstream output from the systemic solver to the pressures File. Expose both File read ports and the settings File write port to the parent. Connect the Parameters node to the settings File and the two group outputs to the other solvers.

Open **Configure dashboard**. Add the exposed inputs, run controls and status, and one result panel per group. The result picker lists files declared by solvers even when their ports are internal to the groups. Save the dashboard with the graph. The Electron smoke test exercises the editor from a blank canvas and performs preflight on the saved file. It never submits a run.

~~~sh
DEALIIX_FRONTEND=/path/to/dealiiX-platform \
PYTHON=/path/to/backend-venv/bin/python \
node workflows/virtual-human/simple-authoring-e2e.cjs
~~~

## Lessons for the backend

- **Keep File nodes where users choose storage or provenance.** In this graph both remaining files have known producers, fixed paths and downstream readers. A direct typed file edge from a fixed producer output to a consumer could remove those two nodes and preserve the snapshots and dependency ordering. An explicit File still makes sense for imports, transfers and publication to a permanent destination.
- **Promote the settings document to a reusable node.** A template with typed fields gives the editor and dashboard a single source for the MOX case, atlas size and bounds. Today the ordering and case-specific limit of the time window are checked by the adapter. A backend capability for application-owned preflight validators could surface those errors before allocating a slot.
- **Describe external program dependencies explicitly.** Python executable discovery alone cannot attest the solver adapters, installed assets or worker modules. The demo keeps its checks at execution time. Declaring a checked script or asset manifest in the executable profile would improve preflight and make cache identity more complete.
- **Expose declared outputs to authoring tools.** The dashboard and MCP now surface fixed outputs of stages inside groups. Those outputs can be selected before any run exists, without an extra canvas node for each file.
