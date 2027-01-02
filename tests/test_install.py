"""Run the real installer against a temporary /etc and simulated Nix commands."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest

INSTALLER = Path(__file__).resolve().parents[1] / 'install.sh'

class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='nixos install test ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.etc = self.root / 'etc'
        self.etc.mkdir()
        self.target = self.etc / 'nixos'
        self.target.mkdir()
        (self.target / 'old.nix').write_text('old settings')
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'flake.nix').write_text('{}')
        (self.source / 'flake.lock').write_text('{}')
        (self.source / 'new.nix').write_text('new settings')
        profile = self.source / 'hosts/nixos'
        profile.mkdir(parents=True)
        (profile / 'hardware-configuration.nix').write_text('portable template')
        (profile / 'prepare-profile.sh').write_text(
            'exit_code=${PROFILE_FAILURE:-0}\n'
            'echo "scanned $1 $2"\nexit "$exit_code"\n')
        script = INSTALLER.read_text().replace('ETC_DIR=/etc', f'ETC_DIR={shlex_quote(str(self.etc))}').replace('LOCK_FILE=/run/nixos-config-install.lock', f'LOCK_FILE={shlex_quote(str(self.root / "lock"))}')
        script = script.replace('runtime="/run/user/', 'runtime="$TEST_RUNTIME/')
        (self.source / 'install.sh').write_text(script)
        shutil.copy(INSTALLER.with_name('restart-mosaic.sh'), self.source)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=str(self.bin)+':'+os.environ['PATH'], TEST_LOG=str(self.root / 'commands'), TMPDIR=str(self.root), SUDO_USER="", XDG_DATA_HOME=str(self.root / 'data'))
        self.runtime = self.root / 'runtime' / '0'
        self.runtime.mkdir(parents=True)
        self.env['TEST_RUNTIME'] = str(self.runtime.parent)
        self.system = self.root / 'system'
        (self.system / 'sw/bin').mkdir(parents=True)
        self.env['TEST_SYSTEM'] = str(self.system)
        for name in ('mosaic-services', 'mosaic-shell'):
            (self.system / 'sw/bin' / name).touch(mode=0o755)
        self.command('id', 'if [[ "$1" == -nu ]]; then echo desktop-test-user; else echo 0; fi')
        self.command('chown', 'exit 0')
        self.command('nix', 'printf "build\\n" >> "$TEST_LOG"; printf "%s\\n" "$TEST_SYSTEM"; exit "${BUILD_FAILURE:-0}"')
        self.command('nixos-rebuild', 'printf "%s\\n" "$1" >> "$TEST_LOG"; exit "${ACTIVATION_FAILURE:-0}"')
        self.command('runuser', 'shift 3; exec "$@"')
        self.command('loginctl', r"""
case "$1" in
  list-sessions)
    if [[ -n ${DISPLAY_SESSIONS:-} ]]; then
      printf '3 1000 desktop-test-user seat0\n'
      if [[ "$DISPLAY_SESSIONS" == two ]]; then printf '5 1001 another-user seat1\n'; fi
    fi
    ;;
  show-session)
    if [[ "$2" == 3 ]]; then user=1000; else user=1001; fi
    printf 'User=%s\nActive=yes\nRemote=no\nType=wayland\nClass=user\n' "$user"
    ;;
esac
""")
        self.command('systemctl', r"""
shift
printf '%s\n' "$*" >> "$TEST_LOG"
case "$1" in
  is-active) exit "${INACTIVE:-0}" ;;
  show)
    unit=$4
    override="$XDG_RUNTIME_DIR/systemd/user/$unit.d/90-nixos-config-install.conf"
    case "$2" in
      --property=KillMode)
        if [[ "$unit" == "${UNSAFE_UNIT:-}" ]]; then
          printf 'control-group\n'
        else
          sed -n 's/^KillMode=//p' "$override"
        fi
        ;;
      --property=ExecStart)
        line=$(sed -n '/^ExecStart=:/p' "$override")
        if [[ -n "$line" ]]; then
          program=$(sed -n 's/^ExecStart=:"\([^"]*\)".*/\1/p' <<< "$line")
          args=$(sed -n 's/.* _ "\([^"]*\)" "\([^"]*\)"$/\1 \2/p' <<< "$line")
          printf '{ path=%s ; argv[]=%s ... %s ; ... }\n' "$program" "$program" "$args"
        else
          command=$(sed -n 's/^ExecStart="\(.*\)"$/\1/p' "$override")
          printf '{ path=%s ; ... }\n' "$command"
        fi
        ;;
      *) exit 99 ;;
    esac
    ;;
  daemon-reload|reload|restart) ;;
  *) exit 99 ;;
