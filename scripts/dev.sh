#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
mode=container
phase=all
source_dir="${SBE_LLVM_SOURCE_DIR:-${repo_root}/llvm-project}"
build_dir="${SBE_LLVM_BUILD_DIR:-${BUILD_DIR:-${repo_root}/build/llvm}}"
install_dir="${SBE_LLVM_INSTALL_DIR:-${PACKAGE_DIR:-${repo_root}/build/toolchain}}"
expected_arch="${SBE_LLVM_EXPECTED_ARCH:-}"
engine=docker
image=sbe-forge-dev:latest
toolchain_image="${SBE_LLVM_TOOLCHAIN_IMAGE:-}"
cache_from="${SBE_CONTAINER_CACHE_FROM:-}"
cache_to="${SBE_CONTAINER_CACHE_TO:-}"
base_image="${SBE_LLVM_BASE_IMAGE:-fedora:45}"
host_compiler="${SBE_LLVM_HOST_COMPILER:-system}"
cmake_args=()
cmake_arg_count=0
usage() {
  cat <<'HELP'
Usage: scripts/dev.sh [options] [-- CMake arguments]
  --native                 Run directly on the host (default: container)
  --container              Run in the Fedora development container
  --phase PHASE            all (default), deps, prepare, prepare-tensorflow,
                           prepare-model, configure, build-deps, build, build-test, runtime,
                           stage, check, test, test-entrypoint, test-unit,
                           test-compiler, test-package, firmware, fetch, host,
                           cache-start, cache-report, archive, or image
  --expect-arch ARCH        Verify native host architecture (host/all phases)
  --llvm-source DIR        Use this LLVM checkout without updating a submodule
  --build-dir DIR          Compiler build tree
  --install-dir DIR        Staged toolchain consumed by firmware tests
  --engine COMMAND         Container engine (default: docker)
  --image NAME             Dependency image name
  --toolchain-image NAME   Export a toolchain image after all, or with phase image
  --cache-from SPEC        Docker Buildx cache import (optional)
  --cache-to SPEC          Docker Buildx cache export (optional)
  --base-image IMAGE       Container base (default: fedora:45)
  --host-compiler NAME     Compiler building LLVM: system (default), clang, gcc
  -h, --help               Show this help

The all phase builds the compiler, runs the same compiler/package regressions
as CI, packages it, then builds/tests firmware. The test phase reruns checks
against an existing compiler build and staged toolchain.
Existing SBE_LLVM_* overrides are supported. BUILD_DIR and PACKAGE_DIR are
accepted for CI. CMake arguments are accepted with all, build-test or configure only.
HELP
}
while (( $# )); do
  case "$1" in
    --native) mode=native; shift;;
    --container) mode=container; shift;;
    --phase|--llvm-source|--build-dir|--install-dir|--engine|--image|--expect-arch|--base-image|--host-compiler|--toolchain-image|--cache-from|--cache-to)
      if (( $# < 2 )) || [[ -z "$2" ]]; then echo "Missing value for $1" >&2; exit 2; fi
      case "$1" in
        --phase) phase="$2";;
        --expect-arch) expected_arch="$2";;
        --llvm-source) source_dir="$2";;
        --build-dir) build_dir="$2";;
        --install-dir) install_dir="$2";;
        --engine) engine="$2";;
        --image) image="$2";;
        --toolchain-image) toolchain_image="$2";;
        --cache-from) cache_from="$2";;
        --cache-to) cache_to="$2";;
        --base-image) base_image="$2";;
        --host-compiler) host_compiler="$2";;
      esac
      shift 2;;
    --) shift; cmake_arg_count=$#; cmake_args=("$@"); break;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2;;
  esac
done
case "$host_compiler" in
  system|clang|gcc) ;;
  *) echo "Unknown host compiler: $host_compiler (use system, clang or gcc)" >&2; exit 2;;
