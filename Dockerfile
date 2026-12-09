ARG BASE_IMAGE=fedora:45
FROM ${BASE_IMAGE} AS dependencies
ARG HOST_COMPILER=system
ENV SBE_LLVM_HOST_COMPILER=${HOST_COMPILER}

# This dependency module changes independently of compiler/model build logic.
COPY llvm-project/utils/ppe42/toolchain-environment.sh /opt/ppe42-source/utils/ppe42/toolchain-environment.sh
ENV PATH="/opt/ppe42-python/bin:/root/.cargo/bin:${PATH}" \
    VIRTUAL_ENV=/opt/ppe42-python \
    SBE_LLVM_DEPS_DIR=/opt/ppe42-mlgo
RUN /opt/ppe42-source/utils/ppe42/toolchain-environment.sh deps && dnf clean all
RUN /opt/ppe42-source/utils/ppe42/toolchain-environment.sh prepare-tensorflow

# Compiler or model preparation changes do not invalidate the TensorFlow layer.
COPY llvm-project/utils/ppe42/build-toolchain.sh /opt/ppe42-source/utils/ppe42/build-toolchain.sh
RUN /opt/ppe42-source/utils/ppe42/build-toolchain.sh prepare-model

WORKDIR /workspace
CMD ["/bin/bash"]

# Export a self-contained development image from the staged Linux package.
# No host mounts, compiler build tree or repository history enter this layer.
FROM dependencies AS toolchain
COPY toolchain/ /opt/ppe42-toolchain/
ENV PATH="/opt/ppe42-toolchain/bin:${PATH}" \
    PPETOOLS=/opt/ppe42-toolchain \
    SBE_LLVM_INSTALL_DIR=/opt/ppe42-toolchain \
    SBE_LLVM_HOST_COMPILER=system \
    CC=/usr/bin/cc \
    CXX=/usr/bin/c++
LABEL org.opencontainers.image.title="SBE PPE42 development toolchain" \
      org.opencontainers.image.source="https://github.com/manojkiraneda/sbe-forge-llvm-project"
RUN clang --version && ld.lld --version && lldb --version \
    && printf 'int entry(int x) { return x + 1; }\n' > /tmp/ppe42-image-smoke.c \
    && clang --target=powerpc-unknown-elf -mcpu=ppe42 -msoft-float -Oz \
       -mllvm -enable-ml-inliner=release -ffreestanding \
       -c /tmp/ppe42-image-smoke.c -o /tmp/ppe42-image-smoke.o \
    && ld.lld -e entry /tmp/ppe42-image-smoke.o \
       /opt/ppe42-toolchain/lib/ppe42/libclang_rt.ppe42.a \
       -o /tmp/ppe42-image-smoke.elf \
    && rm /tmp/ppe42-image-smoke.c /tmp/ppe42-image-smoke.o /tmp/ppe42-image-smoke.elf

FROM dependencies AS default
