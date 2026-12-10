# SBE Forge

SBE Forge is the integration workspace for the PPE42 LLVM toolchain, firmware
runtime, example applications, and ISA-conformance checks. Use a released
container to build firmware immediately, or build and test the compiler from
source with the same entry point used by LLVM CI.

## Build firmware with a released toolchain

Clone SBE Forge and run the toolchain container selected by `toolchain.lock`:

```sh
git clone https://github.com/manojkiraneda/sbe-forge.git
cd sbe-forge
toolchain_version="$(sed -n 's/^version=//p' toolchain.lock)"
docker run --rm --pull=missing \
  --volume "$PWD:/workspace:Z" --workdir /workspace \
  "ghcr.io/manojkiraneda/sbe-forge-ppe42:$toolchain_version" \
  ./scripts/dev.sh --native --phase firmware \
  --install-dir /opt/ppe42-toolchain
```

This uses the **already compiled toolchain** inside the image. It builds and
tests the example firmware without downloading LLVM sources, installing build
dependencies, or compiling LLVM. Docker pulls the image only if it is missing
locally; subsequent runs use the local image directly. Docker selects the Linux
x86-64 or ARM64 image for the host, including Linux ARM64 on Apple Silicon.
Use the same container engine and user account between runs so the local images
remain visible. `--engine podman` selects Podman for `dev.sh`; direct `docker`
commands in this README can also be run with `podman`.

Release images contain the build dependencies, TensorFlow/MLGO preparation,
and the complete PPE42 toolchain at `/opt/ppe42-toolchain`. Clang, LLD, LLDB and
the LLVM utilities are on `PATH`; `PPETOOLS` and `SBE_LLVM_INSTALL_DIR` point to
that installation. `CC` and `CXX` select the system compiler for native helpers.
The image contains no LLVM checkout, compiler build tree, or firmware sources.
Firmware sources and build outputs stay in the mounted checkout.

Both the default source-build environment and the published Linux toolchain
images use **Fedora 45** as their base. The published image adds the prepared
dependencies and compiled toolchain on top of that Fedora base.

To open a shell or build another image on top of it:

```sh
docker run --rm -it --pull=missing \
  --volume "$PWD:/workspace:Z" --workdir /workspace \
  "ghcr.io/manojkiraneda/sbe-forge-ppe42:$toolchain_version"
```

```dockerfile
FROM ghcr.io/manojkiraneda/sbe-forge-ppe42:ppe42-toolchain-v<VERSION>
COPY . /workspace/my-firmware
WORKDIR /workspace/my-firmware
```

Tagged LLVM releases publish a combined image tag and architecture-specific
`-linux-x86_64` and `-linux-aarch64` tags after toolchain checks pass. These images
use the tested release archives. GHCR package visibility is controlled by the
repository owner; private packages require authentication.

### Use a release on a configured native host

For the host platform recorded in `toolchain.lock` (currently Linux x86-64),
install the archive and build firmware directly:

```sh
./scripts/dev.sh --native --phase fetch
./scripts/dev.sh --native --phase firmware
```

The lock pins the release, compiler commit, archive and SHA-256 checksum. Fetch
reuses a previously downloaded archive, verifies its checksum and compiler
manifest, and extracts it into `build/toolchain`. The host supplies the firmware
build dependencies. Neither command builds LLVM or requires its submodule.

## Build the toolchain from source

Initialize the pinned compiler checkout, then use `dev.sh`:

```sh
git submodule update --init --recursive
./scripts/dev.sh --container --base-image fedora:45 --host-compiler clang
```

Container execution is the default, so `./scripts/dev.sh` also works. The full
build prepares dependencies and MLGO, configures and builds Clang/LLD/LLDB,
runs compiler regressions, stages and checks the toolchain, builds/tests firmware
and its disassembly, and creates the archive after validation succeeds.

### Repeat builds and reuse

When the dependency inputs are unchanged, `dev.sh` **uses the existing local
dependency image directly**, skipping the image build command. It records a
content fingerprint covering the base-image reference, host compiler, Dockerfile
dependency stage, and shared environment/build preparation scripts.

If the image is missing or these inputs change, `dev.sh` rebuilds it using the
container engine's layer cache. An image created before fingerprinting is checked
through the builder once and then receives the label needed for direct reuse.
TensorFlow installation and model preparation have separate cached layers, so
later preparation changes preserve the earlier dependency layers.

Compiler backend and firmware source changes do not invalidate the dependency
image. The compiler build tree and ccache persist under `build/llvm`, and Ninja
rebuilds affected outputs. Repeating the full command still runs configuration,
validation and packaging; it does not substitute an older compiled toolchain
for changed compiler sources. Keep the same build directory and container engine
between runs. Use separate build directories when changing host compilers or
switching between native and container builds.

