project(
  'llvm-sbe-apps',
  'c',
  version: '0.1.0',
  default_options: ['c_std=c99', 'warning_level=3', 'werror=true', 'optimization=2', 'b_staticpic=false'],
)

fs = import('fs')
app_names = [
  'hello',
  'hellowitharguments',
  'simple_test_assembly',
  'test_c',
  'test_64bit_arithmetic',
  'test_64bit_integer_ops',
  'test_division',
  'test_c_register_pressure',
  'hello_rust',
]
requested_app = get_option('app')
if requested_app == 'all'
  apps_to_build = app_names
  if get_option('test_shared_library')
    apps_to_build += ['test_shared_library']
  endif
elif requested_app in app_names or requested_app == 'test_shared_library'
  apps_to_build = [requested_app]
else
  error('Unknown application: ' + requested_app)
endif

sbe_include = include_directories('include')
linker_script = meson.current_source_dir() / 'linker'

# Add shared modules here. Applications remain isolated under apps/<name>.
runtime_sources = files('runtime/printf.c')

llvm_install_dir = meson.get_external_property('llvm_install_dir', '/opt/llvm-install')
ppe42_runtime = llvm_install_dir / 'lib' / 'ppe42' / 'libclang_rt.ppe42.a'
ld_lld = find_program(llvm_install_dir / 'bin' / 'ld.lld')
llvm_objcopy = find_program(llvm_install_dir / 'bin' / 'llvm-objcopy')
llvm_objdump = find_program(llvm_install_dir / 'bin' / 'llvm-objdump')
clang = find_program(llvm_install_dir / 'bin' / 'clang')
rustc = find_program('rustc', required: 'hello_rust' in apps_to_build)
python = import('python').find_installation('python3')
isa_checker = meson.project_source_root() / '..' / 'tools' / 'check_ppe42_disassembly.py'
stage_capture = meson.project_source_root() / '..' / 'tools' / 'capture_llvm_stages.py'
ppe42_disassemblies = []

