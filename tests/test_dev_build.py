"""Test the real development entry point with recording build/container tools."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DevelopmentBuildTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='forge dev ')
        self.addCleanup(self.tmp.cleanup)
        # macOS aliases /var to /private/var; subprocess cwd uses the physical path.
        self.root = Path(self.tmp.name).resolve()
        self.forge = self.root / 'forge checkout'
        (self.forge / 'scripts').mkdir(parents=True)
        for name in ('dev.sh', 'ci.sh', 'build-llvm.sh'):
            shutil.copy2(ROOT / 'scripts' / name, self.forge / 'scripts' / name)
        shutil.copy2(ROOT / 'Dockerfile', self.forge / 'Dockerfile')
        self.source = self.root / 'candidate llvm'
        driver = self.source / 'utils/ppe42/build-toolchain.sh'
        driver.parent.mkdir(parents=True)
        (driver.parent / 'toolchain-environment.sh').write_text('initialize() { :; }\n')
        (driver.parent / 'toolchain-environment.sh').chmod(0o755)
        body = '''import json, os, sys
with open(os.environ['RECORD'], 'a') as log:
    log.write(json.dumps({'kind': KIND, 'args': sys.argv[1:],
                          'source': os.environ.get('SBE_LLVM_SOURCE_DIR'),
                          'build': os.environ.get('SBE_LLVM_BUILD_DIR'),
                          'install': os.environ.get('SBE_LLVM_INSTALL_DIR'),
                          'expected_arch': os.environ.get('SBE_LLVM_EXPECTED_ARCH'),
                          'host_environment': os.environ.get('PPE42_TEST_ENVIRONMENT')}) + '\\n')
sys.exit(int(os.environ.get('FAIL_CODE', '0')) if KIND == 'driver' else
         int(os.environ.get('FAIL_FIRMWARE', '0')) if KIND == 'firmware' else 0)
'''
        self.program(driver, "KIND='driver'\n" + body)
        self.program(self.forge / 'scripts/test-firmware.sh', "KIND='firmware'\n" + body)
        self.program(self.forge / 'scripts/fetch-toolchain.sh', "KIND='fetch'\n" + body)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.program(self.bin / 'python3', "KIND='entry-tests'\n" + body)
        self.program(self.bin / 'git', "raise SystemExit('Candidate checkout must not be updated')\n")
        self.program(self.bin / 'docker', '''import json, os, pathlib, sys
args = sys.argv[1:]
if args == ['--version']:
    print('podman version 6.2.1' if os.environ.get('MOCK_PODMAN') else 'Docker version 28.0')
    raise SystemExit(0)
image_state = pathlib.Path(os.environ['RECORD'] + '.images')
images = json.loads(image_state.read_text()) if image_state.exists() else {}
if args[:2] == ['image', 'inspect']:
    if os.environ.get('MOCK_DEP_IMAGE_PRESENT', '1') != '1':
        raise SystemExit(1)
    if '--format' in args:
        print(images.get(args[-1], '<no value>'))
    raise SystemExit(0)
if args[0] == 'build' or args[:2] == ['buildx', 'build']:
    context = pathlib.Path(args[-1])
    driver = context / 'llvm-project/utils/ppe42/build-toolchain.sh'
    assert driver.read_text() == pathlib.Path(os.environ['EXPECTED_DRIVER']).read_text()
    assert (driver.parent / 'toolchain-environment.sh').read_text() == pathlib.Path(os.environ['EXPECTED_DRIVER']).with_name('toolchain-environment.sh').read_text()
    assert os.access(driver.parent / 'toolchain-environment.sh', os.X_OK)
    if args[args.index('--target') + 1] == 'toolchain':
        assert (context / 'toolchain/bin/clang').exists()
        assert (context / 'toolchain/bin/clang++').is_symlink()
        assert not (context / 'toolchain/.git').exists()
        assert not (context / 'toolchain/build').exists()
        if 'DEPENDENCY_IMAGE=sbe-forge-dev:latest' in args:
            recipe = pathlib.Path(args[args.index('--file') + 1]).read_text()
            assert 'FROM ${DEPENDENCY_IMAGE} AS toolchain' in recipe
            assert 'FROM fedora:' not in recipe
            assert 'prepare-tensorflow' not in recipe
            assert 'dnf clean' not in recipe
            assert 'COPY toolchain/' in recipe
            assert 'enable-ml-inliner=release' in recipe
with open(os.environ['RECORD'], 'a') as log:
    log.write(json.dumps({'kind': 'docker', 'args': args}) + '\\n')
if args[0] == 'build' or args[:2] == ['buildx', 'build']:
    if os.environ.get('FAIL_CONTAINER_BUILD'):
        raise SystemExit(int(os.environ['FAIL_CONTAINER_BUILD']))
    if args[args.index('--target') + 1] == 'dependencies':
        label = args[args.index('--label') + 1]
        assert label.startswith('io.sbe-forge.dependencies.sha256=')
        images[args[args.index('--tag') + 1]] = label.split('=', 1)[1]
        image_state.write_text(json.dumps(images))
if args[0] == 'run':
    sys.exit(int(os.environ.get('FAIL_CONTAINER_RUN', '0')))
''')
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith('SBE_LLVM_') and k not in ('BUILD_DIR', 'PACKAGE_DIR')}
        self.env.update(PATH=str(self.bin) + ':' + os.environ['PATH'],
                        RECORD=str(self.root / 'record'), EXPECTED_DRIVER=str(driver))

    def program(self, path, code):
        path.write_text('#!' + sys.executable + '\n' + code)
        path.chmod(0o755)

    def run_dev(self, *args, expect=0, extra_env=None, script='dev.sh'):
        result = subprocess.run(['bash', '--noprofile', '--norc', str(self.forge / 'scripts' / script), *args],
                                cwd=self.root, env=dict(self.env, **(extra_env or {})),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)
        record = self.root / 'record'
        return [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []

    def native(self, *args, **kwargs):
        return self.run_dev('--native', '--llvm-source', str(self.source), *args, **kwargs)

    def test_all_runs_compiler_then_firmware(self):
        events = self.native('--', '-DTEST_FLAG=a b')
        self.assertEqual([e['kind'] for e in events], ['entry-tests', 'driver', 'firmware', 'driver'])
        self.assertEqual(events[1]['args'], ['build-test', '-DTEST_FLAG=a b'])
        self.assertEqual(events[2]['install'], str(self.forge / 'build/toolchain'))
        self.assertEqual(events[3]['args'], ['archive'])

    def test_each_compiler_phase_uses_candidate_without_submodule_update(self):
        for phase in ('deps', 'prepare', 'prepare-tensorflow', 'prepare-model', 'configure', 'build-deps', 'build', 'build-test', 'runtime', 'stage', 'check', 'archive', 'test-unit', 'test-compiler', 'test-package', 'host', 'cache-start', 'cache-report'):
            with self.subTest(phase=phase):
                events = self.native('--phase', phase)
                self.assertEqual(events[-1]['args'], [phase])
                self.assertEqual(events[-1]['source'], str(self.source))

    def test_release_fetch_does_not_require_an_llvm_checkout(self):
        events = self.run_dev('--native', '--phase', 'fetch')
        self.assertEqual([e['kind'] for e in events], ['fetch'])

    def test_firmware_does_not_require_llvm_sources(self):
        self.assertEqual([e['kind'] for e in self.run_dev('--native', '--phase', 'firmware')], ['firmware'])

    def test_ci_paths_and_explicit_overrides(self):
        events = self.native('--phase', 'configure', extra_env={'BUILD_DIR': 'cache/compiler', 'PACKAGE_DIR': 'package/tools'})
        self.assertEqual(events[0]['build'], str(self.root / 'cache/compiler'))
        self.assertEqual(events[0]['install'], str(self.root / 'package/tools'))
        events = self.native('--phase', 'check', '--install-dir', 'my tools')
        self.assertEqual(events[-1]['install'], str(self.root / 'my tools'))

    def test_parent_path_override_is_normalized_before_mounting(self):
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'check',
                              '--build-dir', 'forge checkout/../outside build')
        run = events[-1]['args']
        expected = str(self.root / 'outside build')
        self.assertIn(expected + ':' + expected + ':Z', run)
        self.assertEqual(run[run.index('--build-dir') + 1], expected)

    def test_test_phase_runs_entry_compiler_package_and_firmware_checks(self):
        events = self.native('--phase', 'test')
        self.assertEqual([e['kind'] for e in events], ['entry-tests', 'driver', 'firmware'])
        self.assertEqual(events[1]['args'], ['test'])

    def test_entry_tests_do_not_require_an_llvm_checkout(self):
        events = self.run_dev('--native', '--phase', 'test-entrypoint')
        self.assertEqual([e['kind'] for e in events], ['entry-tests'])

    def test_expected_architecture_is_forwarded(self):
        events = self.native('--phase', 'host', '--expect-arch', 'arm64')
        self.assertEqual(events[0]['expected_arch'], 'arm64')

    def test_entry_and_firmware_checks_load_the_shared_environment(self):
        helper = self.source / 'utils/ppe42/toolchain-environment.sh'
        helper.write_text('initialize() { export PPE42_TEST_ENVIRONMENT=loaded; }\n')
        events = self.native()
        self.assertEqual(events[0]['host_environment'], 'loaded')
        self.assertEqual(events[-2]['host_environment'], 'loaded')

    def test_firmware_failure_prevents_archive_creation(self):
        args = ('--toolchain-image', 'ppe42:local') if sys.platform.startswith('linux') else ()
        events = self.native(*args, extra_env={'FAIL_FIRMWARE': '23'}, expect=23)
        self.assertEqual([e['kind'] for e in events], ['entry-tests', 'driver', 'firmware'])
        self.assertFalse(any(e['args'] == ['archive'] for e in events))

    def test_failure_stops_before_firmware(self):
        events = self.native(extra_env={'FAIL_CODE': '19'}, expect=19)
        self.assertEqual([e['kind'] for e in events], ['entry-tests', 'driver'])

    def test_container_builds_selected_driver_and_calls_native_dev(self):
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'check')
        self.assertEqual([e['kind'] for e in events], ['docker', 'docker'])
        build, run = [e['args'] for e in events]
        self.assertFalse(Path(build[-1]).exists(), 'temporary build context was not cleaned')
        self.assertIn(str(self.source) + ':' + str(self.source) + ':Z', run)
        self.assertIn('/workspace/scripts/dev.sh', run)
        self.assertEqual(run[run.index('--phase') + 1], 'check')
        self.assertEqual(run[run.index('--install-dir') + 1], '/workspace/build/toolchain')
        self.assertIn('--native', run)
        self.assertIn('CCACHE_DIR=/workspace/build/llvm/ccache', run)

    def test_unchanged_container_runs_directly_without_building_an_image(self):
        args = ('--llvm-source', str(self.source), '--phase', 'check')
        first = self.run_dev(*args)
        # Firmware and compiler changes do not alter the dependency environment.
        (self.forge / 'firmware').mkdir()
        (self.forge / 'firmware/example.c').write_text('int updated;\n')
        (self.source / 'backend.cpp').write_text('// compiler change\n')
        second = self.run_dev(*args)[len(first):]
        self.assertEqual([e['args'][0] for e in second], ['run'])

    def test_changed_container_inputs_rebuild_before_running(self):
        args = ('--llvm-source', str(self.source), '--phase', 'check')
        previous = len(self.run_dev(*args))
        for path in (self.forge / 'Dockerfile',
                     self.source / 'utils/ppe42/toolchain-environment.sh',
                     self.source / 'utils/ppe42/build-toolchain.sh'):
            with self.subTest(path=path):
                with path.open('a') as stream:
                    stream.write('\n# dependency input changed\n')
                # Put the Dockerfile edit in its dependency stage.
                if path.name == 'Dockerfile':
                    path.write_text('# dependency input changed\n' + path.read_text())
                events = self.run_dev(*args)
                self.assertEqual([e['args'][0] for e in events[previous:]], ['build', 'run'])
                previous = len(events)
        for changed in (('--base-image', 'fedora:44'), ('--host-compiler', 'clang')):
            with self.subTest(changed=changed):
                # Restore the defaults so each option independently invalidates.
                previous = len(self.run_dev(*args))
                events = self.run_dev(*args, *changed)
                self.assertEqual([e['args'][0] for e in events[previous:]], ['build', 'run'])
                previous = len(events)

    def test_removed_dependency_image_is_rebuilt_even_with_prior_fingerprint(self):
        args = ('--llvm-source', str(self.source), '--phase', 'check')
        first = self.run_dev(*args)
        second = self.run_dev(*args, extra_env={'MOCK_DEP_IMAGE_PRESENT': '0'})[len(first):]
        self.assertEqual([e['args'][0] for e in second], ['build', 'run'])

    def test_explicit_buildx_cache_options_still_run_builder(self):
        args = ('--llvm-source', str(self.source), '--phase', 'check')
        first = self.run_dev(*args)
        second = self.run_dev(*args, '--cache-to', 'type=gha,scope=deps')[len(first):]
        self.assertEqual(second[0]['args'][:3], ['buildx', 'build', '--load'])
        self.assertEqual(second[1]['args'][0], 'run')

    def test_failed_dependency_build_stops_before_container_run(self):
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'check',
                              extra_env={'FAIL_CONTAINER_BUILD': '23'}, expect=23)
        self.assertEqual([e['args'][0] for e in events], ['build'])

    def staged_toolchain(self, host='linux-x86_64'):
        stage = self.forge / 'build/toolchain'
        (stage / 'bin').mkdir(parents=True)
        for name in ('clang', 'ld.lld', 'lldb'):
            self.program(stage / 'bin' / name, '')
        (stage / 'bin/clang++').symlink_to('clang')
        (stage / 'manifest.json').write_text(json.dumps({'host': host}))
        return stage

    def test_image_phase_exports_existing_toolchain_without_building_llvm(self):
        self.staged_toolchain()
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'image',
                              '--toolchain-image', 'ppe42:local')
        self.assertEqual([e['kind'] for e in events], ['docker'])
        args = events[0]['args']
        self.assertEqual(args[args.index('--target') + 1], 'toolchain')
        self.assertEqual(args[args.index('--tag') + 1], 'ppe42:local')
        self.assertFalse(Path(args[-1]).exists())

    def test_podman_export_reuses_local_image_without_pulling_or_installing(self):
        self.staged_toolchain()
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'image',
                              '--toolchain-image', 'ppe42:local',
                              extra_env={'MOCK_PODMAN': '1'})
        self.assertEqual(len(events), 1)
        args = events[0]['args']
        self.assertIn('--pull=never', args)
        self.assertIn('--layers', args)
        self.assertIn('DEPENDENCY_IMAGE=sbe-forge-dev:latest', args)

    def test_image_phase_prepares_missing_dependency_image_once(self):
        self.staged_toolchain()
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'image',
                              '--toolchain-image', 'ppe42:local',
                              extra_env={'MOCK_DEP_IMAGE_PRESENT': '0'})
        self.assertEqual([e['args'][e['args'].index('--target') + 1] for e in events],
                         ['dependencies', 'toolchain'])
        self.assertIn('DEPENDENCY_IMAGE=sbe-forge-dev:latest', events[-1]['args'])

    def test_container_export_runs_after_successful_build(self):
        self.staged_toolchain()
        events = self.run_dev('--llvm-source', str(self.source),
                              '--toolchain-image', 'ppe42:local')
        self.assertEqual([e['args'][0] for e in events], ['build', 'run', 'build'])
        self.assertEqual(events[-1]['args'][events[-1]['args'].index('--target') + 1],
                         'toolchain')
        self.assertNotIn('--toolchain-image', events[1]['args'])

    def test_failed_container_build_does_not_export_an_image(self):
        events = self.run_dev('--llvm-source', str(self.source),
                              '--toolchain-image', 'ppe42:local', expect=23,
                              extra_env={'FAIL_CONTAINER_RUN': '23'})
        self.assertEqual([e['args'][0] for e in events], ['build', 'run'])

    @unittest.skipUnless(sys.platform.startswith('linux'), 'native export builds a Linux toolchain')
    def test_native_export_runs_after_firmware_and_archive(self):
        self.staged_toolchain()
        events = self.native('--toolchain-image', 'ppe42:local')
        self.assertEqual([e['kind'] for e in events],
                         ['entry-tests', 'driver', 'firmware', 'driver', 'docker'])
        self.assertEqual(events[-2]['args'], ['archive'])

    def test_export_rejects_missing_or_darwin_toolchain_before_container_build(self):
        self.run_dev('--llvm-source', str(self.source), '--phase', 'image',
                     '--toolchain-image', 'ppe42:local', expect=1)
        self.staged_toolchain('darwin-arm64')
        self.assertEqual(self.run_dev('--llvm-source', str(self.source), '--phase', 'image',
                                     '--toolchain-image', 'ppe42:local', expect=1), [])

    def test_image_phase_supports_architecture_scoped_buildx_cache(self):
        self.staged_toolchain()
        events = self.run_dev('--llvm-source', str(self.source), '--phase', 'image',
                              '--toolchain-image', 'ppe42:local',
                              '--cache-from', 'type=gha,scope=ppe42-arm64',
                              '--cache-to', 'type=gha,scope=ppe42-arm64,mode=max')
        args = events[0]['args']
        self.assertEqual(args[:3], ['buildx', 'build', '--load'])
        self.assertIn('type=gha,scope=ppe42-arm64', args)
        self.assertIn('type=gha,scope=ppe42-arm64,mode=max', args)

    def test_invalid_arguments_fail_before_build(self):
        for args in (('--phase', 'invalid'), ('--phase',), ('--bogus',), ('--phase', 'check', '--', '-DFOO=ON'),
                     ('--phase', 'image'),
                     ('--phase', 'check', '--toolchain-image', 'ppe42:local'),
                     ('--engine', 'podman', '--cache-to', 'type=gha')):
            with self.subTest(args=args):
                self.assertEqual(self.run_dev(*args, expect=2), [])

    def test_help_does_not_need_checkout_or_container(self):
        self.assertEqual(self.run_dev('--help'), [])

    def test_legacy_ci_entry_uses_dev(self):
        events = self.run_dev('--phase', 'firmware', script='ci.sh')
        self.assertEqual([e['kind'] for e in events], ['firmware'])


if __name__ == '__main__':
    unittest.main()
