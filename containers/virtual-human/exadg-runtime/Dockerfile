# syntax=docker/dockerfile:1
ARG EXADG_SDK_IMAGE=dealiix/virtual-human-alveolar:dcbfa96
FROM ${EXADG_SDK_IMAGE} AS sdk

USER root
COPY prune-runtime.sh /usr/local/sbin/prune-runtime
RUN /bin/bash /usr/local/sbin/prune-runtime && rm /usr/local/sbin/prune-runtime
COPY exadg.LICENSE /usr/local/share/exadg/LICENSE

FROM scratch
COPY --from=sdk / /
LABEL org.opencontainers.image.title="Virtual Human ExaDG alveolar solver" \
      org.opencontainers.image.source="https://github.com/temuer/exadg" \
      org.opencontainers.image.revision="dcbfa9680ec7c3f53a779c5a232a7ff01c19a2f9" \
      org.opencontainers.image.licenses="GPL-3.0"
ENV LD_LIBRARY_PATH=/opt/exadg/lib
ENTRYPOINT ["/opt/exadg/bin/alveolar_hex"]