foreach app_name : apps_to_build
  app_dir = 'apps' / app_name
  if not fs.is_dir(app_dir)
    error('Missing application directory: ' + app_dir)
  endif
  if app_name == 'hello_rust'
    rust_target = 'powerpc-unknown-linux-gnu'
    rust_target_libdir = run_command(rustc, '--print', 'target-libdir', '--target', rust_target,
      check: false).stdout().strip()
    if not fs.is_dir(rust_target_libdir)
      error('Rust target ' + rust_target + ' is required; install it with: rustup target add ' + rust_target)
    endif

    rust_ir = custom_target(
      app_name + '-ir',
      input: files(app_dir / 'main.rs'),
      output: app_name + '.ll',
      command: [
        rustc, '--target', rust_target, '--edition=2021', '--crate-type=lib',
        '--emit=llvm-ir', '-C', 'opt-level=2', '-C', 'panic=abort',
        '-C', 'no-redzone=yes', '@INPUT@', '-o', '@OUTPUT@',
      ],
      build_by_default: true,
    )
    rust_ir_llvm21 = custom_target(
      app_name + '-ir-llvm21',
      input: rust_ir,
      output: app_name + '-llvm21.ll',
      command: [python, meson.project_source_root() / '..' / 'tools' / 'strip_llvm_memory_attrs.py',
        '@INPUT@', '@OUTPUT@'],
      depend_files: files('../tools/strip_llvm_memory_attrs.py'),
      build_by_default: true,
    )
    rust_object = custom_target(
      app_name + '-object',
      input: rust_ir_llvm21,
      output: app_name + '.o',
      command: [clang, '-target', 'powerpc-unknown-elf', '-mcpu=ppe42', '-msoft-float',
        '-O2', '-ffreestanding', '-fno-builtin', '-fno-stack-protector',
        '-fno-unwind-tables', '-fno-asynchronous-unwind-tables', '-fno-exceptions',
        '-ffunction-sections', '-fdata-sections', '-c', '@INPUT@', '-o', '@OUTPUT@'],
      build_by_default: true,
    )
    rust_vectors = custom_target(
      app_name + '-vectors', input: files('vectors.S'), output: app_name + '-vectors.o',
      command: [clang, '-target', 'powerpc-unknown-elf', '-mcpu=ppe42', '-msoft-float',
        '-ffreestanding', '-fno-builtin', '-c', '@INPUT@', '-o', '@OUTPUT@'],
      build_by_default: true,
    )
    rust_startup = custom_target(
      app_name + '-startup', input: files('startup.s'), output: app_name + '-startup.o',
      command: [clang, '-target', 'powerpc-unknown-elf', '-mcpu=ppe42', '-msoft-float',
        '-ffreestanding', '-fno-builtin', '-c', '@INPUT@', '-o', '@OUTPUT@'],
      build_by_default: true,
    )
    firmware = custom_target(
      app_name + '-elf', input: [rust_vectors, rust_startup, rust_object], output: app_name + '.elf',
      command: [ld_lld, '-T', linker_script, '--gc-sections', '--whole-archive', '@INPUT@',
        '--no-whole-archive', '-o', '@OUTPUT@'],
      depend_files: files('linker'), build_by_default: true,
    )
    custom_target(app_name + '-binary', input: firmware, output: app_name + '.bin',
      command: [llvm_objcopy, '-O', 'binary', '@INPUT@', '@OUTPUT@'], build_by_default: true)
    app_disassembly = custom_target(app_name + '-disassembly', input: firmware, output: app_name + '.dis',
      command: [llvm_objdump, '-S', '--mcpu=ppe42', '-mllvm', '-ppc-asm-full-reg-names', '@INPUT@'],
      capture: true, build_by_default: true)
    ppe42_disassemblies += [app_disassembly]
    continue
  elif fs.is_file(app_dir / 'main.c')
    app_source = files(app_dir / 'main.c')
  elif fs.is_file(app_dir / 'main.s')
    app_source = files(app_dir / 'main.s')
  else
    error('Missing main.c or main.s in application directory: ' + app_dir)
  endif

  # Assembly-only applications have no LLVM IR of their own. Capture the
  # shared C runtime so every firmware image still gets a pipeline report.
  stage_source = app_source
  if fs.is_file(app_dir / 'main.s')
    stage_source = runtime_sources
  endif

  custom_target(
    app_name + '-llvm-stages',
    input: stage_source,
    output: [
      app_name + '.llvm-stages.txt',
      app_name + '.llvm-stages_formatted.html',
      app_name + '.llvm-stages_sidebyside.html',
    ],
    command: [
      python, stage_capture,
      '--compiler', clang,
      '--source', '@INPUT@',
      '--raw-output', '@OUTPUT0@',
      '--',
      '-target', 'powerpc-unknown-elf', '-mcpu=ppe42', '-msoft-float',
      '-O2', '-g', '-std=c99', '-D_FILE_OFFSET_BITS=64',
      '-I' + (meson.current_source_dir() / 'include'),
      '-Wno-unused-command-line-argument',
      '-ffreestanding', '-fno-builtin', '-fno-stack-protector',
      '-fno-unwind-tables', '-fno-asynchronous-unwind-tables',
      '-ffunction-sections', '-fdata-sections',
    ],
    depend_files: files('../tools/format_llvm_debug_html.py'),
    build_by_default: true,
  )

  app_extra_sources = []
  if app_name == 'test_shared_library'
    module_object = custom_target('shared-module-object',
      input: files(app_dir / 'module.c'), output: 'shared-module.o',
      command: [clang, '-target', 'powerpc-unknown-elf', '-mcpu=ppe42',
        '-msoft-float', '-fPIC', '-msdata=none', '-Oz', '-flto=full',
        '-mllvm', '-enable-ml-inliner=release', '-ffreestanding',
        '-fno-builtin', '-fno-stack-protector', '-fno-unwind-tables',
        '-fno-asynchronous-unwind-tables', '-c', '@INPUT@', '-o', '@OUTPUT@'])
    module_elf = custom_target('shared-module', input: module_object,
      output: 'shared-module.so',
      command: [ld_lld, '-shared', '--lto-O2',
        '-mllvm', '-enable-ml-inliner=release', '-z', 'text', '-z', 'now',
        '-z', 'max-page-size=16', '--hash-style=sysv', '@INPUT@', '-o', '@OUTPUT@'])
    app_extra_sources = files(app_dir / 'loader.c')
    module_disassembly = custom_target('shared-module-disassembly',
      input: module_elf, output: 'shared-module.dis',
      command: [llvm_objdump, '-d', '--mcpu=ppe42', '-mllvm',
        '-ppc-asm-full-reg-names', '@INPUT@'], capture: true, build_by_default: true)
    ppe42_disassemblies += [module_disassembly]
  endif

  firmware_objects = static_library(
    app_name + '-objects',
    files('vectors.S'),
    files('startup.s'),
    runtime_sources,
    app_source,
    app_extra_sources,
    include_directories: sbe_include,
    pic: false,
    c_args: [
      '-Wno-unused-command-line-argument',
      '-ffreestanding', '-fno-builtin', '-fno-stack-protector',
      '-fno-unwind-tables', '-fno-asynchronous-unwind-tables',
      '-ffunction-sections', '-fdata-sections',
    ],
    install: false,
  )

  firmware = custom_target(
    app_name + '-elf',
    input: firmware_objects,
    output: app_name + '.elf',
    command: [
      ld_lld, '-T', linker_script, '--gc-sections',
      '--whole-archive', '@INPUT@',
      '--no-whole-archive', ppe42_runtime, '-o', '@OUTPUT@',
    ],
    depend_files: files('linker'),
    build_by_default: true,
  )

  custom_target(
    app_name + '-binary',
    input: firmware,
    output: app_name + '.bin',
    command: [llvm_objcopy, '-O', 'binary', '@INPUT@', '@OUTPUT@'],
    build_by_default: true,
  )
  app_disassembly = custom_target(
    app_name + '-disassembly',
    input: firmware,
    output: app_name + '.dis',
    command: [
      llvm_objdump, '-S', '--mcpu=ppe42',
      '-mllvm', '-ppc-asm-full-reg-names', '@INPUT@',
    ],
    capture: true,
    build_by_default: true,
  )
  ppe42_disassemblies += [app_disassembly]
endforeach

printf_test = executable(
  'printf-test',
  runtime_sources,
  files('tests/printf_test.c'),
  include_directories: sbe_include,
  c_args: ['-DSBE_PRINTF_TEST', '-Dprintf=sbe_test_printf'],
  native: true,
)
test('printf', printf_test)

test(
  'ppe42-isa',
  python,
  args: [isa_checker, '--variant', 'ppe42xm'] + ppe42_disassemblies,
  depends: ppe42_disassemblies,
)
