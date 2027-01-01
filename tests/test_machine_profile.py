"""Generate profiles against synthetic mounts. No privileged operations or real disks."""
import os
from pathlib import Path
import subprocess
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "hosts/nixos/prepare-profile.sh"


class MachineProfile(unittest.TestCase):
    def generate(self, *, firmware="efi", boot="/boot", loader="systemd-boot",
                 disk="", swapped=False, broken=False):
        script = SCRIPT.read_text().split('if [[ ${BASH_SOURCE')[0]
        script = (script.replace("-d /sys/firmware/efi", "1 == " + ("1" if firmware == "efi" else "0"))
                  .replace("-e /run/current-system", "1 == 1")
                  .replace("-r /proc/driver/nvidia/version", "1 == 0"))
        root, esp = ('part2','part1') if swapped else ('part1','part2')
        profile = '{ ... }: {\n' + f'fileSystems."/" = {{ device = "/dev/disk/by-test/{root}"; }};\n'
        if firmware == "efi":
            profile += f'fileSystems."{boot}" = {{ device = "/dev/disk/by-test/{esp}"; }};\n'
        profile += 'swapDevices = [ { device = "/dev/disk/by-test/part3"; } ];\n}'
        script += """
uname() { echo x86_64; }
getent() { echo 'alex:x:1001:100::/home/alex:/bin/sh'; }
id() { echo 'users wheel'; }
hostname() { echo workstation; }
grep() { [[ $2 == "install-$test_loader" ]]; }
lsblk() { echo disk; }
stable_device() {
  [[ $broken == no ]] || return 1
  echo "/dev/disk/by-id/fake-${1##*/}"
}
findmnt() {
  if [[ $3 == / ]]; then echo '/dev/part1[/@]';
  elif [[ $3 == "$boot" ]]; then
    if [[ $5 == FSTYPE ]]; then echo vfat; else echo /dev/part2; fi
  else return 1; fi
}
nixos-generate-config() { echo "$profile"; }
prepare_profile alex "$disk"
"""
        return subprocess.run(["bash","-c",script], capture_output=True,text=True,
                              env=dict(PATH=os.environ["PATH"],boot=boot,test_loader=loader,disk=disk,profile=profile,
                                       broken="yes" if broken else "no"))

    def test_efi_layouts_and_grub(self):
        for mount in ("/boot","/boot/efi","/efi"):
            for loader in ("systemd-boot","grub"):
                with self.subTest(mount=mount,loader=loader):
                    result=self.generate(boot=mount,loader=loader)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertNotIn("by-test",result.stdout)
                    for number in (1,2,3):
                        self.assertIn(f"by-id/fake-part{number}",result.stdout)
                    self.assertIn(f'esp = "{mount}"',result.stdout)
                    self.assertIn('driver = "none"',result.stdout)
                    self.assertIn("uid = 1001",result.stdout)
                    expected="grub-efi" if loader=="grub" else loader
                    self.assertIn(f'loader = "{expected}"',result.stdout)

    def test_bios_requires_explicit_disk(self):
        self.assertNotEqual(self.generate(firmware="bios",boot="").returncode,0)
        result=self.generate(firmware="bios",boot="",disk="/dev/vda")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('loader = "grub-bios"',result.stdout)
        self.assertIn('by-id/fake-vda',result.stdout)

    def test_inconsistent_mounts_or_unsupported_boot_are_rejected(self):
        for kwargs in (dict(swapped=True),dict(broken=True),dict(loader="unknown"),dict(boot="/missing")):
            with self.subTest(kwargs=kwargs):
                result=self.generate(**kwargs)
                self.assertNotEqual(result.returncode,0)
                self.assertFalse(result.stdout)
