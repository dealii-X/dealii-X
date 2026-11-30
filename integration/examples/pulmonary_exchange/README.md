# MOX → ADAVN → 4C pulmonary exchange

The example runs a ventilation and perfusion test on an idealized 2D
porous domain. All three grids preserve the same arterial, venous, and airway
trees and the 4C oxygen and carbon dioxide exchange laws.

| Case | Tissue cells | Line elements |
| --- | ---: | ---: |
| `tiny` | 25 | 9 |
| `small` | 100 | 9 |
| `medium` | 225 | 9 |

The geometry and materials come from the [4C regression input][4c-input]. The
geometries derived from anatomical datasets are tracked in [#50][tracking].

## Run from the repository root

Install the example's existing [Python requirements](../heart_circulation/requirements.txt)
and make the optional 4C executable available on `PATH`, or give its absolute
path as `--fourc`. Fetch the checksum-pinned MOX histories:

```bash
./scripts/download_assets.sh
export PYTHONPATH="$PWD/integration"
python3 -m dealiix.pulmonary_workflow \
  --assets assets --case normal_pressure --size tiny \
  --output build/pulmonary/normal-tiny --fourc 4C --ranks 3
python3 -m dealiix.pulmonary_workflow \
  --assets assets --case severe_hypertension --size tiny \
  --output build/pulmonary/severe-tiny --fourc 4C --ranks 3
```

Omit `--fourc` to generate the deck, boundary-pressure table and provenance
without launching the solver. Use a new output directory for each run.
`--duration` lets you run a shorter smoke test. A completed calculation includes
the 4C log, final VTK fields, and a finite-field and final-time check in
`provenance.json`.

## Inputs and boundary conditions

- The ADAVN pulmonary artery, capillary and vein compartments solve equations
  (24)–(26) with the coefficients in Supplementary Table S4. MOX `QPV` drives
  the arterial compartment and MOX `pLA` closes the venous compartment.
  The initial arterial and venous pressures come from the first MOX sample.
  The capillary pressure starts at their midpoint and initial ADAVN outflows
  are zero. [ADAVN model][adavn-paper] · [Table S4][adavn-supplement]
- 4C receives the ADAVN arterial pressure and the MOX `pVENPUL` pressure.
  The adapter converts the MOX pressure columns with 133.322 Pa/mmHg and
  writes the 4C tables in kPa at the original MOX pressure datum. The tabular
  boundary conditions preserve the signed pressure gradient.
- The airway has the original 4C pressure amplitude and a cycle of five
  heartbeats, 4 s in the normal profile and approximately 3.636 s in the
  severe systemic hypertension profile. The 4C default step is 0.01 s. It
  reaches 8 s or 11.63 s using the recorded MOX histories.

This is a one-way coupling. The target quantities for comparison are vascular
pressure, signed volumetric flow, and the O₂ and CO₂ mass fractions. Under the
mixed ADAVN and MOX boundary conditions the vascular gradient can reverse
during parts of the heartbeat. Interpret the example volumes, flow rates and
exchange as numerical regression quantities for this idealized domain.

[4c-input]: https://github.com/4C-multiphysics/4C/blob/85375f44a6016ed39516ba1d3c9f501e6ae02888/tests/input_files/porofluid_pressure_based_elast_scatra_2D_quad4_nodetopoint_artery_airway_coupling_mono.4C.yaml
[tracking]: https://github.com/dealii-X/dealii-X/issues/50
[adavn-paper]: https://doi.org/10.3389/fphys.2023.1162391
[adavn-supplement]: https://pmc-oa-opendata.s3.amazonaws.com/PMC10332167.1/DataSheet2.pdf
