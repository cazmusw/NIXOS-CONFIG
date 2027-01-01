use mosaic_updater_storage::snapshot::Snapshot;
use std::{fs, os::unix::fs::symlink};
fn inputs() -> Vec<String> {
    ["flake.nix", "flake.lock", "settings/package-sources.json"]
        .map(str::to_string)
        .to_vec()
}
fn base() -> tempfile::TempDir {
    let t = tempfile::tempdir().unwrap();
    fs::create_dir(t.path().join("settings")).unwrap();
    for name in inputs() {
        fs::write(t.path().join(&name), name.as_bytes()).unwrap()
    }
    fs::create_dir(t.path().join("tests")).unwrap();
    fs::write(t.path().join("tests/fixture"), b"audit only").unwrap();
    t
}
#[test]
fn private_snapshot_exports_only_trusted_inputs() {
    let t = base();
    let s = Snapshot::capture(t.path(), &inputs()).unwrap();
    assert_eq!(
        fs::read(s.path().join("flake.lock")).unwrap(),
        b"flake.lock"
    );
    assert!(!s.path().join("tests").exists());
    s.verify().unwrap();
    fs::write(t.path().join("tests/fixture"), b"new").unwrap();
    assert!(s.verify().is_err());
}
#[test]
fn stale_staged_file_fails() {
    let t = base();
    let s = Snapshot::capture(t.path(), &inputs()).unwrap();
    fs::write(s.path().join("flake.lock"), b"other").unwrap();
    assert!(s.verify().is_err());
}
#[test]
fn unknown_files_and_links_never_exported() {
    let t = base();
    fs::write(t.path().join("personal.txt"), b"secret").unwrap();
    assert!(Snapshot::capture(t.path(), &inputs()).is_err());
    fs::remove_file(t.path().join("personal.txt")).unwrap();
    fs::remove_file(t.path().join("flake.lock")).unwrap();
    symlink("flake.nix", t.path().join("flake.lock")).unwrap();
    assert!(Snapshot::capture(t.path(), &inputs()).is_err());
    fs::remove_file(t.path().join("flake.lock")).unwrap();
    fs::hard_link(t.path().join("flake.nix"), t.path().join("flake.lock")).unwrap();
    assert!(Snapshot::capture(t.path(), &inputs()).is_err());
}

#[test]
fn candidate_readmes_are_audit_only_and_their_changes_invalidate() {
    let t = base();
    let mut allowed = inputs();
    let packages = [
        ("modules/compatibility/proton-launch-rs", "README.md"),
        ("modules/compatibility/windows-native", "README.ru.md"),
        ("modules/compatibility/windows-native", "MANAGED.ru.md"),
    ];
    for (dir, readme) in packages {
        let d = t.path().join(dir);
        fs::create_dir_all(&d).unwrap();
        fs::write(d.join("Cargo.toml"), b"package fixture").unwrap();
        fs::write(d.join(readme), b"not a build input").unwrap();
        let file = format!("{dir}/Cargo.toml");
        if !allowed.contains(&file) {
            allowed.push(file);
        }
    }
    for (dir, readme) in packages {
        let s = Snapshot::capture(t.path(), &allowed).unwrap();
        for (dir, readme) in packages {
            assert!(!s.path().join(dir).join(readme).exists());
            assert!(s.path().join(dir).join("Cargo.toml").is_file());
        }
        fs::write(t.path().join(dir).join(readme), b"changed notes").unwrap();
        assert!(s.verify().is_err());
    }
}
