# syntax=docker/dockerfile:1
ARG EXECUTION_IMAGE=ghcr.io/dealii-x/dealii-x:main
ARG PLATFORM_IMAGE=ghcr.io/dealii-x/dealii-x/dealiix-platform:platform-pr277-8d982c0-compatible
ARG PLATFORM_REV=bf21c82194c139cba64b5e2fdd83dfd58481c290
ARG PLATFORM_UI_REV=bf21c82194c139cba64b5e2fdd83dfd58481c290

FROM ${EXECUTION_IMAGE} AS execution
USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-meshio python3-numpy python3-yaml \
    && rm -rf /var/lib/apt/lists/*
COPY --chmod=755 register-host-key.sh /usr/local/bin/register-host-key
COPY --chmod=755 execution.sh /usr/local/bin/vh-execution
ENTRYPOINT ["/usr/local/bin/vh-execution"]

FROM execution AS brain-coral-execution
RUN test -x /usr/local/bin/coral-cpp-release || ln -s coral-release /usr/local/bin/coral-cpp-release
ARG BUILD_JOBS=2
COPY brain-coral /src/brain-coral
# The build context contains the exact checked native driver and app headers.
RUN --mount=type=bind,from=brain-native-source,target=/native-immersx,ro \
    cmake -S /src/brain-coral -B /build/brain-coral -G Ninja \
      -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/virtual-human-brain \
      -DCMAKE_PREFIX_PATH="/opt/immersx;/opt/metric-flow-x;/opt/metricflowx;/opt/dealiix/coral/Release" \
      -DIMMERSX_ELASTODYNAMICS_SOURCE=/native-immersx/app.cc \
    && cmake --build /build/brain-coral --parallel "${BUILD_JOBS}" \
    && cmake --install /build/brain-coral \
    && /usr/local/bin/coral-cpp-release -p /opt/virtual-human-brain/lib/libvirtual_human_brain_coral.so \
      register --registry-path /tmp/brain-coral-registry.json \
    && python3 -c 'import json; d=json.load(open("/tmp/brain-coral-registry.json")); assert "ImmersX::BrainMetricFlowXElastodynamics::run" in d' \
    && rm -rf /build/brain-coral /tmp/brain-coral-registry.json

FROM ${PLATFORM_IMAGE} AS backend
ARG PLATFORM_REV
USER root
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl openssh-client python3-venv \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL --retry 3 "https://codeload.github.com/2listic/coral/tar.gz/${PLATFORM_REV}" -o /tmp/platform.tar.gz \
    && mkdir -p /opt/workflow-service \
    && tar -xzf /tmp/platform.tar.gz -C /opt/workflow-service --strip-components=1 --wildcards --exclude='*/tools/orchestrator/examples' \
        '*/tools/orchestrator/*' '*/schemas/*' \
    && rm /tmp/platform.tar.gz \
    && python3 -m venv /opt/workflow-service/venv \
    && /opt/workflow-service/venv/bin/pip install --no-cache-dir -r /opt/workflow-service/tools/orchestrator/requirements.txt
ENV PATH="/opt/workflow-service/venv/bin:${PATH}"

FROM backend AS platform
ARG PLATFORM_UI_REV
# The base provides Electron/noVNC. Build the complete pinned application,
# including its build-time tools.
RUN curl -fsSL --retry 3 "https://codeload.github.com/2listic/coral/tar.gz/${PLATFORM_UI_REV}" -o /tmp/platform-ui.tar.gz \
    && rm -rf /opt/dealiix-platform \
    && mkdir -p /opt/dealiix-platform \
    && tar -xzf /tmp/platform-ui.tar.gz -C /opt/dealiix-platform --strip-components=1 \
    && rm /tmp/platform-ui.tar.gz \
    && cd /opt/dealiix-platform \
    && npm ci --no-audit --no-fund \
    && npm run build
