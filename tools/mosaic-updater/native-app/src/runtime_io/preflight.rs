//! Explicitly saved inputs only. A Checked value uniquely owns its private
//! immutable snapshot and GC link; dropping it discards the handle. No API in
//! this module accepts an executable, profile switch, activation, or output path.
use super::*;
use std::sync::atomic::{AtomicBool, Ordering};
const TOP: &str = "path:.#nixosConfigurations.nixos.config.system.build.toplevel";
pub struct Checked {
    stage: Snapshot,
    drv: String,
    out: String,
    count: usize,
    built: bool,
}
fn nix(stage: &Snapshot, args: &[&str], max: u64, cancel: &AtomicBool) -> Result<String> {
    let mut a = NIX.to_vec();
    a.extend_from_slice(args);
    command::run_cancel(
        "nix",
        &a,
        Some(stage.path()),
        Duration::from_secs(max),
        cancel,
    )
}
fn path(raw: &str, drv: bool) -> Result<String> {
    let s = raw.trim();
    let n = s.strip_prefix("/nix/store/").unwrap_or("");
    let (h, k) = n.split_once('-').ok_or("invalid Nix output")?;
    if h.len() != 32
        || !h
            .bytes()
            .all(|c| b"0123456789abcdfghijklmnpqrsvwxyz".contains(&c))
        || k.is_empty()
        || !k
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"+._?=-".contains(&c))
        || k.ends_with(".drv") != drv
    {
        return Err("invalid Nix result path".into());
    }
    Ok(s.into())
}
impl Checked {
    pub fn check(root: &Path, expected_manifest: &[u8], cancel: &AtomicBool) -> Result<Self> {
        if cancel.load(Ordering::Acquire) {
            return Err("cancelled".into());
        }
        let stage = snapshot(root)?;
        let current = mosaic_updater_storage::project_files::read_manifest(stage.path())
            .map_err(|_| "missing saved manifest")?;
        if current != expected_manifest {
            return Err("manifest is not the saved revision".into());
        }
        // The lightweight parser alone is not operational validation. Use the
        // installed schema and this snapshot's pinned channels, never schema or
        // channel metadata supplied by the selected project at runtime.
        let lock = mosaic_updater_storage::project_files::read_lock(stage.path())
            .map_err(|_| "missing snapshot lock")?;
        let project = mosaic_updater_core::project::Project::parse(&current)?.with_lock(&lock)?;
        let validated = project.checked_content(
            include_bytes!("../../../resources/package-sources.schema.json"),
            stage.path(),
        )?;
        if validated != current {
            return Err("validation changed the saved manifest".into());
        }
        verify(&stage)?;
        let catalog = nix(
            &stage,
            &[
                "eval",
                "--json",
                "--no-update-lock-file",
                "--no-write-lock-file",
                "path:.#mosaicUpdaterCatalog",
            ],
            180,
            cancel,
        )?;
        let count = serde_json::from_str::<V>(&catalog)
            .ok()
            .and_then(|v| v.as_object().map(Map::len))
            .ok_or("invalid catalogue")?;
        let mut read = Vec::new();
        for (suffix, is_drv) in [(".drvPath", true), (".outPath", false)] {
            let target = format!("{TOP}{suffix}");
            read.push(path(
                &nix(
                    &stage,
                    &[
                        "eval",
                        "--raw",
                        "--no-update-lock-file",
                        "--no-write-lock-file",
                        &target,
                    ],
                    180,
                    cancel,
                )?,
                is_drv,
            )?);
        }
        verify(&stage)?;
        if cancel.load(Ordering::Acquire) {
            return Err("cancelled".into());
        }
        Ok(Self {
            stage,
            drv: read.remove(0),
            out: read.remove(0),
            count,
            built: false,
        })
    }
    pub fn derivation(&self) -> &str {
        &self.drv
    }
    pub fn result_path(&self) -> &str {
        &self.out
    }
    pub fn catalog_count(&self) -> usize {
        self.count
    }
    pub fn build(&mut self, cancel: &AtomicBool) -> Result<String> {
        if cancel.load(Ordering::Acquire) {
            return Err("cancelled".into());
        }
        verify(&self.stage)?;
        let link = self.stage.path().join("result");
        if self.built {
            if fs::read_link(&link).ok().as_deref() != Some(Path::new(&self.out)) {
                return Err("previous build link lost".into());
            }
            return Ok(self.out.clone());
        }
        if fs::symlink_metadata(&link).is_ok() {
            return Err("unexpected result link".into());
        }
        let actual = nix(
            &self.stage,
            &[
                "build",
                "--no-update-lock-file",
                "--no-write-lock-file",
                "--print-out-paths",
                "--out-link",
                link.to_str().ok_or("invalid GC root")?,
                "--max-jobs",
                "1",
                "--cores",
                "1",
                TOP,
            ],
            3600,
            cancel,
        )?;
        if path(&actual, false)? != self.out
            || fs::read_link(&link).ok().as_deref() != Some(Path::new(&self.out))
        {
            return Err("build result does not match verified output".into());
        }
        verify(&self.stage)?;
        if cancel.load(Ordering::Acquire) {
            return Err("cancelled".into());
        }
        self.built = true;
        Ok(self.out.clone())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_store_paths_only() {
        let p = "/nix/store/00000000000000000000000000000000-system";
        assert_eq!(path(p, false).unwrap(), p);
        assert!(path(p, true).is_err());
        assert!(path(&(p.to_owned() + ".drv"), true).is_ok());
        for s in [
            "../secret",
            "/tmp/foo",
            "/nix/store/foo",
            "/nix/store/00000000000000000000000000000000-tricky/dir",
            "/nix/store/00000000000000000000000000000000-login\ninjected",
        ] {
            assert!(path(s, false).is_err())
        }
    }
    #[test]
    fn cancelled_never_spawns() {
        let flag = AtomicBool::new(true);
        assert_eq!(
            command::run_cancel("surely-not-installed", &[], None, Duration::ZERO, &flag),
            Err("cancelled".into())
        );
    }
}
#[cfg(test)]
mod entry_tests {
    use super::*;
    use std::os::unix::fs::PermissionsExt;
    #[test]
    fn exact_checked_to_build_contract() {
        // Set PATH only in a dedicated sub-process; never race other tests.
        let me = std::env::current_exe().unwrap();
        let dir = tempfile::tempdir().unwrap();
        let project = dir.path().join("project");
        let bin = dir.path().join("bin");
        fs::create_dir_all(project.join("settings")).unwrap();
        fs::create_dir(&bin).unwrap();
        fs::write(
            project.join("settings/package-sources.json"),
            br#"{"formatVersion":2,"applications":{"alpha":{"type":"package","source":"nixpkgs-fixture","group":"apps"}}}"#,
        )
        .unwrap();
        fs::write(project.join("flake.nix"), "{}").unwrap();
        fs::write(
            project.join("flake.lock"),
            br#"{"nodes":{"root":{"inputs":{"nixpkgs-fixture":"nixpkgs"}},"nixpkgs":{"locked":{"type":"github","owner":"NixOS","repo":"nixpkgs","rev":"0000000000000000000000000000000000000000","narHash":"sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="},"original":{"type":"github","owner":"NixOS","repo":"nixpkgs"}}},"root":"root","version":7}"#,
        )
        .unwrap();
        let script = bin.join("nix");
        let sh = command::program("sh").unwrap();
        let ln = command::program("ln").unwrap();
        std::os::unix::fs::symlink(ln, bin.join("ln")).unwrap();
        fs::write(&script,r#"#!@@SH@@
set -eu
: > "${0%/*}/spawned"
[ -z "${NIX_CONFIG:-}" ] && [ -z "${MOCK_PROJECT:-}" ] || exit 10
case " $* " in
 *' --option accept-flake-config false --option allow-import-from-derivation false --option pure-eval true '*) ;;
 *) exit 11;;
esac
out=/nix/store/00000000000000000000000000000000-system
case "$*" in
 *mosaicUpdaterCatalog) printf '{"alpha":{}}';;
 *.drvPath) printf %s "$out.drv";;
 *.outPath) printf %s "$out";;
 *' build '*)
 while [ "$1" != --out-link ]; do shift; done; shift; ln -s "$out" "$1"
 if [ -f "${0%/*}/wrong" ]; then printf %s "$out-wrong"; else printf %s "$out"; fi;;
 *) exit 3;;
