# syntax=docker/dockerfile:1
ARG EXECUTION_IMAGE=ghcr.io/dealii-x/dealii-x:main
ARG PLATFORM_IMAGE=ghcr.io/dealii-x/dealii-x/dealiix-platform:platform-pr277-8d982c0-compatible
ARG EXADG_BASE=dealii/dealii:v9.8.0-resolute
ARG LIFEX_BASE=dealii/dealii:v9.7.1-noble
ARG FOURC_IMAGE=dealiix/4c:85375f4
ARG PLATFORM_REV=11931e0580ab7e604e1ad48c9894a986be0717ac

FROM debian:bookworm-slim AS sources
ARG PULMONARY_REV=367af349c26fce049dee8ff814f0df816ecf93a1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && mkdir -p /src/lung \
    && curl -fsSL --retry 3 "https://codeload.github.com/dealii-X/dealii-X/tar.gz/${PULMONARY_REV}" -o /tmp/lung.tgz \
    && tar -xzf /tmp/lung.tgz --strip-components=1 -C /src/lung --wildcards '*/integration/*' \
    && rm /tmp/lung.tgz

FROM ${EXECUTION_IMAGE} AS metricflowx-v3
ARG METRICFLOWX_REV=187e6205a7c3365aea06457b3c99b772e5134bd8
ARG BUILD_JOBS=3
USER root
RUN git init /src/metricflowx \
    && git -C /src/metricflowx fetch --depth 1 https://github.com/luca-heltai/metric-flow-x.git "${METRICFLOWX_REV}" \
    && git -C /src/metricflowx checkout --detach FETCH_HEAD \
    && cmake -S /src/metricflowx -B /build/metricflowx -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DMETRIC_FLOW_X_BACKEND=Trilinos -DCMAKE_INSTALL_PREFIX=/opt/metricflowx-v3 \
    && cmake --build /build/metricflowx --parallel "${BUILD_JOBS}" --target blood_flow \
    && cmake --install /build/metricflowx \
    && rm -rf /build/metricflowx
LABEL org.opencontainers.image.source="https://github.com/luca-heltai/metric-flow-x" \
      org.opencontainers.image.revision=${METRICFLOWX_REV}
ENTRYPOINT ["/opt/metricflowx-v3/bin/blood_flow"]