esac
export SBE_LLVM_HOST_COMPILER="$host_compiler"
case "$phase" in
  all|deps|prepare|prepare-tensorflow|prepare-model|configure|build-deps|build|build-test|runtime|stage|check|archive|firmware|fetch|test|test-entrypoint|test-unit|test-compiler|test-package|host|cache-start|cache-report|image) ;;
  *) echo "Unknown phase: $phase" >&2; exit 2;;
esac
if (( cmake_arg_count )) && [[ "$phase" != all && "$phase" != build-test && "$phase" != configure ]]; then
  echo 'CMake arguments require --phase all, --phase build-test or --phase configure' >&2; exit 2
fi
if [[ -n "$toolchain_image" && "$phase" != all && "$phase" != image ]]; then
  echo '--toolchain-image requires --phase all or --phase image' >&2; exit 2
fi
if [[ "$phase" == image && -z "$toolchain_image" ]]; then
  echo '--phase image requires --toolchain-image NAME' >&2; exit 2
fi
if [[ -n "$cache_from$cache_to" && "${engine##*/}" != docker ]]; then
  echo '--cache-from/--cache-to require Docker Buildx' >&2; exit 2
fi
if [[ "$mode" == native && "$phase" == all && -n "$toolchain_image" && "$(uname -s)" != Linux ]]; then
  echo 'Use --container to build a Linux toolchain image on this host' >&2; exit 2
