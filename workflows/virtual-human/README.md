# Virtual Human · Z-Anatomy

## Quickstart

1. **Start Coral.** With Docker running and Docker Compose installed, run
   one of these commands from the repository root.

   For the browser desktop, run the following command and open the URL
   printed by the launcher (usually [http://127.0.0.1:6081](http://127.0.0.1:6081)).

   ```sh
   ./workflows/virtual-human/start-remote.sh
   ```

   For native Electron, install Git, Node.js with npm, Python 3, `jq`,
   `curl` and `ssh-keygen`, then run

   ```sh
   ./workflows/virtual-human/start.sh
   ```

   Both launchers download and verify the demo data and [dashboard previews](#dashboard-previews)
   automatically. The first launch may also download about 1.52 GB of solver archives.

2. **Open the eight-organ master.** In Coral, choose **Import / Export → Import Graph**.
   The launcher prints the path to the executable demo. For the master, select
   the file that matches your desktop.

   | Desktop | Master file |
   | --- | --- |
   | Browser | `/opt/virtual-human/networks/virtual-human-explicit-pipelines.network.json` |
   | Native Electron, relative to the repository root | `workflows/virtual-human/networks/virtual-human-explicit-pipelines.network.json` |

3. **Explore the dashboard.** Select **Dashboard** and choose an organ such
   as **Heart** or **Lungs** to see its plots and videos. You can view the
   previews immediately. Running the full master requires [additional worker data and runtimes](#extended-model-requirements).

**To run a first simulation**, import the [executable demo](#executable-demo)
using the path printed after `Network:` by the launcher. Keep the default
`tiny` size and the 0.100–0.105 s window. Choose **Run → Validate graph**,
then **Run → Run new job** once validation succeeds.

## Saved workflows

Open one of these files in Coral with **Import Graph**. Native Electron can
read the repository directly. The Docker desktop mounts the same directory
read-only at `/opt/virtual-human/networks`. To edit the master, copy the
whole `networks` directory to a writable location so its links stay intact.

| Entry point | What it provides |
| --- | --- |
| [Eight-organ master](networks/virtual-human-explicit-pipelines.network.json) | Simulation parameters and ten dashboard views, including the 4D CT lung view. The eight [linked workflows](networks/explicit-pipelines/) can also be opened individually. |
| [Executable demo](networks/virtual-human-demo.network.json) | A new solve using the released v5 datasets and the selected MOX interval. Use the default launcher mode. |
| [Scientific replay](networks/virtual-human-paper.network.json) | The detailed campaign with archived fields and an optional whole-brain solve. Launch with `VH_WORKFLOW_MODE=paper` and `VH_PAPER_ROOT` pointing to the verified campaign. |

The master connects heart, systemic circulation, liver, brain, lungs,
alveolar cell, cardiomyocyte and perivascular space.

### Dashboard previews

To fetch the previews without starting the stack, run this command from
the repository root before opening or copying the master.

```sh
./workflows/virtual-human/fetch-demo-media.sh
```

The script downloads [virtual-human-demo-media-v1.tar.gz](https://github.com/dealii-X/dealii-X/releases/download/assets/virtual-human-demo-media-v1.tar.gz)
from the `assets` release. It verifies the archive, manifest and individual
SHA-256 checksums before installing 16 CSV files, nine MP4 clips and the
ParaView heart scene in `networks/explicit-pipelines/demo-media/` next to
the linked workflows. Git ignores that directory. The previews are static
and can be viewed without a solver.

Run the script again to verify an installed copy. Use `--verify-only` to
require an existing installation or `--archive /path/to/virtual-human-demo-media-v1.tar.gz`
for offline installation. If files have changed, move the existing directory
aside before reinstalling.

### Extended model requirements

Running the extended model requires a provisioned Virtual Human worker.
In addition to the v5 datasets, the worker uses atlas geometry, meshing
code and solver templates in `compute/atlas-pulmonary`, precomputed heart
and cardiomyocyte series and visualization states in `compute/postprocessing`,
and the rendering, ExaBrain and ExaDG runtimes. Individual organ runs also
use `compute/standalone-inputs/normal-tiny`. These paths are relative to
`/app/shared-data/virtual-human` on the worker. The demo launcher installs
the demo assets only. Use the executable demo for a fresh installation.

## Executable demo

Select the MOX condition and the simulation size on the canvas. The five
sizes are **tiny**, **small**, **medium**, **large** and **exascale**.
Set **Start time (s)** and **End time (s)** in the numeric controls on the
canvas. The default is a five-millisecond normotensive **tiny** run. The window is
on the absolute MOX clock. Each organ prepares its own initial condition
and records whether its native output clock begins at zero. Starting a
late demo window initializes a new short solve at that window.

The systemic stage integrates the selected atlas network using the signed
MOX forcing. The liver and regional CORAL/ImmersX brain consume the signed
hepatic and cerebral traces written by that solve. The lung uses its
independent MOX pulmonary circuit, and the ExaDG cell uses deformation
computed by the new 4C solve. The tissue/vascular data shown are the native
outputs generated by the selected run. The displayed collections share the
absolute MOX clock and the native solver files retain their original times.

The selected size controls the released meshes and vascular networks.

| Size | Systemic cells / terminal links | Liver tetrahedra / vascular beds | Brain tetrahedra / vascular pairs | Lung tetrahedra | Alveolar cells |
| --- | ---: | ---: | ---: | ---: | ---: |
| `tiny` | 349 / 38 | 370 / 12 | 223 / 219 | 405 | 192 |
| `small` | 698 / 38 | 370 / 370 | 1,784 / 219 | 1,208 | 1,536 |
| `medium` | 1,396 / 38 | 2,960 / 370 | 27,154 / 219 | 1,802 | 12,288 |
| `large` | 9,707 / 540 | 12,786 / 12,786 | 27,154 / 26,784 | 4,169 | 98,304 |
| `exascale` | 19,414 / 540 | 102,288 / 12,786 | 217,232 / 26,784 | 19,645 | 786,432 |

`large` and `exascale` use the detailed MOX-calibrated systemic atlas.
The three smaller sizes use the compact Z-Anatomy network. Every brain
size retains the ten regional material labels. All sizes read the same
MOX heart recording and pulmonary circuit input for the selected condition.

Point `VH_DEMO_ASSETS` at the extracted release containing `asset-files.json`
and the `cardiosystemic`, `liver`, `brain` and `pulmonary` datasets. With no
override, the launcher installs the pinned archive from the
[deal.II-X assets release](https://github.com/dealii-X/dealii-X/releases/tag/assets)
into a versioned directory under `.dealiix-tutorial/assets`. Both launchers
check the manifest and each file against the pinned release before preparing
the graph.

The systemic, hepatic, cerebral and pulmonary geometries adapt
[Z-Anatomy at revision `69a462699601`](https://github.com/Z-Anatomy/Models-of-human-anatomy/commit/69a462699601928c00ae2d7a619c65f6a2290571).
The atlas credits Gauthier Kervyn and Marcin Zielinski and carries a
CC BY-SA 4.0 notice. The notice at that revision credits BodyParts3D
(Database Center for Life Science, CC BY-SA 2.1 Japan) as the upstream
model and lists additional component credits. The release includes the full
notice in `cardiosystemic/Z-Anatomy-License.txt`.
[Pinned atlas notice](https://raw.githubusercontent.com/Z-Anatomy/Models-of-human-anatomy/69a462699601928c00ae2d7a619c65f6a2290571/License.txt).

The execution worker needs compatible native MetricFlowX, ImmersX–MetricFlowX,
CORAL brain, 4C and ExaDG executables. The assets provide solver inputs and
runners. Their READMEs identify the solver selectors and tested tiers.

The demo launchers run 4C and ExaDG in separate solver containers by default.
Set `VH_PULMONARY_DOCKER=0` for a worker image that contains both solvers.
The worker sends fixed MPI commands to these services over the private Docker
network. They share the stage directories so the deformation passed to ExaDG
comes from the newly generated 4C fields. Each solver keeps its own MPI and
system libraries. Configure the images through `VH_FOURC_RUNTIME_IMAGE` and
`VH_EXADG_RUNTIME_IMAGE`, and their platforms through `VH_FOURC_RUNTIME_PLATFORM`
and `VH_EXADG_RUNTIME_PLATFORM`. The two images must contain OpenSSH and the
pinned solver at `/usr/local/bin/4C` or `/opt/exadg/bin/alveolar_hex` respectively.

For the default Linux amd64 solver services, both launchers reuse compatible
local images or download the pinned release archives on the first launch.
They verify each archive's size and SHA-256 before importing it into Docker.
The two archives total about 1.52 GB. Later launches reuse the imported images.

The [4C runtime archive for Linux amd64](https://github.com/dealii-X/dealii-X/releases/download/assets/virtual-human-fourc-85375f4-linux-amd64.tar.gz)
contains the solver at revision `85375f4` and its MPI and OpenSSH runtime.
Its SHA-256 is `31479364874fd4f5383e0cca986568675792dbadbfad11246a6615791b13c45e`.
For offline installation, load a previously downloaded copy. Set
`VH_FOURC_RUNTIME_IMAGE=dealiix/virtual-human-pulmonary:runtime-85375f4-amd64`
to select it explicitly.

```sh
docker load -i virtual-human-fourc-85375f4-linux-amd64.tar.gz
```

The archive uses the [pinned 4C source](https://github.com/4C-multiphysics/4C/tree/85375f44a6016ed39516ba1d3c9f501e6ae02888).
The source build and the OpenSSH layer can be reproduced from the two
Dockerfiles in `containers/4c`.

```sh
docker build --platform linux/amd64 -t dealiix/vh-fourc-base:85375f4 containers/4c
docker build --platform linux/amd64 -f containers/4c/Dockerfile.pulmonary-runtime \
  -t dealiix/virtual-human-pulmonary:runtime-85375f4-amd64 containers/4c
```

The [ExaDG runtime archive for Linux amd64](https://github.com/dealii-X/dealii-X/releases/download/assets/virtual-human-exadg-dcbfa96-linux-amd64.tar.gz)
contains the alveolar solver at revision `dcbfa96` and its MPI and OpenSSH
runtime. Its SHA-256 is `b7629e16bd92bb46f271c29c4975dab3ce5e58ce809caed5081a6dcb1ea82749`.
For offline installation, load a previously downloaded copy. Set
`VH_EXADG_RUNTIME_IMAGE=dealiix/virtual-human-alveolar:runtime-dcbfa96-amd64`
to select it explicitly.

```sh
docker load -i virtual-human-exadg-dcbfa96-linux-amd64.tar.gz
```

The archive contains binaries from [ExaDG](https://github.com/temuer/exadg/tree/dcbfa9680ec7c3f53a779c5a232a7ff01c19a2f9),
[deal.II](https://github.com/dealii/dealii/tree/02c5025ef5e042381dbd5772a73691520a4b1aea)
and [SymEngine](https://github.com/symengine/symengine/tree/v0.14.0).
The [Ubuntu runtime package inventory](https://github.com/dealii-X/dealii-X/releases/download/assets/virtual-human-exadg-dcbfa96-linux-amd64-runtime-packages.tsv)
records the installed binary and source package versions. The runtime
Dockerfile in `containers/virtual-human/exadg-runtime` packages the SDK image
with the same solver executable and dynamic libraries.

For an existing installation on a compute host, pass
`--native-assets /path/to/demo-assets` to `make_network.py`. This produces
an execution profile with an empty SSH address and uses the native binaries
configured in the environment. The backend can validate and run the same
network on that host under the site's allocation.

The Platform HPC worker completed the full `tiny` workflow for the normal
window 0.100–0.105 s and the severe window 11.631–11.636 s. Both runs took
about 36 seconds from worker start to completion. The hepatic and cerebral
stages matched the systemic `downstream.csv` hash. Every published PVD
collection started and ended at the selected MOX times.
The same worker completed `small`, `medium`, `large` and `exascale`
over 0.100–0.101 s under normal pressure. The `exascale` brain dataset
uses a conforming, pre-refined 217,232-tetrahedron mesh.

The pinned v5 datasets carry ten Z-Anatomy material IDs and the physical
coefficients on each tetrahedron. CORAL/ImmersX uses the same regional
Kelvin–Voigt material table for every tier and both MOX pressure profiles.
The shear modulus and viscosity use the archived male MRE134 50 Hz fit.
The cerebellum and brainstem share their reference coefficients, the ventricular
CSF retains its reference values, and the corpus callosum has its own material.
The grid also stores density (1,000 kg/m³) and first Lamé parameter (1 MPa).
See the [material table](brain-materials.json) and the [MRE study](https://doi.org/10.1002/hbm.25192).

The desktop editor also ran the complete normotensive **tiny** workflow with
the canvas controls set to 0.101–0.104 s. The heart recording and all nine
native VTK collections matched the edited window.

With the v4 assets and the separate pulmonary containers, the Docker workflow
completed at `tiny` over 0.100–0.101 s in the normal profile and
11.631–11.632 s in the severe profile. The nine VTK collections and the heart
trace matched each requested interval. ExaDG reproduced the deformation
gradient sampled from the 4C result within 2.4 × 10⁻¹¹ in both cases.

The v5 pulmonary templates assign the blood diffusivities to the vascular
lines and the air diffusivities to the airways. The five grids and the two
MOX pressure histories have the same checksums as in v4. Each v5 pulmonary
run records the selected template and generated deck digests. Both profiles
passed the native 4C–ExaDG `tiny` workflow over an off-grid 1 ms window.

The paper replay remains available with `VH_WORKFLOW_MODE=paper` and
`VH_PAPER_ROOT` for the scientific archives. The following sections describe
that path.


The Platform workflow uses the same detailed Z-Anatomy systemic fit, signed MOX inputs and native organ archives as the scientific campaign. Choose one MOX pressure profile to trace it through every organ. The detailed arterial and caval histories drive the liver and both brain models. The bilateral 4C lung uses the independent pulmonary circuit from the same MOX history. [Scientific tracking and calibration](https://github.com/dealii-X/dealii-X/issues/16).

## Launch

For the Docker desktop, use `start-remote.sh` on the machine running Docker
Engine and Compose. Both launchers use the Platform revision pinned by the
repository by default. The Docker bootstrap resolves this revision in both
ordinary Git checkouts and linked worktrees.
The Docker launcher prepares the graph and SSH keys and downloads the
solver archives in its bootstrap container. Both launchers reuse the loaded
`dealiix/virtual-human-execution:z-anatomy-paper-brain-coral` image when
available. On a fresh checkout, they download and verify the
[pinned CORAL/ImmersX driver](https://github.com/dealii-X/dealii-X/releases/download/assets/virtual-human-brain-coral-driver-v1.tar.gz)
and build it with the pinned worker SDK. The archive contains the same
application and four headers used in the scientific campaign. The worker
takes its ten regional material coefficients and geometry from the selected
Z-Anatomy dataset.

Set `VH_BRAIN_RUNTIME_IMAGE` to select a compatible prebuilt image or
`VH_BRAIN_APP_DIR` to select a local source directory. The launcher checks
registration of the coupled CORAL operation before starting the services.
`--prepare-only` writes the graph and mounts. The pulmonary images are installed when the services are started.

```sh
./workflows/virtual-human/start-remote.sh --prepare-only
./workflows/virtual-human/start-remote.sh
```

Use `start.sh` for native Electron. The launcher updates the Platform submodule
and installs the dependencies in its lockfile. The backend, worker and
visualizer run in Docker.

```sh
./workflows/virtual-human/start.sh
```

Run `start-electron.sh /path/to/coral` to use a compatible Platform checkout with local edits.

Choose **Import / Export → Import Graph** and open the graph printed by the
launcher. Default ports are 6081 for the Docker desktop, 8009 for the
visualizer and 2223 for SSH. To prepare a fresh graph alongside an edited
workflow, set `VH_NETWORK_FILE` to a new `.network.json` filename.

For the paper replay, point `VH_PAPER_ROOT` at the verified scientific
archive. The default is `~/dealii-X/virtual-human/detailed-campaign`.
The worker and visualizer share read-only native fields. The workflow
publishes small PVD indices and receipts after validating the parent
circulation checksum and tissue endpoints. The liver indices use the exact
clock from the verified tissue and vascular diagnostics. [Node inventory](NODES.md)

Each paper lung replay requires the verified `platform-replay` under
`analysis/lungs-corrected-scalar-map/<case>/`. The output receipts record
the corrected scalar assignment for the atlas fields. The archived ExaDG
result requires an audit showing that the corrected lobe 5 driver agrees
at the native and solver times to floating-point precision.

## Whole-brain CORAL run

The regional brain replay and CORAL input preparation require the verified
MRE archive for the selected profile. The replay exposes the reference mesh as
`brain-material-mesh.vtk` and the coefficient table as `brain-materials.json`.
The mesh retains the ten anatomical material IDs and the cellwise shear
modulus, viscosity, density and first Lamé parameter. The replay verifies the
native solver clock and checksums for the selected solid and vascular fields.

The default `archived` choice exposes the existing result. Choose `run with CORAL` in **Whole-brain execution** to prepare the same regional ImmersX deck and execute the coupled MetricFlowX elastodynamics application body through a native CORAL graph. The graph constructs `ImmersX::BrainMetricFlowXElastodynamics` from the generated PRM and calls its `run` operation. CORAL initializes MPI once. The result is a separate execution record of the same model with the selected inputs.

Set `VH_BRAIN_APP_DIR` to `$VH_PAPER_ROOT/inputs/brain-coral-source` to request the optional plugin build when starting the stack. The source directory contains the archived coupled application, app headers and source receipts. The execution image must have ABI-compatible ImmersX, MetricFlowX and CORAL SDKs. The build reuses the native app body from the verified `app.cc` and checks registration before installing the worker. On a campus host, build the module with `containers/virtual-human/brain-coral/CMakeLists.txt` against the matching SDK or use the accompanying native reproduction receipt. The launcher accepts `VH_CORAL_EXECUTABLE` and `VH_BRAIN_CORAL_PLUGIN` for a native worker.

The coupled brain solve needs an HPC-class worker and the exact CCO archive under `inputs/brain-immersx/network`. Keep the archived mode for a local interactive review.

## Validation

With the dashboard previews, pinned Coral submodule and its npm dependencies installed, check
the saved workflows from the repository root. This command regenerates the
demo and replay in a temporary directory and compares both to their snapshots.
It saves and reopens the eight organ workflows, their master, the demo, the
replay and the Coral examples with the pinned editor. It checks named ports,
group bindings, links, dashboard references and local media. It also checks
the native brain graph against Coral’s network schema. No solver runs.

For older local copies, follow the
[pre-release v1 migration guide](https://github.com/2listic/coral/blob/11439282111b3874caeaa44daade15766eaefc25/docs/migrate-v1-ports.md)
in the pinned checkout. Keep linked files together and migrate the children
before their master.

```sh
node workflows/virtual-human/check-networks.cjs
```

To validate the generated workflow against the running Docker worker, run
the following command after launch.

```sh
workflows/virtual-human/compose.sh exec -T dealiix-platform \
  /opt/virtual-human/workflow-service.sh \
  --configuration /app/shared-data/virtual-human/backend.config.json \
  validate /app/shared-data/virtual-human/virtual-human.network.json
```

For the graphical authoring smoke, set `DEALIIX_FRONTEND` to the compatible frontend and run `node workflows/virtual-human/frontend-authoring-e2e.cjs` after launching the backend.
