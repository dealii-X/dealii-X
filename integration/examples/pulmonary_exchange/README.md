# MOX → ADAVN → 4C pulmonary exchange

The anatomical examples use Lung3D case `lung3d_00002`. The `tiny` and
`small` grids discretize the same left lower lobe and use the same anatomical
artery, vein, and airway paths. The `large` case covers both lobes of the left
lung with a coarse tetrahedral grid. Lung3D provides the co-registered masks
under CC BY 4.0. [Dataset][lung3d] · [Data paper][lung3d-paper]

| Size | Anatomy | Tetrahedra | Mesh volume |
| --- | --- | ---: | ---: |
| `tiny` | Left lower lobe | 382 | 263.6 mL |
| `small` | Left lower lobe | 823 | 264.2 mL |
| `large` | Both left lobes | 525 | 928.3 mL |

The lobe grids share 33 airway, 35 arterial and 18 venous terminals. The
whole-left grid retains 60, 125 and 104, respectively. Centreline segments
follow the source lumen masks. Edge radii come from the local distance to
the segmented lumen boundary. Each tree has one pressure boundary near the
hilum in this case.

The geometry tool extracts and simplifies a continuous surface in the
source coordinate system, then fills it with unstructured tetrahedra. The
original whole-left mask spans 102.7 × 150.5 × 207.5 mm along the right–left,
anterior–posterior and inferior–superior axes. The corresponding mesh spans
97.9 × 149.2 × 202.1 mm and retains 96% of the segmented volume.

## Prepare the anatomical geometry

Install the [geometry dependencies](requirements-anatomy.txt). Download
`lung3d_00002_00333.zip` from [Lung3D][lung3d] and extract the four original
files for this subject. The geometry tool checks all four SHA-256 values and
the co-registered affine before building the geometry.

```bash
mkdir -p build/pulmonary/geometry
unzip -q /path/to/lung3d_00002_00333.zip \
  lung3d_00002/{lobe,airway,artery,vein}.nii.gz -d build/pulmonary
export PYTHONPATH="$PWD/integration"
for size in tiny small large; do
  python3 -m dealiix.lung3d --source build/pulmonary/lung3d_00002 \
    --size "$size" --output "build/pulmonary/geometry/$size.json"
done
```

4C reads the three-dimensional parenchyma tetrahedra and the three embedded
networks in millimetres. The airway, artery and vein retain the major
branches observable in the original masks. Each retained terminal couples
inside the tissue mesh. Every retained venous outlet receives the same MOX
pressure. The parenchyma is held fixed and the airway exhaust uses a pressure
reference on the exterior of the tissue mesh. The anatomical networks start
with the existing 4C blood or airway gas composition along their full length.
The anatomical solves use an absolute nonlinear residual tolerance of 10⁻⁵
because the default 10⁻⁸ is below the observed residual floor at the
millimetre geometry scale. The increment tolerance stays at 10⁻⁸.
4C's linear artificial diffusion stabilizes scalar transport in the anatomical
decks. It changes the spatial discretization of scalar transport and should
be considered when evaluating gas distributions under refinement. The
whole-left deck uses a provisional 4C vascular terminal pressure coupling
coefficient (`PENALTY`) of 300. With the lobe and regression coefficient
of 1,000, 4C reports a negative oxygen concentration near the first arterial
peak on the whole-left grid. The value of 300 needs calibration against
pulmonary pressure and flow measurements. See [#50][tracking].

## 2D regression

Omit `--geometry` to run the idealized 2D regression. These grids preserve
the same three small trees and the oxygen and carbon dioxide exchange laws
from the [4C regression input][4c-input].

| Case | Tissue cells | Line elements |
| --- | ---: | ---: |
| `tiny` | 25 | 9 |
| `small` | 100 | 9 |
| `medium` | 225 | 9 |

## Run from the repository root

Install the example's existing [Python requirements](../heart_circulation/requirements.txt)
and make the optional 4C executable available on `PATH`, or give its absolute
path as `--fourc`. Fetch the checksum-pinned MOX histories:

```bash
./scripts/download_assets.sh
export PYTHONPATH="$PWD/integration"
python3 -m dealiix.pulmonary_workflow \
  --assets assets --case normal_pressure --size tiny \
  --geometry build/pulmonary/geometry/tiny.json \
  --output build/pulmonary/normal-tiny --fourc 4C --ranks 3
python3 -m dealiix.pulmonary_workflow \
  --assets assets --case severe_hypertension --size tiny \
  --geometry build/pulmonary/geometry/tiny.json \
  --output build/pulmonary/severe-tiny --fourc 4C --ranks 3
```

Omit `--fourc` to generate the deck, boundary-pressure table and provenance
without launching the solver. Use a new output directory for each run.
`--duration` lets you run a shorter smoke test. A completed calculation includes
the 4C log and final VTK fields. The `provenance.json` receipt records
the actual number of coupling pairs, final time and runtime, along with
the ranges and bounds checks for the gas mass fractions in tissue and
discrete networks.

| Anatomical grid | Normotensive end time | Severe hypertension end time | MPI ranks |
| --- | ---: | ---: | ---: |
| `tiny` | 8.00 s | 11.63 s | 3 |
| `small` | 4.00 s | 3.64 s | 3 |
| `large` | 4.00 s | 3.64 s | 8 |

In these runs all coupling pairs were active and the recorded O₂ and CO₂
mass fractions stayed in [0, 1] in both the tissue and the discrete networks.
The whole-left runs saved fields every 0.04 s. The lobe runs saved their
initial and final fields.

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
exchange as numerical test quantities. The geometry can be derived from
clinical imaging, while the pressure transfer and the tissue and exchange
parameters need independent physiological calibration. See [#50][tracking].

[4c-input]: https://github.com/4C-multiphysics/4C/blob/85375f44a6016ed39516ba1d3c9f501e6ae02888/tests/input_files/porofluid_pressure_based_elast_scatra_2D_quad4_nodetopoint_artery_airway_coupling_mono.4C.yaml
[lung3d]: https://zenodo.org/records/20114109
[lung3d-paper]: https://doi.org/10.1016/j.media.2025.103916
[tracking]: https://github.com/dealii-X/dealii-X/issues/50
[adavn-paper]: https://doi.org/10.3389/fphys.2023.1162391
[adavn-supplement]: https://pmc-oa-opendata.s3.amazonaws.com/PMC10332167.1/DataSheet2.pdf
