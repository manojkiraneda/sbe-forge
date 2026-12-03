# PPE42 shared-module smoke test

This application needs the PPE42 PIC/shared-module compiler changes. It is
opt-in so ordinary firmware CI can continue using the locked release.

The shared module is compiled with `-Oz -flto=full`, then linked through LLD's
full-LTO pipeline. The embedded MLGO inliner is selected at both compilation
and LTO link time with `-enable-ml-inliner=release`. LLD uses `--lto-O2` for its
optimization pipeline; the IR retains the `-Oz` size attributes. This requires
a candidate toolchain with the embedded MLGO model in both Clang and LLD.

With the candidate toolchain staged, build through the common entry point:

```sh
SBE_TEST_SHARED_LIBRARY=1 ./scripts/dev.sh --native --phase firmware \
  --install-dir /path/to/candidate/toolchain
```

Or select only this application with Meson using the generated PPE42 cross file:

```sh
meson setup build/shared firmware --cross-file build/ppe42.ini -Dapp=test_shared_library
meson compile -C build/shared
meson test -C build/shared --print-errorlogs
```

Load `test_shared_library.bin` using the normal standalone firmware procedure.
Before starting it, upload the raw `shared-module.so` ELF to `0xFFFC0008` and
write its file size as a 32-bit big-endian integer at `0xFFFC0000`. The ELF
must fit in the remaining 65,528 bytes of this input slot. Nothing is embedded
in the firmware executable.

For example, with LLDB connected and the processor stopped before `main`:

```text
memory write --infile /absolute/path/shared-module.so 0xfffc0008
memory write --size 4 --format unsigned 0xfffc0000 <file-size-in-bytes>
```

Alternatively, prepare a separate upload file for Simics (outside the build):

```sh
python3 - <<'PYUPLOAD'
from pathlib import Path
module = Path('build/shared/shared-module.so').read_bytes()
assert 0 < len(module) <= 65528
Path('shared-module-upload.bin').write_bytes(
    len(module).to_bytes(4, 'big') + bytes(4) + module)
PYUPLOAD
```

Then load the upload file at SRAM offset `0x40000` before starting the firmware:

```text
sled0.loggerhead.dimm0.odyssey.sram_image.load-file /absolute/path/shared-module-upload.bin 0x40000
```

The input ELF stays at `0xFFFC0008`; the loader copies its segments into slots
at `0xFFFA0000` and `0xFFFB0000`, each 64 KiB and separate from the firmware's
reserved output buffer. All three slots must be accessible SRAM; the two
execution slots must be writable/executable.

The test checks imported data, an imported host function, an initialized data
pointer, zero-initialized state, state retained across calls, and independent
state in the second module instance. Expected output:

```text
shared library PASS: 73 79 73
```

`shared_library_test_status` becomes `0x600d600d` on success, `0xdeadffff` on an
execution-result mismatch, or `0xdead0000 | loader_error` on a load failure.
A missing or invalid input size sets `0xdeadfffe`.
The application then spins so it can be inspected in a debugger.

The existing ISA audit checks the linked shared module. Execution and relocation
are tested by running the firmware in the simulator or on hardware.

This is a small trusted-module demonstration, not a general ELF loader. It
supports ELF32 big-endian PowerPC, SysV hash/dynamic symbols, RELA relocations
`R_PPC_RELATIVE`, `R_PPC_ADDR32` and `R_PPC_GLOB_DAT`, and explicit host imports.
It rejects dependencies, lazy PLT binding, text relocations, TLS, and initializer
hooks. It supplies no unloading, exception runtime or module isolation.
