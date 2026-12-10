# SBE Forge

SBE Forge is the integration workspace for the PPE42 LLVM toolchain, firmware
runtime, example applications, and ISA-conformance checks.

The downstream compiler is maintained as ordinary commits in the
`llvm-project` submodule. This repository pins one tested compiler commit and
contains no patch-application or LLVM source-download machinery.

## Repository layout

```text
llvm-project/   PPE42 LLVM fork, pinned as a Git submodule
firmware/       startup, runtime, applications, and native tests
tools/          disassembly and compiler-debug analysis tools
coredump/       Simics SPPE core capture script and LLDB instructions
docs/           PPE42 ISA notes and backend documentation
scripts/        reproducible build and validation entry points
```

## Clone and build

```sh
git clone --recurse-submodules <sbe-forge-url>
cd sbe-forge
./scripts/dev.sh
```

If the repository was cloned without submodules:

```sh
git submodule update --init --recursive
```

`dev.sh` is the common build-and-test entry point used locally and by LLVM CI.
Its default container build installs dependencies, builds Clang/LLD/LLDB with
MLGO, runs the compiler regressions, stages and checks the toolchain, builds/tests
firmware and its disassembly, then creates the archive only after validation
succeeds.

TensorFlow is installed in a cached base-image layer. Model download/extraction
is a later layer; a failure there preserves the installed TensorFlow wheel.
Compiler/model script changes do not invalidate the stable dependency layers.
Preparation also validates and reuses an installed TensorFlow version instead
of running pip again. Container ccache data persists under the selected compiler
build directory.

### Export a ready-to-use toolchain container

Build and validate the toolchain, then export it with the dependency environment:

```sh
./scripts/dev.sh --toolchain-image sbe-ppe42:local
```

To package a toolchain that is already staged, without compiling LLVM again:

```sh
./scripts/dev.sh --phase image --toolchain-image sbe-ppe42:local \
  --install-dir /path/to/linux/toolchain
```

Local export reuses the dependency image selected by `--image` (default:
`sbe-forge-dev:latest`). It builds only the final toolchain layer; Podman uses
`--pull=never` for that step. If this dependency image is missing, the script
prepares it once with the requested base image and host compiler. Use the same
container engine and user account as the original build so the image is visible.
Explicit Buildx cache options retain the full cached multi-stage build for CI.

The image contains the build dependencies (including CMake, Ninja, Meson,
Python 3.11, Rust and TensorFlow), the MLGO preparation dependencies, and the
complete staged PPE42 toolchain at `/opt/ppe42-toolchain`. Clang, LLD, LLDB and
the LLVM utilities are on `PATH`; `PPETOOLS` and `SBE_LLVM_INSTALL_DIR` point to
the staged installation. `CC` and `CXX` select the system host compiler for
native build helpers. The LLVM source, build tree and firmware sources remain
outside the image. Neither host mounts nor a running-container snapshot are
used to preserve the toolchain.

Use the image directly or as the base of another image:

```sh
docker run --rm -it -v "$PWD:/workspace" sbe-ppe42:local
```

```dockerfile
FROM sbe-ppe42:local
COPY . /workspace/my-firmware
WORKDIR /workspace/my-firmware
```

`--phase image` works with either execution mode. It requires a staged Linux
package for the container's native architecture; macOS toolchain binaries cannot
run in a Linux image. On Apple Silicon, the default container build produces a
Linux ARM64 toolchain. The image is checked with an MLGO-enabled PPE42 compile,
a runtime-library link, and tool version commands before being tagged locally.

Local layer caching uses the selected container engine. CI can also pass
`--cache-from` and `--cache-to` Buildx cache specifications; these options require
Docker with Buildx and support registry caches kept separately per architecture.
Creating a local image does not push it to a registry.

After these changes are merged, LLVM tagged-release CI publishes Linux x86-64
and ARM64 images and a combined tag:

```dockerfile
FROM ghcr.io/manojkiraneda/sbe-forge-ppe42:ppe42-toolchain-v<VERSION>
```

Architecture-specific tags append `-linux-x86_64` or `-linux-aarch64`. Registry
publishing runs only for toolchain release tags after the existing toolchain
checks pass, and reuses the tested archives rather than rebuilding LLVM. GHCR
package visibility is controlled separately by the repository owner; set the
package to public if it should be pullable without authentication.

### Native builds and individual phases

Use `--native` on a configured host, including macOS. Native hosts need Python
3.11 and the build dependencies; `--native --phase deps` installs the supported
host dependencies. The default container supplies these automatically.

```sh
./scripts/dev.sh --native
./scripts/dev.sh --native --phase test
./scripts/dev.sh --native --phase configure -- -DCMAKE_VERBOSE_MAKEFILE=ON
./scripts/dev.sh --native --phase build
./scripts/dev.sh --native --phase test-compiler
./scripts/dev.sh --native --phase test-package
./scripts/dev.sh --native --phase firmware
```

The `test` phase reruns the entry-point, compiler, package and firmware checks
against an existing build. The complete `all` phase runs these around the build
steps in dependency order. Additional phases include `prepare-tensorflow`,
`prepare-model`, `runtime`, `stage`, `check`, `archive`, `host`, `cache-start`
and `cache-report`; see `./scripts/dev.sh --help` for the full list.

`--llvm-source /path/to/llvm-project` selects an existing candidate checkout
without updating its submodule or switching its revision. `--build-dir` and
`--install-dir` override the compiler build tree and staged toolchain.
`SBE_LLVM_*` overrides remain supported; relative paths use the calling
directory. `--engine podman` selects another container engine. Use separate
build directories when switching between native and container environments.

### Application-only development

Use the immutable release in `toolchain.lock` to test applications without
building the compiler:

```sh
./scripts/dev.sh --native --phase fetch
./scripts/dev.sh --native --phase firmware
```

The lock records the release, compiler commit, asset and SHA-256 checksum.

### CI responsibilities

LLVM CI calls `dev.sh` phases for dependency preparation, configuration, build,
regression tests, packaging and firmware validation. Test lists and fixtures
live in the shared LLVM scripts, so local `all`/`test` uses the same checks.
CI retains runner selection, checkouts, cache restore/save, artifact upload,
attestation and tagged release publication. Linux x86 also runs the actual
container `check` phase against the staged candidate without rebuilding LLVM.

## Updating the compiler

Make backend changes inside `llvm-project` on `ppe42/llvm-21`, commit and push
them to the LLVM fork, and then commit the updated submodule pointer here.
Never copy backend changes into this repository as patch files.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the release and upstream-update
workflow.

See [coredump/README.md](coredump/README.md) for capturing Odyssey SPPE cores
from Simics and inspecting PK threads with LLDB.

Select the container base and the compiler used to build the toolchain with:

```sh
./scripts/dev.sh --container --base-image fedora:45 --host-compiler clang
```

`--host-compiler` also accepts `gcc` or `system` (the default), and works with
`--native`. It selects the host compiler, not the PPE42 target compiler. The
base image must support the shared dependency installer (Fedora or Ubuntu/Debian)
and provide Python 3.11. Use a separate `--build-dir` when changing compilers.
The corresponding environment overrides are `SBE_LLVM_BASE_IMAGE` and
`SBE_LLVM_HOST_COMPILER`.