The dependency-image fingerprint compares the base-image **reference**; it does
not poll a mutable tag such as `fedora:45` for updates. Use a digest-pinned
`--base-image IMAGE@sha256:...` when a fixed base is required. Dependency-image
reuse and compiler build caching make repeated builds faster; the released-image
workflow above is the direct route when the compiler itself needs no changes.

### Export your compiled toolchain as an image

A source build produces staged files and an archive by default. To also create
a reusable local toolchain image after validation:

```sh
./scripts/dev.sh --container --base-image fedora:45 --host-compiler clang \
  --toolchain-image sbe-ppe42:local
```

If the toolchain is already staged, export it without compiling LLVM again:

```sh
./scripts/dev.sh --phase image --toolchain-image sbe-ppe42:local \
  --install-dir /path/to/linux/toolchain
```

The two image options serve different purposes:

| Option | Default | Contents |
| --- | --- | --- |
| `--image` | `sbe-forge-dev:latest` | Dependencies and MLGO preparation for source builds |
| `--toolchain-image` | No export | Dependencies plus your compiled, staged toolchain |

Local export uses the selected dependency image directly and prepares it only
if missing. The final export step disables pulls (`--pull=never` for Podman).
It copies the staged installation, then checks tool versions, an MLGO-enabled
PPE42 compile and a runtime-library link before tagging the image. Use the same
`--image` name as the original build; to change its dependency environment, run
a source-build phase with the new base/compiler settings first.

The resulting image has the same toolchain layout as the released images. Run
firmware builds with it directly:

```sh
docker run --rm --pull=missing \
  --volume "$PWD:/workspace:Z" --workdir /workspace sbe-ppe42:local \
  ./scripts/dev.sh --native --phase firmware \
  --install-dir /opt/ppe42-toolchain
```

Export requires a staged Linux toolchain for the container's native architecture;
macOS binaries cannot run in a Linux image. On Apple Silicon, container source
builds produce a Linux ARM64 toolchain. Creating a local image does not upload
it to a registry.

## Native builds and individual phases

Use `--native` on a configured host, including macOS. Native builds need Python
3.11 and the build dependencies; `--native --phase deps` installs the supported
host dependencies. Container builds supply these automatically.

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
against an existing build. The `all` phase runs these around the build steps in
dependency order. See `./scripts/dev.sh --help` for all phases and options.

`--llvm-source /path/to/llvm-project` selects an existing candidate checkout
without updating its submodule or switching its revision. `--build-dir` and
`--install-dir` override the compiler build tree and staged toolchain.
`SBE_LLVM_*` overrides remain supported; relative paths use the calling directory.

`--host-compiler` accepts `system` (the default), `clang` or `gcc`, and works in
both execution modes. It selects the compiler building LLVM. The corresponding
environment overrides are `SBE_LLVM_BASE_IMAGE` and `SBE_LLVM_HOST_COMPILER`.
The container recipe defaults to Fedora 45.

## CI and caching

LLVM CI calls `dev.sh` phases for dependency preparation, configuration, build,
regression tests, packaging and firmware validation. Shared LLVM scripts own the
test lists and fixtures. CI handles runner selection, checkouts, cache
restore/save, artifact upload, attestation and tagged release publication.
Linux x86-64 also exports and checks a container using the staged candidate.

CI can pass `--cache-from` and `--cache-to` Docker Buildx cache specifications,
with registry caches kept separately per architecture. Explicit cache options
run Buildx so it can import/export cache; they retain the full multi-stage
recipe because a separate builder cannot use the daemon's local image store.
Local builds without these options use the fingerprint-based reuse described
above, with Podman layer caching enabled when a rebuild is needed.

## Repository layout and compiler updates

```text
llvm-project/   PPE42 LLVM fork, pinned as a Git submodule
firmware/       startup, runtime, applications, and native tests
tools/          disassembly and compiler-debug analysis tools
coredump/       Simics SPPE core capture script and LLDB instructions
docs/           PPE42 ISA notes and backend documentation
scripts/        build and validation entry points
```

The downstream compiler is maintained as ordinary commits in the `llvm-project`
submodule. Make backend changes on `ppe42/llvm-21`, commit and push them to the
LLVM fork, then commit the updated submodule pointer here. This repository pins
one tested compiler commit and contains no patch-application or LLVM
source-download machinery.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the release and upstream-update
workflow, and [coredump/README.md](coredump/README.md) for capturing Odyssey SPPE
cores from Simics and inspecting PK threads with LLDB.
