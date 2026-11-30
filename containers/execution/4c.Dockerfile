# syntax=docker/dockerfile:1.7
ARG EXECUTION_IMAGE=ghcr.io/dealii-x/dealii-x:main
ARG FOURC_IMAGE=ghcr.io/dealii-x/dealii-x/4c:main

FROM ${FOURC_IMAGE} AS fourc
FROM ${EXECUTION_IMAGE} AS execution
USER root
COPY --from=fourc /opt/4c/ /opt/4c/
RUN /opt/4c/share/dealiix/install-runtime.sh && 4C --help >/dev/null
