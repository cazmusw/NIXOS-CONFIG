//! Private, bounded source snapshots for read-only Nix queries. The input
//! allowlist is supplied by the *installed binary*, never the chosen project.
use super::{err, hash_copy, open_directory, project_files::openat, stamp, DIR, SNAPSHOT_LIMIT};
use std::collections::{BTreeMap, BTreeSet};
use std::ffi::CString;
use std::fs::{File, OpenOptions, Permissions};
use std::io;
use std::os::fd::{AsFd, AsRawFd};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Component, Path, PathBuf};
type Entries = BTreeMap<PathBuf, (u32, Option<[u8; 32]>)>;
fn audited(p: &Path) -> bool {
    matches!(
        p.to_str(),
        Some(
            ".gitignore"
                | ".github"
                | ".github/workflows"
                | ".github/workflows/mosaic-apps-package.yml"
                | "README.ru.md"
                | "VERIFICATION.txt"
                | "install.sh"
                | "restart-mosaic.sh"
                | "hosts/nixos/prepare-profile.sh"
                | "modules/compatibility/windows/README.md"
                | "modules/compatibility/windows-native/README.ru.md"
                | "modules/compatibility/windows-native/MANAGED.ru.md"
                | "modules/compatibility/proton-launch-rs/README.md"
        )
    ) || p.starts_with("docs")
        || p.starts_with("tests")
}
struct Policy {
    files: BTreeSet<PathBuf>,
    dirs: BTreeSet<PathBuf>,
}
impl Policy {
    fn new(names: &[String]) -> io::Result<Self> {
        let mut files = BTreeSet::new();
        let mut dirs = BTreeSet::new();
        for n in names {
            let p = Path::new(n);
            if p.as_os_str().is_empty()
                || n.split('/').any(|c| matches!(c, "" | "." | ".."))
                || p.components().any(|c| !matches!(c, Component::Normal(_)))
                || !files.insert(p.to_owned())
            {
                return Err(err(libc::EINVAL));
            }
            dirs.extend(p.ancestors().skip(1).map(Path::to_owned));
        }
        if files.iter().any(|p| dirs.contains(p))
            || !["flake.nix", "flake.lock", "settings/package-sources.json"]
                .iter()
                .all(|n| files.contains(Path::new(n)))
        {
            return Err(err(libc::EINVAL));
        }
        Ok(Self { files, dirs })
    }
}
struct Capture<'a> {
    policy: &'a Policy,
    entries: Entries,
    remaining: u64,
    out: Option<&'a Path>,
}
impl Capture<'_> {
    fn walk(&mut self, fd: &File, rel: &Path, depth: u8) -> io::Result<()> {
        if depth > 80 {
            return Err(err(libc::E2BIG));
        }
        let dm = fd.metadata()?;
        let here = PathBuf::from(format!("/proc/self/fd/{}", fd.as_raw_fd()));
        for ent in std::fs::read_dir(&here)? {
            let ent = ent?;
            let os = ent.file_name();
            let n = os.to_str().ok_or_else(|| err(libc::EINVAL))?;
            if matches!(
                n,
                ".git" | ".idea" | "__pycache__" | ".pytest_cache" | ".mypy_cache" | ".direnv"
            ) {
                continue;
            }
            if n.chars().any(|c| c.is_control()) {
                return Err(err(libc::EINVAL));
            }
            let p = rel.join(n);
            let meta = std::fs::symlink_metadata(here.join(n))?;
            if depth == 0
                && meta.file_type().is_symlink()
                && (n == "result"
                    || n.strip_prefix("result-")
                        .is_some_and(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit())))
            {
                continue;
            }
            let file = self.policy.files.contains(&p);
            let dir = self.policy.dirs.contains(&p);
            if !(file || dir || audited(&p)) || file && !meta.is_file() || dir && !meta.is_dir() {
                return Err(err(libc::EINVAL));
            }
            if self.entries.len() >= 50000 {
                return Err(err(libc::EFBIG));
            }
            let name = CString::new(n).map_err(|_| err(libc::EINVAL))?;
            let t = self.out.filter(|_| file || dir).map(|d| d.join(&p));
            let mode = meta.mode() & 0o7777;
            if meta.is_dir() {
                let sub = openat(fd, &name, DIR | libc::O_RDONLY)?;
                if stamp(&sub.metadata()?) != stamp(&meta) {
                    return Err(err(libc::ESTALE));
                }
                self.entries.insert(p.clone(), (mode, None));
                if let Some(t) = &t {
                    std::fs::create_dir(t)?
                }
                self.walk(&sub, &p, depth + 1)?;
                if let Some(t) = t {
                    std::fs::set_permissions(t, Permissions::from_mode(mode & 0o777))?
                }
            } else if meta.is_file() {
                if file && meta.nlink() != 1 {
                    return Err(err(libc::EMLINK));
                }
                let src = openat(fd, &name, libc::O_RDONLY | libc::O_NONBLOCK)?;
                if stamp(&src.metadata()?) != stamp(&meta) {
                    return Err(err(libc::ESTALE));
                }
                let dest = t
                    .as_ref()
                    .map(|t| {
                        OpenOptions::new()
                            .write(true)
                            .create_new(true)
                            .mode(0o600)
                            .open(t)
                    })
                    .transpose()?;
                let (len, digest) =
                    hash_copy(src.as_fd(), dest.as_ref().map(AsFd::as_fd), self.remaining)?;
                self.remaining -= len;
                if stamp(&src.metadata()?) != stamp(&meta) {
                    return Err(err(libc::ESTALE));
                }
                if let Some(d) = dest {
                    d.set_permissions(Permissions::from_mode(mode & 0o777))?
                }
                self.entries.insert(p, (mode, Some(digest)));
            } else {
                return Err(err(libc::EINVAL));
            }
        }
        if stamp(&fd.metadata()?) != stamp(&dm) {
            return Err(err(libc::ESTALE));
        }
        Ok(())
    }
}
fn capture(fd: &File, policy: &Policy, out: Option<&Path>) -> io::Result<Entries> {
    let mut c = Capture {
        policy,
        entries: BTreeMap::new(),
        remaining: SNAPSHOT_LIMIT,
        out,
    };
    c.walk(fd, Path::new(""), 0)?;
    if !["flake.nix", "flake.lock", "settings/package-sources.json"]
        .iter()
        .all(|n| c.entries.contains_key(Path::new(n)))
    {
        return Err(err(libc::ENOENT));
    }
    Ok(c.entries)
}
pub struct Snapshot {
    root: PathBuf,
    identity: (u64, u64),
    tmp: tempfile::TempDir,
    policy: Policy,
    baseline: Entries,
    staged: Entries,
}
impl Snapshot {
    pub fn capture(root: &Path, trusted_inputs: &[String]) -> io::Result<Self> {
        if unsafe { libc::geteuid() } == 0 {
            return Err(err(libc::EPERM));
        }
        let source = File::from(open_directory(root)?);
        let m = source.metadata()?;
        let policy = Policy::new(trusted_inputs)?;
        let temp = std::env::temp_dir().canonicalize()?;
        if temp.starts_with(root) || temp.starts_with("/etc/nixos") {
            return Err(err(libc::EPERM));
        }
        let tmp = tempfile::Builder::new()
            .prefix("mosaic-source-")
            .permissions(Permissions::from_mode(0o700))
            .tempdir_in(temp)?;
        let baseline = capture(&source, &policy, Some(tmp.path()))?;
        let staged = baseline
            .iter()
            .filter(|(p, _)| policy.files.contains(*p) || policy.dirs.contains(*p))
            .map(|(p, (m, h))| (p.clone(), (m & 0o777, *h)))
            .collect();
        let s = Self {
            root: root.to_owned(),
            identity: (m.dev(), m.ino()),
            tmp,
            policy,
            baseline,
            staged,
        };
        s.verify()?;
        Ok(s)
    }
    pub fn path(&self) -> &Path {
        self.tmp.path()
    }
    pub fn verify(&self) -> io::Result<()> {
        let src = File::from(open_directory(&self.root)?);
        let m = src.metadata()?;
        if (m.dev(), m.ino()) != self.identity
            || capture(&src, &self.policy, None)? != self.baseline
            || capture(
                &File::from(open_directory(self.path())?),
                &self.policy,
                None,
            )? != self.staged
        {
            return Err(err(libc::ESTALE));
        }
        Ok(())
    }
}
