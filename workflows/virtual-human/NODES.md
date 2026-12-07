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
| 3 | Selected MOX history | `mox.json` carries the selected history to circulation and 4C. | 1 | 43, 44 |
| 15 | 4C run selection | Select `pilot` or `full run` independently of the MOX pressure profile. | User selection | Run selection → 16, 20, 21 |
| 43 | Systemic circulation · ADAN56 | Prepare and solve the arterial network. | 3 → 2 | Internal outputs 6, 7 |
| 44 | 4C · Lungs | Simulate pulmonary deformation and gas transport. | 3, 15 | 39 → ExaDG (full run) |
| 47 | ExaDG · Alveolar | Replay pulmonary deformation from the full 4C run in one selected alveolar cell. | 39 | 38 |
| 56 | CORAL · ImmersX coupled Poisson | Solve the coupled bulk and embedded 2D example with the generated bulk grid. | 58 and 61 | 62 |
| 57 | CORAL · deal.II mesh | Generate, refine and export the bulk grid using the CORAL VTK example. | Graph literals | 58 |
| 58 | Bulk mesh | Supply the deal.II grid to ImmersX and its parameter generator. | 57 | 56, 60 |
| 59 | Coupled Poisson template | Read `coupled_poisson_linked.prm` from the CORAL workdir. | External file | 60 |
| 60 | Prepare coupled Poisson parameters | Apply the gear's overrides and resolve the mesh path in the template. | 58, 59 | 61 |
| 61 | Coupled Poisson parameter file | Select the solver input name and destination. The example uses `solver.prm` in the CORAL Parameters workdir collection. | 60 | 56 |
| 62 | Coupled Poisson results | Publish the multiplier PVD with both solution collections and their VTK pieces. | 56 | Result |

## Stage subgroups

| Organ group | Subgroups |
| --- | --- |
| Systemic circulation · ADAN56 | Input preparation, simulation |
| 4C · Lungs | Data acquisition and staging, mesh and mask checks, input preparation, simulation, pilot checks, full-run post-processing |
| ExaDG · Alveolar | Alveolar input preparation, alveolar simulation |

The 4C group supplies the deformation archive through one file connection.
Within ExaDG, the lobe selector and the preparation node's element ID choose
the tetrahedron whose deformation drives the replay.

## Systemic circulation · ADAN56

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 2 | Prepare ADAN56 inputs | Stage the tutorial mesh, extract MOX inflow and write solver parameters on `compute`. | 3 | 5 |
| 4 | MetricFlowX · ADAN56 circulation | Solve the arterial network on `compute` at 8 MPI ranks. | 5 | 6, 7 |
| 5 | `adan56.prm` | Read the staged network and signed aortic inflow. | 2 | 4 |
| 6 | `output/terminals.csv` | Read pressures and flows at the inlet and outlets. | 4 | Result |
| 7 | `output/adan56.pvd` | Read vascular fields over time. | 4 | Result |

## Lungs

### Lung preparation and 4C

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 8 | Transfer MOX history to the lung worker | Stage the MOX manifest on `pulmonary`. | 3 | 40 |
| 9 | Download and verify the four Lung3D NIfTI masks | Check and stage the permanent segmentation inputs. | Lung3D archive | 11–14 |
| 10 | Verify the Lung3D mesh and lobe mask | Verify the large lung mesh and stage its lobe mask. | Campaign mesh, 11 | 41, 42 |
| 11 | `lobe.nii.gz` | Downloaded lobe segmentation mask. | 9 | 10 |
| 12 | `airway.nii.gz` | Downloaded airway segmentation mask. | 9 | Staged dataset |
| 13 | `artery.nii.gz` | Downloaded arterial segmentation mask. | 9 | Staged dataset |
| 14 | `vein.nii.gz` | Downloaded venous segmentation mask. | 9 | Staged dataset |
| 16 | Prepare the selected 4C run | Generate the pilot or full deck and the MOX boundary-pressure series. | 15, 40, 41 | 18, 19 |
| 17 | 4C · deformable lung | Solve the selected deck on `pulmonary` with eight MPI ranks. | 18 | 22–24 |
| 18 | `lung.4C.yaml` | Solver deck for the selected mode. | 16 | 17 |
| 19 | `boundary_pressures.csv` | MOX-derived boundary-pressure series. | 16 | Result |
| 20 | Validate the 0.20 s pilot run | In pilot mode, check mesh motion, blood fraction and deformation and log the result. | 15, 22, 41, 42 | Stage log |
| 21 | Recover deformation gradients and gas balances | In full-run mode, extract deformation histories and compute the gas balances. | 15, 22, 40–42 | 25, 39 |
| 22 | `lung-structure.pvd` | Structural solution collection for the selected mode. | 17 | 20 or 21 |
| 23 | `lung-scatra.pvd` | Scalar transport solution collection. | 17 | Result |
| 24 | `lung-porofluid.pvd` | Porous-fluid solution collection. | 17 | Result |
| 25 | `gas_balance.csv` | Time series of the lung gas balance. | 21 | Result |
| 39 | `alveolar-replay.zip` | Full 4C deformation history, mesh labels and site metadata. | 21 | 26 |
| 40 | `mox.json` | Selected MOX history at the lung worker. | 8 | 16, 21 |
| 41 | `large.json` | Verified large-mesh definition. | 10 | 16, 20, 21 |
| 42 | `lobe.nii.gz` | Staged lobe mask for validation and sampling. | 10 | 20, 21 |

### Alveolar replay

| ID | Node | Purpose | Input | Output |
| --- | --- | --- | --- | --- |
| 26 | Prepare the selected alveolar replay | Extract the selected tetrahedron's deformation and write the periodic cell input and mesh. Set `element_id_4C` to 0 for automatic interior selection. Python on `pulmonary`. | 39, 27 | 30, 33, 35–37 |
| 27 | Alveolar lobe | Select lobe 4 or 5 (default 5). | User selection | Lobe parameter → 26 |
| 28 | ExaDG · selected alveolus | Run one periodic alveolar cell driven by the selected deformation history. `alveolar`, 2 MPI ranks. | 31, 34 | 38 |
| 29 | Transfer input.json | Ship the solver JSON from `pulmonary` to `alveolar`. | 30 | 31 |
| 30 | `input.json` | Alveolar solver JSON at the lung worker. | 26 | 29 |
| 31 | `input.json` | Alveolar solver JSON at the alveolar worker. | 29 | 28 |
| 32 | Transfer cell.msh | Ship the cell mesh from `pulmonary` to `alveolar`. | 33 | 34 |
| 33 | `cell.msh` | Periodic cell mesh at the lung worker. | 26 | 32 |
| 34 | `cell.msh` | Periodic cell mesh at the alveolar worker. | 32 | 28 |
| 35 | `transfer.json` | Selected tetrahedron and deformation-transfer provenance. | 26 | Result |
| 36 | `selection.json` | Selected 4C element ID, reference centroid and node IDs. | 26 | Result |
| 37 | `local_F_all_times.csv` | Time history of the selected deformation gradient. | 26 | Result |
| 38 | `output/cell_macroscopic_quantities.txt` | Macroscopic quantities from ExaDG. | 28 | Result |
