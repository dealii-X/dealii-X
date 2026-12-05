# Virtual Human node reference

Each row describes one node in the generated workflow. IDs are the keys in
`virtual-human.network.json`. References in the input and output columns point
to other rows in this document. A group can expose a file port to the outer
graph while keeping its result files inside the group.

## Pressure profile and group interfaces

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 0 | Pressure profile | Select `baseline` or `hypertension`. | User selection | Condition parameter → 1 |
| 1 | MOX heart mock | Verify the recorded electromechanics history and write the selected case, time window and source paths. Python on `compute`. | 0 | 3 |
| 3 | Selected MOX history | `mox.json` carries the selected history into circulation. | 1 | 81 |
| 33 | ADAVN results and MOX traces | `adavn-results.json` carries the traces and ADAVN output paths to the organ groups. | 81 | 82, 83, 84 |
| 81 | Systemic circulation · ADAVN | Prepare, solve and collect the whole-body circulation. | 3 → 2 | 5 → 33 |
| 82 | Liver · IRCAD11 | Apply hepatic artery flow and vena cava pressure to the liver model. | 33 → 10 | Internal outputs 22, 23 |
| 83 | Brain · ExaBrain | Drive the brain model with the selected cerebral vessel history. | 33 → 24 | Internal output 31 |
| 84 | Lungs · 4C and ExaDG | Drive pulmonary deformation and gas transport, then replay deformation in two alveolar cells. | 33 → 32 | Internal outputs 53, 63, 73, 76, 77 |

## Stage subgroups

| Organ group | Subgroups |
| --- | --- |
| Systemic circulation · ADAVN | Input preparation, simulation, post-processing |
| Liver · IRCAD11 | Data acquisition and staging, input preparation, simulation (IDA equilibration and transient) |
| Brain · ExaBrain | Input preparation, simulation |
| Lungs · 4C and ExaDG | Data acquisition and staging, input preparation, pilot simulation and checks, simulation, post-processing, alveolar input preparation, alveolar simulation |

Files passed between subgroups appear at the organ level. File nodes contained
within a subgroup follow the stage that produces them.

## Systemic circulation · ADAVN

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 2 | Prepare ADAVN inputs | Verify the vascular grid and connections, extract MOX inflow and write the MetricFlowX parameters. Python on `compute`. | 3 | 6, 7 |
| 4 | MetricFlowX · ADAVN circulation | Solve the arterial and venous network with the Trilinos build of MetricFlowX. `compute`, 8 MPI ranks. | 6 | 8, 9 |
| 5 | Collect ADAVN results | Package the input metadata and locations of circulation outputs. Python on `compute`. | 7, 8, 9 | 33 |
| 6 | `adavn.prm` | Solver parameters with the staged grid, connections and inflow paths. | 2 | 4 |
| 7 | `adavn-inputs.json` | Selection, source traces and paths to the mesh and vessel mapping. | 2 | 5 |
| 8 | `output/terminals.csv` | Time series at ADAVN terminals. | 4 | 5 |
| 9 | `output/adavn_full.pvd` | Collection of the vascular solution over time. | 4 | 5 |

## Liver · IRCAD11

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 10 | Extract hepatic flow and IVC pressure | Extract hepatic artery inflow and inferior vena cava pressure from ADAVN. Python on `compute`. | 33 | 13–15 |
| 11 | Stage the IRCAD11 mesh and network | Verify and stage the liver tissue mesh and archived vascular network. Python on `compute`. | Campaign mesh and checksums | 16 |
| 12 | Configure the small IRCAD11 model | Generate the equilibration and transient parameter files for the staged model. Python on `compute`. | 13–16 | 19, 21 |
| 13 | `liver-profile.json` | Case metadata used to select the liver parameter template. | 10 | 12 |
| 14 | `inlet_ha.csv` | Hepatic artery inflow trace. | 10 | 12 |
| 15 | `ivc_pressure.csv` | Inferior vena cava pressure trace. | 10 | 12 |
| 16 | `liver-grid.sha256` | Mesh and vascular network manifest. Its directory anchors the staged inputs. | 11 | 12 |
| 17 | Equilibrate IRCAD11 and save the IDA state | Generate the checkpoint for the transient solver at the same MPI rank count. `compute`, 16 ranks. | 19 | 20 |
| 18 | ImmersX · IRCAD11 liver | Start from the saved IDA state and integrate the coupled liver model. `compute`, 16 MPI ranks. | 20, 21 | 22, 23 |
| 19 | `liver-startup.prm` | Parameter file for equilibration and checkpoint creation. | 12 | 17 |
| 20 | `initial-state-ready.txt` | Completion receipt for the restart state. | 17 | 18 |
| 21 | `liver.prm` | Parameter file for the liver transient. | 12 | 18 |
| 22 | `flow/flow.pvd` | Liver flow solution collection. | 18 | Result |
| 23 | `solid/solid.pvd` | Liver solid solution collection. | 18 | Result |

