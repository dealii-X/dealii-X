# Virtual Human one-way workflow

The Compose stack includes dealiiX Platform, CORAL, Coral Visualizer, lifeX, ExaDG,
ExaBrain, MetricFlowX, ImmersX and 4C. The checked-in base Compose is the artifact
from [build 47363588862](https://github.com/dealii-X/dealii-X/actions/runs/47363588862).
It pins Platform PR [#277](https://github.com/2listic/dealiiX-platform/pull/277) at
`8d982c01a5d5bd3bfa8e41936e6922105cd465f2` and is usable after the Actions
artifact expires. Both the scientific MetricFlowX build and the SDK used by
ImmersX use Trilinos.

## Start from a clean checkout

Use Docker with Compose and BuildKit, Python 3, `curl`, `jq` and `ssh-keygen`. The
4C, ExaDG and lifeX images use Linux amd64. Build hosts with other architectures
need amd64 emulation.

The 4C image builds from the recipe in this checkout, copied from
[PR #51 at `ce2d04b`](https://github.com/dealii-X/dealii-X/tree/ce2d04ba65b76b0aa1a73b25fed9d3fa1b54b027/containers/4c).
The recipe fetches its pinned 4C revision over HTTPS.

~~~bash
./workflows/virtual-human/start.sh
~~~

The script installs the verified inputs, builds missing images, and starts
Platform and its services. Enter the campaign archive password when prompted.
Open the Platform address printed by the script and load
`/app/shared-data/virtual-human/virtual-human.network.json`. The Desktop
container is already configured for the Python workflow service. Runtime logs,
run records and outputs are under `.dealiix-tutorial/shared-data/virtual-human`.
For a different host port, set `PLATFORM_PORT` when invoking Compose.

Choose **baseline** or **hypertension** at the MOX heart mock. Set **4C run selection** independently on
the main canvas. **pilot** runs 4C for 0.20 s and checks the resulting
solution. **full run** starts 4C directly with the full simulation deck and
then runs the pulmonary post-processing and **ExaDG · Alveolar**. Both
modes generate the selected deck as `lung.4C.yaml` in the run directory. The full run passes the deformation history and mesh metadata to ExaDG
in `alveolar-replay.zip`. ExaDG replays one alveolar cell.

To recreate a selector from scratch, open the Python stage’s gear and add
`condition`, `runselection` or `lobe` under **parameters**. Choose
**Selection input…** beside the field, enter its choices, then apply and
save. Drag that input onto the empty canvas to create a matching selector.
Connect the same **4C run selection** output to the preparation, pilot check
and post-processing inputs so one dropdown controls all three.

In the gear for **Validate the 0.20 s pilot run**, enable **Only run when**,
choose **parameters / runselection**, select **pilot** and save. Repeat on
**Recover deformation gradients and gas balances** with **full run**.
The 4C solver runs in both modes. ExaDG follows the full-run branch through
its input file, `alveolar-replay.zip`.

Open **ExaDG · Alveolar → Alveolar input preparation**. Set **Alveolar lobe**
to 4 or 5 (default 5). Open the gear on **Prepare the selected alveolar
replay** and set `parameters.element_id_4C` to a one-based 4C tetrahedron
ID in that lobe. Leave it at 0 to use the campaign's interior-site
selection, which maximizes the minimum distance to the exterior-face
centroids and the hilar clamp. The selected site's `F(t)` drives the ExaDG cell. The node
records the element ID, reference centroid and source checksums in
`transfer.json`.

A stage has a separate numbered **Input file** port for each file.
The order follows the command-line arguments. Files read through a solver
deck follow those explicitly referenced on the command line.

The main canvas, organ groups and subgroups use the Elastic layout positions
saved in Electron. Subsequent launches preserve a workflow edited and saved
at the generated path.

The main canvas also contains a CORAL example branch. **CORAL · deal.II mesh**
uses the `vtk-single` example to generate, refine and export a bulk grid as
`bulk-grid.vtk`. The **Bulk mesh** File node passes that grid to **CORAL · ImmersX coupled
Poisson**, which uses it for the bulk part of the installed
`coupled_poisson_2d` example and produces three PVD files. Each child graph
uses its own plugin registry on the CORAL worker. Startup places `coupled_poisson_linked.prm` in the CORAL workdir.
**Prepare coupled Poisson parameters** reads that template and binds
`{input:mesh}` to **Bulk mesh**. Open the generator's gear to override
solver settings. **Coupled Poisson parameter file** selects `solver.prm`
in its workdir collection. ImmersX reads the resulting File through its
`parameters` input. To rename the mesh or parameter file, edit the
corresponding File node once.

Every executable, Python stage, transfer and parameter generator uses
`if_missing`. Their File outputs are stored under the producing host's
`{workdir}/virtual-human-cache/<collection>/<run>/<stage>/`. The backend checks the stage inputs and
the collection contents before reusing a successful generation. Changing a
pressure profile or lobe can create another generation. Switching back can
reuse the earlier one. The pilot validation has no output and checks the
selected pulmonary result whenever its condition is met.

Preparation and post-processing stages use the **Python script** registry
entry. Each instance has its own display name, worker, script path relative to
`/opt/virtual-human`, and JSON array of arguments. The [node reference](NODES.md) lists the inputs, outputs and
execution settings for every node in the graph.

To validate the graph against the running service:

~~~bash
workflows/virtual-human/compose.sh exec -T dealiix-platform \
  /opt/virtual-human/workflow-service.sh \
  --configuration /app/shared-data/virtual-human/backend.config.json \
  validate /app/shared-data/virtual-human/virtual-human.network.json
~~~

## Run Electron from a local Platform checkout

~~~bash
./workflows/virtual-human/start-electron.sh
~~~

The script uses the existing Virtual Human images and runs the local frontend
checkout at `.dealiix-tutorial/platform-frontend`. It clones the frontend PR
branch on first use and verifies its protocol against the running backend.
Pass a different Platform checkout as an argument to develop there.
Open the host-side network
path printed by the script. The backend runs on the Compose network and
continues to use the Slurm and organ worker containers. The launcher fetches the
pinned Python workflow service on first use and runs it with the dependencies
already installed in the Platform image.

## Campaign inputs

The bootstrap installs and checks the public archives from the project
[assets release](https://github.com/dealii-X/dealii-X/releases/tag/assets). The
pulmonary archive contains the four Lung3D masks, the frozen 525-tetrahedron mesh,
the corrected 4C decks, and the post-processing scripts. The IRCAD11 driver
archive contains the campaign code and the startup templates. The paths in those
templates are filled in by the workflow. The MOX recordings already have a
published asset and are downloaded and verified by the graph.

It also includes the archived baseline radius profile shared by
the two ExaBrain cases. The archive includes source attribution and provenance. The source
CT scans, segmentation surfaces and HeMoLab atlas files are absent. The bootstrap downloads the AES-256-encrypted archive and prompts for its
password in the terminal with input hidden. Obtain the password from the
project team. Once the files are installed, the bootstrap reuses them after
checking their hashes. All expected paths and SHA-256 hashes are listed in
[assets.json](assets.json).

~~~bash
python3 workflows/virtual-human/campaign_assets.py --check
~~~

To install from a local copy of the protected or decrypted ZIP, pass its path
with `--circulation-archive`. The files are mounted read-only and can reside on
a separate filesystem.
Set `VH_CAMPAIGN_DIR` to an absolute path if using a shared directory populated
with the same inputs. `VH_IRCAD11_CONTEXT` can select an existing verified
driver directory for the container build.

## Workflow and provenance

- **Heart and circulation.** The graph starts from the recorded MOX/iHEART
  histories, verifies the asset, and derives signed QAV in m³/s. It stages the
  meshes and calibrated parameters for MetricFlowX v3 at
  `68fc2f13d0ddddbd9f75dd595ac34b3e4e5529c1`. Its Trilinos build replaces the
  Both cases retain their parameters and recorded durations of 8 and 11.636 s.
  [#39](https://github.com/dealii-X/dealii-X/pull/39) · [#42](https://github.com/dealii-X/dealii-X/issues/42)
- **Liver.** The signed outflows of terminals 900, 901 and 903–908 feed the hepatic
  artery. Terminal 1508 supplies the vena cava pressure. The portal reservoir is
  held at 8 mmHg. The graph generates an initial state at 16 MPI ranks before
  starting the transient. The original checkpoint uses a different MPI DoF
  ownership layout. [ImmersX #502](https://github.com/luca-heltai/immersx/issues/502)
  common reference annulus, and supplies the selected beat to the ExaBrain
  solver from [ExaBrain PR #4](https://github.com/BRAINIACS-Group/ExaBrain/pull/4).
- **Lung and alveoli.** The graph reads the verified Lung3D snapshot and
  recalculates the pulmonary pressures from MOX QPV, pLA and pVENPUL. Each
  deformable 4C pilot covers 0.20 s and checks the ALE motion, blood fraction and
  deformation gradient. The validation stage logs the step count and final time.
  In full-run mode, the post-processing stage
  provides all nine components of F for one ExaDG cell in the selected lobe.
  [#50](https://github.com/dealii-X/dealii-X/issues/50) · [#51](https://github.com/dealii-X/dealii-X/pull/51) · [#52](https://github.com/dealii-X/dealii-X/issues/52)

The workflow regenerates the cerebral annulus and
alveolar cell grids. Validation for this integration covers builds, launch and
graph preflight. The complete coupled runs were outside that validation scope. 