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
Coral Visualizer, and `master` for ImmersX.

The workflow resolves the five inputs to commit SHAs once for both
architectures. It builds Coral and MetricFlowX from the selected sources
and passes their images to the ImmersX build. Choose mutually compatible
revisions with the Dockerfiles used by the tutorial stack. In particular,
the ImmersX Dockerfile must accept `CORAL_IMAGE` and `METRIC_FLOW_X_IMAGE`.
The build uses the deal.II SDK and submodule pins declared by the selected
revisions. Before starting either native runner, the workflow checks GHCR
for images that match the requested commits on both architectures. It also
checks the SDK image digests for ImmersX and the ImmersX digest and build
directory for the execution image. A Platform or Visualizer change can
therefore reuse the execution image. The generated Compose file records the
selected UI images for the run.

The run publishes AMD64 and ARM64 under the same requested tag on
`ghcr.io/dealii-x/dealii-x` and on its `/coral`, `/metric-flow-x`,
`/immersx`, `/dealiix-platform` and `/coral-visualizer` packages.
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

## Optional 4C execution image

The 4C workflow builds and tests native AMD64 and ARM64 images. The upstream
4C image publishes AMD64. The dealii-X recipe uses Ubuntu Noble OpenMPI, with
4C's own Trilinos kept under `/opt/4c`. The execution image exposes `4C`,
`post_processor`, and `post_monitor` through launchers that use those private
libraries.

Run the tutorial with the published 4C execution service after its successful
multi-architecture build.

```bash
DEALIIX_TAG=4c-main docker compose up -d
```

To build the layer locally with the published standalone 4C image, choose a
local tag and combine the Compose files.

```bash
export DEALIIX_TAG=4c-local
docker compose -f compose.yaml -f compose.4c.yaml build --builder default coral-ssh-slurm
docker compose -f compose.yaml -f compose.4c.yaml up -d
```

Set `EXECUTION_IMAGE` to a specific dealii-X execution image to choose a base,
including one that already contains ExaBrain. Set `FOURC_IMAGE` to choose the
standalone 4C image by digest.

To build from source, use
`docker buildx build --builder default --load -t dealiix-4c:local containers/4c`
and set `FOURC_IMAGE=dealiix-4c:local` for the optional Compose build. The revision
is recorded in `containers/4c/REVISION`. Both execution modes run the upstream
pulmonary exchange reference case with one and three MPI ranks in CI.
