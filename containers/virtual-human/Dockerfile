# syntax=docker/dockerfile:1
ARG EXECUTION_IMAGE=ghcr.io/dealii-x/dealii-x:main
ARG PLATFORM_IMAGE=ghcr.io/dealii-x/dealii-x/dealiix-platform:platform-pr277-8d982c0-compatible
ARG PLATFORM_REV=992fb8fc386d959316fe5efb9f4441a475b80b5b
ARG PLATFORM_UI_REV=04c3f78f5a4be2eb70619830962d0a1eff5065b8

FROM ${EXECUTION_IMAGE} AS execution
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3 \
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

FROM ${PLATFORM_IMAGE} AS platform
ARG PLATFORM_REV
ARG PLATFORM_UI_REV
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

# The base provides Electron/noVNC. Build the editor that supports the saved
# workflow's instance file ports and shared output groups.
RUN curl -fsSL --retry 3 "https://codeload.github.com/2listic/coral/tar.gz/${PLATFORM_UI_REV}" -o /tmp/platform-ui.tar.gz \
    && platform_ui_root="dealiiX-platform-${PLATFORM_UI_REV}" \
    && tar -xzf /tmp/platform-ui.tar.gz -C /opt/dealiix-platform --strip-components=1 \
        "$platform_ui_root/package.json" "$platform_ui_root/package-lock.json" "$platform_ui_root/index.html" \
        "$platform_ui_root/electron" "$platform_ui_root/src" "$platform_ui_root/protocol" \
        "$platform_ui_root/schemas" "$platform_ui_root/public" "$platform_ui_root/docker" \
        "$platform_ui_root/tsconfig.json" "$platform_ui_root/tsconfig.electron.json" \
        "$platform_ui_root/tsconfig.electron.preload.json" "$platform_ui_root/vite.config.js" \
        "$platform_ui_root/svelte.config.js" \
    && rm /tmp/platform-ui.tar.gz \
    && cd /opt/dealiix-platform \
    && npm ci --no-audit --no-fund \
    && npm run build
