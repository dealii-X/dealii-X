# syntax=docker/dockerfile:1.7
ARG NOBLE=ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b

FROM ${NOBLE} AS build
ARG TARGETARCH
ARG NPROCS=4
ENV CMAKE_C_COMPILER_LAUNCHER=ccache \
    CMAKE_CXX_COMPILER_LAUNCHER=ccache \
    CMAKE_Fortran_COMPILER_LAUNCHER=ccache \
    CCACHE_DIR=/ccache \
    CCACHE_BASEDIR=/build \
    CCACHE_NOHASHDIR=true \
    CXXFLAGS="-ffile-prefix-map=/build=/4c/build" \
    CFLAGS="-ffile-prefix-map=/build=/4c/build"

RUN apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        build-essential ca-certificates ccache curl gfortran git ninja-build wget \
        libblas-dev libboost-all-dev libcln-dev libhdf5-openmpi-dev liblapack-dev \
        libmetis-dev libmumps-dev libnetcdf-dev libopenmpi-dev libparmetis-dev \
        libscalapack-openmpi-dev libsuitesparse-dev libvtk9-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# Noble's system CMake predates the minimum required by this 4C revision.
RUN case "$TARGETARCH" in \
        amd64) cmake_arch=x86_64; checksum=f747d9b23e1a252a8beafb4ed2bc2ddf78cff7f04a8e4de19f4ff88e9b51dc9d ;; \
        arm64) cmake_arch=aarch64; checksum=da7dead2c92c1747b40d506d7f7d68590f5bab175316d2e7af73e48a2e417e48 ;; \
        *) exit 1 ;; \
    esac \
    && curl -fsSL --retry 3 "https://github.com/Kitware/CMake/releases/download/v3.30.5/cmake-3.30.5-linux-$cmake_arch.tar.gz" -o /tmp/cmake.tar.gz \
    && echo "$checksum  /tmp/cmake.tar.gz" | sha256sum -c \
    && tar -xf /tmp/cmake.tar.gz --strip-components=1 -C /usr/local \
    && rm /tmp/cmake.tar.gz

WORKDIR /build
COPY REVISION /build/REVISION
RUN git init source \
    && git -C source fetch --depth 1 https://github.com/4C-multiphysics/4C.git "$(cat REVISION)" \
    && git -C source checkout --detach FETCH_HEAD

# Reuse the pinned 4C dependency recipes and OpenMPI toolchain. Look up METIS
# for the native architecture and fetch only the exact Trilinos revision.
RUN --mount=type=cache,id=fourc-ccache-${TARGETARCH},target=/ccache \
    mkdir -p /opt/4c \
    && sed "s|/usr/lib/x86_64-linux-gnu/libmetis.so.5.1.0|/usr/lib/$(dpkg-architecture -qDEB_HOST_MULTIARCH)/libmetis.so|" \
        source/dependencies/current/superlu_dist/install.sh > build-superlu.sh \
    && NPROCS="$NPROCS" bash build-superlu.sh /opt/4c \
    && git init --quiet Trilinos \
    && sed 's|^git clone https://github.com/trilinos/Trilinos.git$|git -C Trilinos fetch --depth 1 https://github.com/trilinos/Trilinos.git "$VERSION"|' \
        source/dependencies/current/trilinos/install.sh > source/dependencies/current/trilinos/build-native.sh \
    && NPROCS="$NPROCS" bash source/dependencies/current/trilinos/build-native.sh /opt/4c \
    && rm source/dependencies/current/trilinos/build-native.sh

RUN --mount=type=cache,id=fourc-ccache-${TARGETARCH},target=/ccache \
    cmake -S source -B native -G Ninja \
        -DCMAKE_C_COMPILER=/usr/bin/mpicc -DCMAKE_CXX_COMPILER=/usr/bin/mpicxx \
        -DCMAKE_C_COMPILER_LAUNCHER:FILEPATH=/usr/bin/ccache \
        -DCMAKE_CXX_COMPILER_LAUNCHER:FILEPATH=/usr/bin/ccache \
        -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/4c -DCMAKE_INSTALL_LIBDIR=lib \
        -DFOUR_C_TRILINOS_ROOT=/opt/4c -DFOUR_C_WITH_VTK=ON \
        -DFOUR_C_WITH_DEAL_II=OFF -DFOUR_C_WITH_PYTHON=OFF \
        -DFOUR_C_ENABLE_METADATA_GENERATION=OFF -DFOUR_C_ENABLE_DOCUMENTATION=OFF \
        -DFOUR_C_WITH_GOOGLETEST=OFF -DFOUR_C_WITH_GOOGLE_BENCHMARK=OFF \
    && grep -Fx 'CMAKE_CXX_COMPILER_LAUNCHER:FILEPATH=/usr/bin/ccache' native/CMakeCache.txt \
    && ninja -C native -t commands 4C > native/commands.log \
    && grep -m 1 -F '/usr/bin/ccache /usr/bin/mpicxx ' native/commands.log \
    && cmake --build native --parallel "$NPROCS" --target 4C post_processor post_monitor \
    && cmake --install native \
    && ccache --show-stats \
    && install -d /runtime/bin /runtime/lib /runtime/share/dealiix \
    && cp -a /opt/4c/bin/4C native/post_processor native/post_monitor /runtime/bin/ \
    && cp -a /opt/4c/lib/*.so* /runtime/lib/ \
    && cp REVISION source/LICENSE /runtime/share/dealiix/ \
    && install -m 644 \
        source/tests/input_files/porofluid_pressure_based_elast_scatra_2D_quad4_nodetopoint_artery_airway_coupling_mono.4C.yaml \
        /runtime/share/dealiix/reference-lung.4C.yaml

FROM ${NOBLE}
COPY --from=build /runtime/ /opt/4c/
COPY --chmod=755 install-runtime.sh run-4c.sh smoke-test.sh /opt/4c/share/dealiix/
RUN /opt/4c/share/dealiix/install-runtime.sh && 4C --help >/dev/null
ENV OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
WORKDIR /work
ENTRYPOINT ["4C"]
CMD ["--help"]
