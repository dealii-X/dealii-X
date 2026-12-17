# MOX heart and ADAN56 circulation

The normal and severe systemic hypertension profiles prescribe the MOX aortic-valve flow at the ADAN56 inlet. The simulations cover the supplied histories of 8 s and 11.636 s. Compare the computed inlet pressure against the MOX ascending-aortic pressure and the arterial volume-mean pressure against the MOX systemic arterial compartment. The heart and pulmonary signals are supplied reference histories.

## Prepare and launch

From the repository root, initialize the circulation submodule, build its `blood_flow` executable, then run:

```sh
./scripts/download_assets.sh
cd integration/examples/heart_circulation
python3 -m pip install -r requirements.txt
./run_cases.sh --stage prepare --executable /absolute/path/to/blood_flow
./run_cases.sh --stage run --submit
```

Preparation verifies the MOX inputs, copies the ADAN56 tutorial mesh and writes the solver parameters and checksums for each profile. The default destination is `build/integration/heart_circulation/<case>/adan56`. To select one profile, use `./run_adan56.sh --case normal_pressure` or `--case severe_hypertension`. For local execution, pass `--stage run --allow-local`. Each MPI rank uses one thread. Use `--ranks` at preparation to override the default of one rank on macOS and four on Linux.

After both runs complete, run `./run_cases.sh --stage plot`. Use `compare_mox.py --output <directory>` for last-beat comparisons and `arterial_pressure_mox.py --output <directory>` for the volume-mean pressure. These comparisons retain the source timing, signs and pressure datum.

## Calibration

`calibrate_mox.py --output <fresh-directory>` fits peripheral resistance and arterial compliance to the supplied MOX traces. It scales wall stiffness and terminal compliance and retains the characteristic-impedance scaling of proximal R1. Run `run_calibration.py --help` for the corresponding launcher. Validate conservation, periodicity and discretization separately from agreement with the calibration targets.