## Brain · ExaBrain

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 24 | Extract vessel 2958 and generate the brain mesh | Extract the vessel forcing and build the reference annulus. Python on `compute`. | 33 | 26–30 |
| 25 | ExaBrain · poroviscoelastic brain | Solve the poroviscoelastic response to the selected vessel history. `compute`, 12 MPI ranks. | 26–30 | 31 |
| 26 | `brain.prm` | ExaBrain parameter file. | 24 | 25 |
| 27 | `annulus.inp` | Reference annulus mesh. | 24 | 25 |
| 28 | `forcing.csv` | Vessel forcing for the selected beat. | 24 | 25 |
| 29 | `reference_radius.csv` | Reference vessel radius data. | 24 | 25 |
| 30 | `forcing.csv.selection` | Receipt for the forcing selection. | 24 | 25 |
| 31 | `output/solution.pvd` | Brain solution collection. | 25 | Result |

## Lungs · 4C and ExaDG

### Lung preparation and 4C

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 32 | Transfer ADAVN results to the lung worker | Copy the ADAVN result manifest from `compute` to `pulmonary`. | 33 | 78 |
| 34 | Download and verify the four Lung3D NIfTI masks | Check and stage the permanent segmentation inputs. Python on `pulmonary`, reused when verified. | Lung3D archive | 36–39 |
| 35 | Verify the Lung3D mesh and lobe mask | Check the large lung mesh and stage its lobe mask. Python on `pulmonary`. | Campaign mesh, 36 | 79, 80 |
| 36 | `lobe.nii.gz` | Downloaded lobe segmentation mask. | 34 | 35 |
| 37 | `airway.nii.gz` | Downloaded airway segmentation mask. | 34 | Staged dataset |
| 38 | `artery.nii.gz` | Downloaded arterial segmentation mask. | 34 | Staged dataset |
| 39 | `vein.nii.gz` | Downloaded venous segmentation mask. | 34 | Staged dataset |
| 40 | Prepare cardiopulmonary forcing and pilot input | Derive the pulmonary boundary pressures and build the pilot deck. Python on `pulmonary`. | 78, 79 | 42, 43 |
| 41 | 4C · deformable lung (pilot) | Advance the deformable lung model to 0.20 s. `pulmonary`, 8 MPI ranks. | 42 | 45 |
| 42 | `lung.4C.yaml` | Pilot solver deck. | 40 | 41 |
| 43 | `boundary_pressures.csv` | Boundary-pressure series used in the pilot. | 40 | Result |
| 44 | Validate the 0.20 s pilot run | Check mesh motion, blood fraction and deformation. Completion unlocks the full 4C run. Python on `pulmonary`. | 45, 79, 80 | 46, completion → 48 |
| 45 | `lung-structure.pvd` | Pilot structural solution collection. | 41 | 44 |
| 46 | `pilot-accepted.json` | Receipt from the pilot checks. | 44 | Result |
| 47 | Prepare cardiopulmonary forcing and full input | Generate the full 4C deck and its boundary pressures. Python on `pulmonary`. | 78, 79 | 49, 50 |
| 48 | 4C · deformable lung (full) | Advance the full deformable lung and transport model after pilot acceptance. `pulmonary`, 8 MPI ranks. | 44 completion, 49 | 52, 76, 77 |
| 49 | `lung.4C.yaml` | Full solver deck. | 47 | 48 |
| 50 | `boundary_pressures.csv` | Boundary-pressure series for the full run. | 47 | Result |
| 51 | Recover deformation gradients and gas balances | Reconstruct the local deformation history and compute the gas balances. Python on `pulmonary`. | 52, 78–80 | 53, 74, 75 |
| 52 | `lung-structure.pvd` | Full structural solution collection. | 48 | 51 |
| 53 | `gas_balance.csv` | Time series of the lung gas balance. | 51 | Result |
| 74 | `local_F_all_times.csv` | Nine deformation-gradient components over time for the selected sites. | 51 | 54, 64 |
| 75 | `selection.json` | Lobe sampling and selection metadata for the alveolar inputs. | 51 | 54, 64 |
| 76 | `lung-scatra.pvd` | Full scalar transport solution collection. | 48 | Result |
| 77 | `lung-porofluid.pvd` | Full porous-fluid solution collection. | 48 | Result |
| 78 | `adavn-results.json` | ADAVN result manifest at the lung worker. | 32 | 40, 47, 51, 54, 64 |
| 79 | `large.json` | Verified large-mesh input definition. | 35 | 40, 44, 47, 51 |
| 80 | `lobe.nii.gz` | Staged lobe mask for validation and deformation sampling. | 35 | 44, 51 |