esac
""")

    def command(self, name, body):
        p = self.bin / name
        p.write_text('#!/usr/bin/env bash\n'+body+'\n')
        p.chmod(0o755)

    def run_install(self, *args, **env):
        return subprocess.run(['bash', str(self.source / 'install.sh'), *args], env=self.env | env, capture_output=True, text=True, timeout=15)

    def test_profile_failure_prevents_build_or_activation(self):
        result = self.run_install(PROFILE_FAILURE='3')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'commands').exists())
        self.assertTrue((self.target / 'old.nix').exists())

    def test_profile_only_published_in_installed_snapshot(self):
        path = 'hosts/nixos/hardware-configuration.nix'
        result = self.run_install('--user','alex','--grub-device','/dev/vda')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.source/path).read_text(),'portable template')
        self.assertEqual((self.target/path).read_text().strip(),'scanned alex /dev/vda')

    def test_check_builds_without_changing_etc_or_activating(self):
        result = self.run_install('--check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.target / 'old.nix').read_text(), 'old settings')
        self.assertEqual((self.root / 'commands').read_text(), 'build\n')
        self.assertEqual(list(self.etc.iterdir()), [self.target])

    def test_success_installs_and_preserves_full_backup(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.target / 'new.nix').read_text(), 'new settings')
        self.assertFalse((self.target / 'old.nix').exists())
        backups = list(self.etc.glob('nixos.backup.*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / 'old.nix').read_text(), 'old settings')
        self.assertEqual((self.root / 'commands').read_text(), 'build\nswitch\n')

    def start_user_bus(self):
        bus = socket.socket(socket.AF_UNIX)
        self.addCleanup(bus.close)
        bus.bind(str(self.runtime / 'bus'))

    def test_only_mosaic_units_are_restarted_with_process_kill_mode(self):
        self.start_user_bus()
        result = self.run_install(SUDO_USER='desktop-test-user')
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = (self.root / 'commands').read_text().splitlines()
        self.assertEqual(commands[:2], ['build', 'switch'])
        self.assertEqual(
            [command for command in commands if command.startswith('restart')],
            ['restart mosaic-services.service mosaic-shell.service'])
        self.assertEqual(commands.count('reload wayland-wm@labwc.desktop.service'), 1)
        self.assertEqual(commands.count('daemon-reload'), 1)
        for name in ('mosaic-shell', 'mosaic-services'):
            override = self.runtime / f'systemd/user/{name}.service.d/90-nixos-config-install.conf'
            self.assertIn('KillMode=process', override.read_text())
            self.assertIn(str(self.system / 'sw/bin' / name), override.read_text())

    def test_inactive_shell_leaves_desktop_services_alone(self):
        self.start_user_bus()
        result = self.run_install(SUDO_USER='desktop-test-user', INACTIVE='3')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / 'commands').read_text(), 'build\nswitch\nis-active --quiet wayland-wm@labwc.desktop.service\nis-active --quiet mosaic-shell.service\n')

    def test_root_install_refreshes_the_only_active_local_wayland_session(self):
        self.start_user_bus()
        result = self.run_install(SUDO_USER='root', DISPLAY_SESSIONS='one')
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = (self.root / 'commands').read_text().splitlines()
        self.assertEqual(commands[-1], 'restart mosaic-services.service mosaic-shell.service')

    def test_root_install_does_not_choose_between_two_active_sessions(self):
        self.start_user_bus()
        result = self.run_install(SUDO_USER='root', DISPLAY_SESSIONS='two')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('несколько активных сеансов', result.stdout)
        self.assertEqual((self.root / 'commands').read_text(), 'build\nswitch\n')

    def test_live_shell_gets_launcher_from_the_prepared_generation(self):
        self.start_user_bus()
        launcher_bin = self.root / 'sandbox launcher/bin'
        launcher_bin.mkdir(parents=True)
        launcher = launcher_bin / 'mosaic-umu-run'
        launcher.touch(mode=0o755)
        (self.system / 'sw/bin/mosaic-umu-run').symlink_to(launcher)
        result = self.run_install(SUDO_USER='desktop-test-user')
        self.assertEqual(result.returncode, 0, result.stderr)
        override = self.runtime / 'systemd/user/mosaic-shell.service.d/90-nixos-config-install.conf'
        self.assertIn(str(launcher_bin), override.read_text())
        self.assertIn('$1:$PATH', override.read_text())

    def test_files_icon_uses_boot_profile_and_closes_only_old_files_windows(self):
        self.start_user_bus()
        applications = self.system / 'sw/share/applications'
        applications.mkdir(parents=True)
        name = 'org.mosaic.Files.desktop'
        (applications / name).write_text('[Desktop Entry]\nType=Application\n')
        (self.system / 'sw/bin/mosaic-files').touch(mode=0o755)
        self.env['SYSTEM_READLINK'] = shutil.which('readlink')
        self.command('busctl', 'printf "u 99999999\\n"')
        self.command('readlink', r'''
if [[ "$*" == '-f -- /proc/99999999/exe' ]]; then
  echo /old/bin/mosaic-files
else
  exec "$SYSTEM_READLINK" "$@"
fi
''')
        self.command('shellctl', r'''
if [[ "$1" == windows ]]; then
  printf '1\t2\t"org.mosaic.Files"\ttrue\tfalse\n'
  printf '1\t3\t"firefox"\ttrue\tfalse\n'
else
  printf '%s\n' "$*" >> "$TEST_LOG"
fi
''')
        (self.system / 'sw/bin/shellctl').symlink_to(self.bin / 'shellctl')
        for _ in range(2):
            result = self.run_install(SUDO_USER='desktop-test-user')
            self.assertEqual(result.returncode, 0, result.stderr)
        launcher = self.root / 'data/applications' / name
        self.assertEqual(os.readlink(launcher),
                         '/nix/var/nix/profiles/system/sw/share/applications/' + name)
        closes = [line for line in (self.root / 'commands').read_text().splitlines()
                  if line.startswith('window close')]
        self.assertEqual(closes, ['window close 1 2', 'window close 1 2'])

    def test_unsafe_effective_kill_mode_aborts_live_restart(self):
        self.start_user_bus()
        result = self.run_install(
            SUDO_USER='desktop-test-user', UNSAFE_UNIT='mosaic-shell.service')
        self.assertNotEqual(result.returncode, 0)
        commands = (self.root / 'commands').read_text()
        self.assertNotIn('restart ', commands)
        self.assertEqual(commands.count('daemon-reload'), 2)
        self.assertFalse(list(self.runtime.rglob('*.conf')))
        self.assertTrue((self.target / 'new.nix').is_file())

    def test_build_failure_keeps_original_and_never_activates(self):
        result = self.run_install(BUILD_FAILURE='7')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.target / 'old.nix').read_text(), 'old settings')
        self.assertEqual(list(self.etc.iterdir()), [self.target])
        self.assertEqual((self.root / 'commands').read_text(), 'build\n')

    def test_activation_failure_restores_original_files(self):
        result = self.run_install(ACTIVATION_FAILURE='4')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.target / 'old.nix').read_text(), 'old settings')
        self.assertFalse((self.target / 'new.nix').exists())
        self.assertIn('switch --rollback', result.stderr)

    def test_first_install_without_existing_directory(self):
        shutil.rmtree(self.target)
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.target / 'new.nix').read_text(), 'new settings')
        self.assertEqual(list(self.etc.glob('nixos.backup.*')), [])

    def test_first_install_failure_keeps_failed_config_for_diagnosis(self):
        shutil.rmtree(self.target)
        result = self.run_install(ACTIVATION_FAILURE='4')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.target.exists())
        failed = list(self.etc.glob('nixos.failed.*/config/new.nix'))
        self.assertEqual(len(failed), 1)
        self.assertIn('switch --rollback', result.stderr)

    def test_missing_lockfile_fails_before_build(self):
        (self.source / 'flake.lock').unlink()
        result = self.run_install()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'commands').exists())
        self.assertTrue((self.target / 'old.nix').exists())

    def test_symlink_target_is_not_replaced(self):
        real = self.etc / 'real-config'
        self.target.rename(real)
        self.target.symlink_to(real)
        result = self.run_install()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual((real / 'old.nix').read_text(), 'old settings')

    def test_installing_from_etc_itself_keeps_working(self):
        shutil.copytree(self.source, self.target, dirs_exist_ok=True)
        result = subprocess.run(['bash', str(self.target / 'install.sh')], env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.target / 'new.nix').read_text(), 'new settings')

    def test_unknown_option_does_not_mutate_files(self):
        result = self.run_install('--bad-option')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'commands').exists())
        self.assertTrue((self.target / 'old.nix').exists())

def shlex_quote(value):
    import shlex
    return shlex.quote(value)

if __name__ == '__main__':
    unittest.main(verbosity=2)
