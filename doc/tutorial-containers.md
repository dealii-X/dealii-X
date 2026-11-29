# Run the dealii-X tutorial stack

From the root of the dealii-X repository, initialize the local work directory
and SSH key, pull the images, and start the stack:

```sh
./scripts/tutorial-init.sh
docker compose pull
docker compose up -d --no-build
```

Open the platform through noVNC at <http://localhost:6080> and Coral Visualizer
at <http://localhost:8008>. The shared work directory on the host is
`.dealiix-tutorial/shared-data`. The platform uses examples copied from the same
ImmersX image that runs the backend, so those examples follow the selected
ImmersX tag. Stop the stack with `docker compose down`.

## Development and release tags

The development Compose uses `main` for ImmersX, the dealii-X execution
service, Coral Visualizer, and Platform. The execution service builds from
the published ImmersX `main` image, which supplies Coral, MetricFlowX, and the
ImmersX plugins.

For a stable deployment, check out the dealii-X release tag and download
`compose.release.json` from the `dealii-x-compose-<tag>` artifact of that
tag's **Tutorial Compose** workflow. Put it in the repository root and run:

```sh
./scripts/tutorial-init.sh
docker compose -f compose.release.json pull
docker compose -f compose.release.json up -d
```

The release Compose uses the published execution image and records the
explicit dependency versions and digests selected when it was built.
Use the same `-f compose.release.json` option to stop the release stack.

For local development with a different ImmersX base, set `IMMERSX_TAG` to
the desired tag and `DEALIIX_TAG=local`, then run
`docker compose build --pull coral-ssh-slurm` followed by
`docker compose up -d`. Keep these variables set for both commands.

Configure the local ports with `CORAL_SSH_PORT`, `VISUALIZER_PORT`, or
`PLATFORM_PORT`. The defaults are 2222, 8008, and 6080, bound to loopback.

## Optional ExaBrain installation

With a public AMD64 and ARM64 ExaBrain image, build a local execution image as follows:

```sh
export EXABRAIN_IMAGE='ghcr.io/brainiacs-group/exabrain:main'
export DEALIIX_EXECUTION_TARGET=execution-with-exabrain DEALIIX_TAG=local-exabrain
docker compose build --pull coral-ssh-slurm
docker compose up -d
```

ExaBrain's Release and Debug programs are available on the remote execution
service as `/opt/exabrain/bin/nonlinear-poro-viscoelasticity` and
`/opt/exabrain/bin/nonlinear-poro-viscoelasticity_debug`. The execution image adds
that directory to `PATH`. Use an ExaBrain image built against the same deal.II and
MPI image as the selected ImmersX/Coral stack.

On GitHub, **Tutorial Compose** accepts a public, multi-architecture
`exabrain_image` reference in `ghcr.io/owner/image:tag@sha256:digest` form.
A dispatch with this input builds and tests the execution image without pushing
it. The smoke test runs both installed configurations. After the canonical
`ghcr.io/brainiacs-group/exabrain` package publishes public development and
stable images, set the repository Actions variable
`EXABRAIN_CONTAINER_ENABLED=true` to include ExaBrain in development and release
execution builds. The workflow resolves `main` for development and the highest
stable tag for releases, pins its digest, and records the image in the
`org.dealii-x.exabrain-image` execution image label.

## Platform settings

If the platform image has no configured remote target, use these settings:

| Setting | Value |
| --- | --- |
| Host and port | `coral-ssh-slurm`, `22` |
| Username and SSH key | `root`, `/run/tutorial-ssh/id_ed25519` |
| Coral command | `/usr/local/bin/coral-release` |
| 2D plugin | `/opt/dealiix/immersx/Release/lib/immersx/coral/libcoral_backend_immersx_2.so` |
| Work directory | `/app/shared-data` |
| MPI launcher | `srun` |
| Visualizer URL | `http://coral-visualizer:8080` |

Run **Validate & Sync**, then open an example from
`/opt/dealiix/immersx/coral/examples`. VTK output in the shared work directory
is visible to Coral Visualizer under `/deploy/data`.

The Platform publication and end-to-end checks are tracked in
[Platform #259](https://github.com/2listic/dealiiX-platform/issues/259).
Native ARM64 Visualizer publication is tracked in
[Visualizer #47](https://github.com/2listic/coral-visualizer/issues/47).
Select image tags available for your host architecture.

## Published execution service

The dealii-X workflow tests SSH and Slurm on AMD64 and ARM64 before
publishing `ghcr.io/dealii-x/dealii-x:main`. A stable Git tag on `main`
resolves the highest stable published version of each direct dependency,
then builds and tests the execution image using that ImmersX release. Each
dependency must provide an index for both architectures. The workflow publishes
the explicit dealii-X version, and `latest` follows the highest published
stable release. The execution image labels record the dependency references so
the Compose file can also be regenerated using
`scripts/render_release_compose.sh <immersx> <visualizer> <platform> <execution>`.

## Build a custom stack from Git revisions

In GitHub, open **Actions → Special Docker images → Run workflow**. Select
`main` as the workflow branch, enter an image tag such as `solver-demo`,
and set the five dependency inputs. Each accepts a branch name, commit SHA,
or Git tag. The defaults are `main` for Coral, MetricFlowX, Platform and
Coral Visualizer, and `master` for ImmersX. Fill the optional `exabrain_ref`
field to include a branch, commit SHA, tag, or vetted pull request ref such
as `refs/pull/NUMBER/head` from `BRAINIACS-Group/ExaBrain`. The selected revision
must contain the ExaBrain Dockerfile. If no public ExaBrain image is already
reusable, the special workflow builds from that source and publishes its own
`/exabrain` package.

The workflow resolves the selected inputs to commit SHAs once for both
architectures. It builds Coral and MetricFlowX from the selected sources
and passes their images to the ImmersX build. Choose mutually compatible
revisions with the Dockerfiles used by the tutorial stack. In particular,
the ImmersX Dockerfile must accept `CORAL_IMAGE` and `METRIC_FLOW_X_IMAGE`.
The build uses the deal.II SDK and submodule pins declared by the selected
revisions. Before starting either native runner, the workflow checks GHCR
for images that match the requested commits on both architectures. It also
checks the SDK image digests for ImmersX and the ImmersX digest, optional
ExaBrain digest, and build directory for the execution image. A Platform or
Visualizer change can therefore reuse the execution image. The generated Compose file records the
selected UI images for the run.

The run publishes AMD64 and ARM64 under the same requested tag on
`ghcr.io/dealii-x/dealii-x` and on its `/coral`, `/metric-flow-x`,
`/immersx`, `/dealiix-platform` and `/coral-visualizer` packages. If
`exabrain_ref` is selected, it also publishes a digest-pinned `/exabrain` image
and adds the installation to the execution image.
The tags `main`, `latest`, stable release tags such as `v1.2.3`, and
the `run-`, `manual-run-` and `inputs-` prefixes are reserved. The run summary
lists the resolved commits, which images were reused or built, and the
published image digests.

Download `compose.special.json` from the `dealii-x-compose-<tag>` run artifact
and put it in the dealii-X repository root. Newly created GHCR packages are
private by default. If needed, sign in to GHCR with an account that can pull
the packages, then start the stack using its digest-pinned Compose file.

```sh
./scripts/tutorial-init.sh
docker compose -f compose.special.json pull
docker compose -f compose.special.json up -d
```