### Alveolar replay

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 54 | Transfer F(t) and generate a cell for lobe 4 | Map the lobe 4 deformation history to an alveolar cell. Python on `pulmonary`. | 74, 75, 78 | 57, 60, 62 |
| 55 | ExaDG · alveolus (lobe 4) | Replay lobe 4 deformation in the alveolar model. `alveolar`, 2 MPI ranks. | 58, 61 | 63 |
| 56 | Transfer input.json | Ship the lobe 4 solver JSON from `pulmonary` to `alveolar`. | 57 | 58 |
| 57 | `input.json` | Lobe 4 solver JSON at the lung worker. | 54 | 56 |
| 58 | `input.json` | Lobe 4 solver JSON at the alveolar worker. | 56 | 55 |
| 59 | Transfer cell.msh | Ship the lobe 4 cell mesh from `pulmonary` to `alveolar`. | 60 | 61 |
| 60 | `cell.msh` | Lobe 4 cell mesh at the lung worker. | 54 | 59 |
| 61 | `cell.msh` | Lobe 4 cell mesh at the alveolar worker. | 59 | 55 |
| 62 | `transfer.json` | Lobe 4 deformation-transfer provenance. | 54 | Result |
| 63 | `output/cell_macroscopic_quantities.txt` | Lobe 4 macroscopic quantities from ExaDG. | 55 | Result |
| 64 | Transfer F(t) and generate a cell for lobe 5 | Map the lobe 5 deformation history to an alveolar cell. Python on `pulmonary`. | 74, 75, 78 | 67, 70, 72 |
| 65 | ExaDG · alveolus (lobe 5) | Replay lobe 5 deformation in the alveolar model. `alveolar`, 2 MPI ranks. | 68, 71 | 73 |
| 66 | Transfer input.json | Ship the lobe 5 solver JSON from `pulmonary` to `alveolar`. | 67 | 68 |
| 67 | `input.json` | Lobe 5 solver JSON at the lung worker. | 64 | 66 |
| 68 | `input.json` | Lobe 5 solver JSON at the alveolar worker. | 66 | 65 |
| 69 | Transfer cell.msh | Ship the lobe 5 cell mesh from `pulmonary` to `alveolar`. | 70 | 71 |
| 70 | `cell.msh` | Lobe 5 cell mesh at the lung worker. | 64 | 69 |
| 71 | `cell.msh` | Lobe 5 cell mesh at the alveolar worker. | 69 | 65 |
| 72 | `transfer.json` | Lobe 5 deformation-transfer provenance. | 64 | Result |
| 73 | `output/cell_macroscopic_quantities.txt` | Lobe 5 macroscopic quantities from ExaDG. | 65 | Result |