esac
"#.replace("@@SH@@",sh.to_str().unwrap())).unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o700)).unwrap();
        let status = std::process::Command::new(me)
            .args([
                "--exact",
                "runtime_io::preflight::entry_tests::controlled_child",
                "--ignored",
                "--nocapture",
            ])
            .env("MOCK_PROJECT", &project)
            .env("PATH", &bin)
            .env("NIX_CONFIG", "forbidden-test-value")
            .status()
            .unwrap();
        assert!(status.success());
        assert_eq!(fs::read(bin.join("done")).unwrap(), b"ok");
    }
    #[test]
    #[ignore = "entered only by exact_checked_to_build_contract in a private environment"]
    fn controlled_child() {
        let project = std::path::PathBuf::from(std::env::var_os("MOCK_PROJECT").unwrap());
        let file = project.join("settings/package-sources.json");
        let b = fs::read(&file).unwrap();
        let stop = AtomicBool::new(false);
        let spawned = project.parent().unwrap().join("bin/spawned");
        assert!(Checked::check(&project, b"stale", &stop).is_err());
        assert!(!spawned.exists());
        // Both records pass Project::parse's format/type shape validation. The
        // installed schema and lock-derived source checks must reject them before
        // any subprocess, even when an apparently valid provider is available.
        for invalid in [
            br#"{"formatVersion":2,"applications":{"a":{"type":"archive","release":{"version":"1","url":"https://example.invalid/a","hash":true,"buildNumber":"1"}}}}"#.as_slice(),
            br#"{"formatVersion":2,"applications":{"a":{"type":"package","source":"unknown-fixture","group":"apps"}}}"#.as_slice(),
        ] {
            assert!(mosaic_updater_core::project::Project::parse(invalid).is_ok());
            fs::write(&file, invalid).unwrap();
            let rejected = Checked::check(&project, invalid, &stop).is_err();
            assert!(rejected && !spawned.exists(), "invalid saved document reached Nix");
        }
        fs::write(&file, &b).unwrap();
        let mut x = Checked::check(&project, &b, &stop).unwrap();
        assert!(spawned.exists());
        assert_eq!(x.catalog_count(), 1);
        assert_eq!(x.build(&stop).unwrap(), x.result_path());
        assert!(x.build(&stop).is_ok());
        drop(x);
        assert!(!project.join("result").exists());
        let mut x = Checked::check(&project, &b, &stop).unwrap();
        fs::write(project.parent().unwrap().join("bin/wrong"), "").unwrap();
        assert!(x.build(&stop).unwrap_err().contains("does not match"));
        let mut x = Checked::check(&project, &b, &stop).unwrap();
        fs::write(file, b.iter().copied().chain([b' ']).collect::<Vec<_>>()).unwrap();
        assert!(x.build(&stop).unwrap_err().contains("changed"));
        fs::write(project.parent().unwrap().join("bin/done"), b"ok").unwrap();
    }
}
