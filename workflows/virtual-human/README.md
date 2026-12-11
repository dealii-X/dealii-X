# Virtual Human · Z-Anatomy

The Platform workflow uses the same detailed Z-Anatomy systemic fit, signed MOX inputs and native organ archives as the scientific campaign. Choose one MOX pressure profile to trace it through every organ. The detailed arterial and caval histories drive the liver and both brain models. The bilateral 4C lung uses the independent pulmonary circuit from the same MOX history. [Scientific tracking and calibration](https://github.com/dealii-X/dealii-X/issues/16).

## Launch

The default archive is `~/dealii-X/virtual-human/detailed-campaign`. Set `VH_PAPER_ROOT` to a verified copy on another host. Prepare the graph and mounts, or start the desktop and visualizer:

```sh
./workflows/virtual-human/start.sh --prepare-only
./workflows/virtual-human/start.sh
./workflows/virtual-human/start-electron.sh /path/to/compatible/dealiiX-platform
```

In the desktop, choose **Import / Export → Import Graph** and open `virtual-human.network.json` in the generated shared-data directory printed by the launcher. Default host ports are 6081 (desktop), 8009 (visualizer) and 2223 (SSH). Native files are read-only mounts shared by the execution host and visualizer. The workflow publishes small PVD indexes and receipts rather than duplicating the partitioned fields. Follow the [node inventory](NODES.md) to inspect the data. A missing, incomplete or mismatched native case produces a stage error. Each case must carry the detailed parent PVD checksum, and tissue time endpoints are checked before exposing a series.

## Whole-brain CORAL run

The default `archived` choice exposes the existing result. Choose `run with CORAL` in **Whole-brain execution** to prepare the same regional ImmersX deck and execute the coupled MetricFlowX elastodynamics application body through a native CORAL graph. The graph constructs `ImmersX::BrainMetricFlowXElastodynamics` from the generated PRM and calls its `run` operation. CORAL initializes MPI once. The result is a separate execution record of the same model with the selected inputs.

Set `VH_BRAIN_APP_DIR` to `$VH_PAPER_ROOT/inputs/brain-coral-source` to request the optional plugin build when starting the stack. The source directory contains the archived coupled application, app headers and source receipts. The execution image must have ABI-compatible ImmersX, MetricFlowX and CORAL SDKs. The build reuses the native app body from the verified `app.cc` and checks registration before installing the worker. On a campus host, build the module with `containers/virtual-human/brain-coral/CMakeLists.txt` against the matching SDK or use the accompanying GPU03 reproduction receipt. The launcher accepts `VH_CORAL_EXECUTABLE` and `VH_BRAIN_CORAL_PLUGIN` for a native worker.

The coupled brain solve needs an HPC-class worker and the exact CCO archive under `inputs/brain-immersx/network`. Keep the archived mode for a local interactive review.

## Validation

```sh
workflows/virtual-human/compose.sh exec -T dealiix-platform \
  /opt/virtual-human/workflow-service.sh \
  --configuration /app/shared-data/virtual-human/backend.config.json \
  validate /app/shared-data/virtual-human/virtual-human.network.json
```

For the graphical authoring smoke, set `DEALIIX_FRONTEND` to the compatible frontend and run `node workflows/virtual-human/frontend-authoring-e2e.cjs` after launching the backend.