FROM ${EXECUTION_IMAGE} AS execution
USER root
COPY --from=metricflowx-v3 /opt/metricflowx-v3 /opt/metricflowx-v3
COPY --from=metricflowx-v3 /src/metricflowx/tutorials/04_adan56/network.vtk /opt/vh-sources/adan56/network.vtk
COPY --from=sources /src/lung /opt/vh-sources/lung
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl python3-numpy python3-scipy python3-vtk9 python3-yaml \
        python3-nibabel python3-meshio unzip \
    && rm -rf /var/lib/apt/lists/*
COPY --chmod=755 register-host-key.sh /usr/local/bin/register-host-key
COPY --chmod=755 execution.sh /usr/local/bin/vh-execution
ENTRYPOINT ["/usr/local/bin/vh-execution"]

FROM ${PLATFORM_IMAGE} AS platform
ARG PLATFORM_REV
USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl openssh-client python3-venv \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL --retry 3 "https://codeload.github.com/2listic/dealiiX-platform/tar.gz/${PLATFORM_REV}" -o /tmp/platform.tar.gz \
    && mkdir -p /opt/workflow-service \
    && tar -xzf /tmp/platform.tar.gz -C /opt/workflow-service --strip-components=1 --wildcards --exclude='*/tools/orchestrator/examples' \
        '*/tools/orchestrator/*' '*/schemas/*' \
    && rm /tmp/platform.tar.gz \
    && python3 -m venv /opt/workflow-service/venv \
    && /opt/workflow-service/venv/bin/pip install --no-cache-dir -r /opt/workflow-service/tools/orchestrator/requirements.txt
ENV PATH="/opt/workflow-service/venv/bin:${PATH}"

FROM ${EXADG_BASE} AS exadg-build
ARG EXADG_REV=dcbfa9680ec7c3f53a779c5a232a7ff01c19a2f9
ARG BUILD_JOBS=6
USER root
WORKDIR /opt/exadg
COPY exadg-sse-floor.patch /tmp/exadg-sse-floor.patch
RUN git init source \
    && git -C source fetch --depth 1 https://github.com/temuer/exadg.git "${EXADG_REV}" \
    && git -C source checkout --detach FETCH_HEAD \
    && git -C source apply /tmp/exadg-sse-floor.patch \
    && cmake -S source -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DPICKUP_TESTS=OFF \
    && cmake --build build --parallel "${BUILD_JOBS}" --target structure_alveolar_hex \
    && install -D build/applications/structure/alveolar_hex/solver /output/bin/alveolar_hex \
    && install -D build/libexadg.so /output/lib/libexadg.so

FROM ${EXADG_BASE} AS exadg
ARG EXADG_REV=dcbfa9680ec7c3f53a779c5a232a7ff01c19a2f9
USER root
COPY --from=exadg-build /output /opt/exadg
RUN printf '%s\n' /opt/exadg/lib > /etc/ld.so.conf.d/exadg.conf \
    && ldconfig \
    && ldd /opt/exadg/bin/alveolar_hex > /tmp/exadg-loader.txt \
    && ! grep -F 'not found' /tmp/exadg-loader.txt \
    && rm /tmp/exadg-loader.txt
LABEL org.opencontainers.image.source="https://github.com/temuer/exadg" \
      org.opencontainers.image.revision=${EXADG_REV}
ENTRYPOINT ["/opt/exadg/bin/alveolar_hex"]

FROM ${LIFEX_BASE} AS lifex
ARG LIFEX_REV=98118ff3e13b35c20cba094580f2970d4d9ec1d9
ARG BUILD_JOBS=4
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libvtk9-dev qtbase5-dev libqt5opengl5-dev \
        libboost-filesystem-dev libboost-iostreams-dev libboost-serialization-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/lifex
RUN git init source \
    && git -C source fetch --depth 1 https://gitlab.com/lifex/lifex-public.git "${LIFEX_REV}" \
    && git -C source checkout --detach FETCH_HEAD \
    && cmake -S source -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DHDF5_PREFER_PARALLEL=ON \
    && cmake --build build --parallel "${BUILD_JOBS}"
LABEL org.opencontainers.image.source="https://gitlab.com/lifex/lifex-public" \
      org.opencontainers.image.revision=${LIFEX_REV}
ENV PATH="/opt/lifex/build/apps/fluid_dynamics:/opt/lifex/build/apps/mesh:/opt/lifex/build/apps/shortest_path:/opt/lifex/build/apps/vtk_preprocess:${PATH}"

FROM ${FOURC_IMAGE} AS pulmonary-worker
USER root
COPY --from=sources /src/lung /opt/vh-sources/lung
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl openssh-server python3 python3-numpy python3-scipy python3-nibabel python3-yaml \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /etc/ssh/ssh_host_*
COPY --chmod=755 register-host-key.sh /usr/local/bin/register-host-key
COPY --chmod=755 ssh-worker.sh /usr/local/bin/ssh-worker
ENTRYPOINT ["/usr/local/bin/ssh-worker"]
CMD []

FROM exadg AS alveolar-worker
USER root
RUN apt-get update && apt-get install -y --no-install-recommends openssh-server python3 \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /etc/ssh/ssh_host_*
COPY --chmod=755 register-host-key.sh /usr/local/bin/register-host-key
COPY --chmod=755 ssh-worker.sh /usr/local/bin/ssh-worker
ENTRYPOINT ["/usr/local/bin/ssh-worker"]
CMD []