fi
# Resolve overrides before either script changes directory. Keep identical paths
# inside containers so compiler caches and user-selected outputs remain usable.
absolute() {
  local path="$1" part result=/
  local components=()
  case "$path" in /*) ;; *) path="$PWD/$path";; esac
  IFS=/ read -r -a components <<< "$path"
  for part in ${components[@]+"${components[@]}"}; do
    case "$part" in
      ''|.) ;;
      ..) result="${result%/*}";;
      *) result="${result%/}/$part";;
    esac
  done
  printf '%s\n' "${result:-/}"
}
source_dir="$(absolute "$source_dir")"
build_dir="$(absolute "$build_dir")"
install_dir="$(absolute "$install_dir")"
export SBE_LLVM_SOURCE_DIR="$source_dir"
export SBE_LLVM_BUILD_DIR="$build_dir"
export SBE_LLVM_INSTALL_DIR="$install_dir"
export SBE_LLVM_EXPECTED_ARCH="$expected_arch"

if [[ "$mode" == container || ("$phase" != firmware && "$phase" != fetch && "$phase" != test-entrypoint) ]]; then
  driver="$source_dir/utils/ppe42/build-toolchain.sh"
  if [[ ! -x "$driver" && "$source_dir" == "$repo_root/llvm-project" ]]; then
    git -C "$repo_root" submodule update --init --recursive --depth 1 --filter=blob:none --progress
  fi
  if [[ ! -x "$driver" ]]; then echo "Shared build driver not found: $driver" >&2; exit 1; fi
fi

load_host_environment() {
  if [[ -f "$source_dir/utils/ppe42/toolchain-environment.sh" ]]; then
    source "$source_dir/utils/ppe42/toolchain-environment.sh"
    initialize
  fi
}

test_entrypoint() (
  load_host_environment
  python3 -m unittest discover -s "$repo_root/tests" -p 'test_*build*.py' -v
)

test_firmware() (
  load_host_environment
  exec "$repo_root/scripts/test-firmware.sh"
)

temporary_dirs=()
cleanup() {
  local directory
  for directory in ${temporary_dirs[@]+"${temporary_dirs[@]}"}; do
    rm -rf -- "$directory"
  done
}
trap cleanup EXIT

make_image_context() {
  context="$(mktemp -d)"
  temporary_dirs+=("$context")
  mkdir -p "$context/llvm-project/utils/ppe42"
  cp "$driver" "$context/llvm-project/utils/ppe42/build-toolchain.sh"
  cp "$source_dir/utils/ppe42/toolchain-environment.sh" \
    "$context/llvm-project/utils/ppe42/toolchain-environment.sh"
}

build_image() {
  local target="$1" tag="$2" recipe="${3:-$repo_root/Dockerfile}" dependency="${4:-}"
  local command=("$engine" build)
  if [[ -n "$cache_from$cache_to" ]]; then
    command=("$engine" buildx build --load)
    if [[ -n "$cache_from" ]]; then command+=(--cache-from "$cache_from"); fi
    if [[ -n "$cache_to" ]]; then command+=(--cache-to "$cache_to"); fi
  else
    case "$("$engine" --version 2>/dev/null)" in
      *[Pp]odman*)
        command+=(--layers)
        if [[ -n "$dependency" ]]; then command+=(--pull=never); fi;;
      *) if [[ -n "$dependency" ]]; then command+=(--pull=false); fi;;
    esac
  fi
  command+=(--file "$recipe" --target "$target" --tag "$tag")
  if [[ "$target" == dependencies ]]; then
    command+=(--label "io.sbe-forge.dependencies.sha256=$(dependency_fingerprint)")
  fi
  if [[ -n "$dependency" ]]; then
    command+=(--build-arg "DEPENDENCY_IMAGE=$dependency")
  else
    command+=(--build-arg "BASE_IMAGE=$base_image" --build-arg "HOST_COMPILER=$host_compiler")
  fi
  "${command[@]}" "$context"
}

dependency_fingerprint() {
  # Hash content, not checkout paths or timestamps. Only dependency-stage inputs
  # belong here: firmware/compiler source edits do not change this environment.
  local digest=(sha256sum)
  if ! command -v sha256sum >/dev/null 2>&1; then digest=(shasum -a 256); fi
  {
    printf '%s\0' 'sbe-forge-dependencies-v1' "$base_image" "$host_compiler"
    awk '/^FROM dependencies AS toolchain$/ { exit } { print }' "$repo_root/Dockerfile"
    printf '\0'
    cat "$context/llvm-project/utils/ppe42/toolchain-environment.sh"
    printf '\0'
    cat "$context/llvm-project/utils/ppe42/build-toolchain.sh"
  } | "${digest[@]}" | awk '{ print $1 }'
}

ensure_dependency_image() {
  local fingerprint existing
  fingerprint="$(dependency_fingerprint)"
  # Explicit cache options must still reach Buildx so it can import/export cache.
  if [[ -z "$cache_from$cache_to" ]]; then
    existing="$("$engine" image inspect --format \
      '{{ index .Config.Labels "io.sbe-forge.dependencies.sha256" }}' "$image" 2>/dev/null || true)"
    if [[ "$existing" == "$fingerprint" ]]; then
      printf 'Reusing unchanged dependency image: %s\n' "$image"
      return
    fi
  fi
  printf 'Preparing dependency image: %s\n' "$image"
  build_image dependencies "$image"
}

# Derive the export recipe from its canonical stage. A local dependency image
# is already fully prepared, so no Fedora/dependency stages belong in this build.
make_local_export_recipe() {
  awk '
    /^FROM dependencies AS toolchain$/ {
      print "ARG DEPENDENCY_IMAGE"
      print "FROM ${DEPENDENCY_IMAGE} AS toolchain"
      copying=1; found=1; next
    }
    copying && /^FROM / { exit }
    copying { print }
    END { if (!found) exit 1 }
  ' "$repo_root/Dockerfile" > "$context/Dockerfile"
}

validate_image_toolchain() {
  local tool
  for tool in clang ld.lld lldb; do
    if [[ ! -x "$install_dir/bin/$tool" ]]; then
      echo "Staged toolchain missing $install_dir/bin/$tool; build or stage it first" >&2
      return 1
    fi
  done
  if [[ ! -f "$install_dir/manifest.json" ]] || \
     ! grep -Eq '"host"[[:space:]]*:[[:space:]]*"linux-(x86_64|aarch64)"' "$install_dir/manifest.json"; then
    echo 'A toolchain image requires a staged Linux toolchain; use --container to build one' >&2
    return 1
  fi
}

export_toolchain_image() {
  validate_image_toolchain
  make_image_context
  if [[ -z "$cache_from$cache_to" ]]; then
    if "$engine" image inspect "$image" >/dev/null 2>&1; then
      printf 'Reusing local dependency image: %s\n' "$image"
    else
      printf 'Preparing missing local dependency image: %s\n' "$image"
      build_image dependencies "$image"
    fi
    make_local_export_recipe
  fi
  mkdir -p "$context/toolchain"
  cp -a "$install_dir/." "$context/toolchain/"
  if [[ -n "$cache_from$cache_to" ]]; then
    # A separate Buildx builder cannot see the daemon's local image store.
    # Keep the full recipe for registry-cached CI builds.
    build_image toolchain "$toolchain_image"
  else
    build_image toolchain "$toolchain_image" "$context/Dockerfile" "$image"
  fi
  printf 'Toolchain image ready: %s\n' "$toolchain_image"
}

if [[ "$phase" == image ]]; then
  export_toolchain_image
  exit
fi

if [[ "$mode" == native ]]; then
  if [[ "$phase" == fetch ]]; then
    exec "$repo_root/scripts/fetch-toolchain.sh"
  elif [[ "$phase" == test-entrypoint ]]; then
    test_entrypoint
    exit
  elif [[ "$phase" == all || "$phase" == test ]]; then
    test_entrypoint
    driver_phase="$phase"
    if [[ "$phase" == all ]]; then driver_phase=build-test; fi
    "$repo_root/scripts/build-llvm.sh" "$driver_phase" ${cmake_args[@]+"${cmake_args[@]}"}
    test_firmware
    if [[ "$phase" == all ]]; then
      "$repo_root/scripts/build-llvm.sh" archive
      if [[ -n "$toolchain_image" ]]; then export_toolchain_image; fi
    fi
    exit
  elif [[ "$phase" == firmware ]]; then
    test_firmware
    exit
  else
    exec "$repo_root/scripts/build-llvm.sh" "$phase" ${cmake_args[@]+"${cmake_args[@]}"}
  fi
fi

# The dependency target does not copy build outputs or the source checkout.
make_image_context
mkdir -p "$build_dir" "$install_dir"
ensure_dependency_image
# Preserve /workspace for existing local CMake build trees. External CI paths
# are mounted unchanged, allowing the packaged candidate to be checked as-is.
container_path() {
  case "$1" in
    "$repo_root") printf '/workspace\n';;
    "$repo_root"/*) printf '/workspace/%s\n' "${1#"$repo_root"/}";;
    *) printf '%s\n' "$1";;
  esac
}
container_args=(--rm --volume "$repo_root:/workspace:Z" --workdir /workspace
  --env "CCACHE_DIR=$(container_path "$build_dir")/ccache")
for directory in "$source_dir" "$build_dir" "$install_dir"; do
  mapped="$(container_path "$directory")"
  if [[ "$mapped" == "$directory" ]]; then
    container_args+=(--volume "$directory:$directory:Z")
  fi
done
if [[ -n "$expected_arch" ]]; then
  container_args+=(--env "SBE_LLVM_EXPECTED_ARCH=$expected_arch")
fi
if [[ -n "${SBE_LLVM_DEPS_DIR:-}" ]]; then
  deps_dir="$(absolute "$SBE_LLVM_DEPS_DIR")"
  mkdir -p "$deps_dir"
  container_args+=(--volume "$deps_dir:$deps_dir:Z" --env "SBE_LLVM_DEPS_DIR=$deps_dir")
fi
"$engine" run "${container_args[@]}" "$image" "/workspace/scripts/dev.sh" \
  --native --host-compiler "$host_compiler" --phase "$phase" --llvm-source "$(container_path "$source_dir")" \
  --build-dir "$(container_path "$build_dir")" --install-dir "$(container_path "$install_dir")" \
  -- ${cmake_args[@]+"${cmake_args[@]}"}

if [[ -n "$toolchain_image" ]]; then export_toolchain_image; fi
