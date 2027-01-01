"""InstallCheck uses the actual Store library via public storage/transaction adapters."""
import hashlib
import os
from pathlib import Path
import tempfile
import sys
import errno

sys.path.insert(0,str(Path(sys.argv[1]).resolve(strict=True)))
import native_runtime
import native_storage
import project_storage as storage
import project_transaction as transaction
from apps_catalog import project_input

library=native_runtime.STORAGE_LIBRARY
assert library and Path(library).is_absolute() and Path(library).is_file()
raw=b'{ "privatePrecision": 1.123456789012345678901234567890123456789 }\r\n'
with tempfile.TemporaryDirectory(prefix="mosaic-storage-test-") as name:
    root=Path(name)
    source=root/"проект";source.mkdir()
    (source/"settings").mkdir()
    file=source/"settings/package-sources.json"
    file.write_bytes(raw)
    (source/"flake.lock").write_text('{"nodes":{"root":{"inputs":{}}},"root":"root","version":7}')
    (source/"tests").mkdir(); (source/"tests"/"audit.py").write_text("audit only")
    copied=[]
    for mode in (None,library):
        native_runtime.STORAGE_LIBRARY=mode
        target=root/("native" if mode else "source")
        target.mkdir()
        # Existing callers may supply a relative working-copy path; normalize
        # only lexically, without resolving symlinks.
        cwd=Path.cwd()
        try:
            os.chdir(root)
            assert storage.read(source.name)==raw
        finally:
            os.chdir(cwd)
        assert project_input(source,"settings/package-sources.json")==raw
        try:
            project_input(source,"tools/mosaic-updater/packages.nix")
            raise AssertionError("optional absent catalog input")
        except FileNotFoundError: pass
        with storage.directory(source) as fd:
            data,identity=storage.read_at(fd)
            assert data==raw and identity.st_ino==file.stat().st_ino
        snapshot=transaction._capture(source,target)
        assert not (target/"tests").exists()
        assert (target/"settings/package-sources.json").read_bytes()==raw
        assert snapshot["settings/package-sources.json"].digest==hashlib.sha256(raw).hexdigest()
        assert file.read_bytes()==raw
        copied.append((snapshot,(target/"flake.lock").read_bytes()))
    assert copied[0]==copied[1]
    native_runtime.STORAGE_LIBRARY=library
    alias=root/"alias";alias.symlink_to(source,target_is_directory=True)
    try: storage.read(alias); raise AssertionError("symlink traversal")
    except storage.ModelError: pass
    # Hold a directory fd, then replace its path by an external symlink.
    # The Rust read must use the original pinned inode, not reopen the name.
    with storage.directory(source) as fd:
        detached=root/"detached"; (source/"settings").rename(detached)
        decoy=root/"decoy";decoy.mkdir();(decoy/"package-sources.json").write_text("other")
        (source/"settings").symlink_to(decoy,target_is_directory=True)
        assert storage.read_at(fd)[0]==raw
        assert (decoy/"package-sources.json").read_text()=="other"
        (source/"settings").unlink();detached.rename(source/"settings")
    with storage.directory(source) as fd:
        (source/"settings"/"hard").hardlink_to(file)
        try:
            storage.replace_at(fd,raw,b"{}")
            raise AssertionError("CAS accepted linked source")
        except storage.ModelError:
            pass
        (source/"settings"/"hard").unlink()
        assert file.read_bytes()==raw
    # Unknown untracked files cannot enter a native snapshot; no path to read
    # through them existed just because the hashing engine changed.
    unknown=source/"private";unknown.write_text("not to export")
    try:
        transaction._capture(source)
        raise AssertionError("unexpected source accepted")
    except transaction.TransactionError: pass
    try:
        project_input(source,"private")
        raise AssertionError("an unlisted path reached the native input reader")
    except ValueError: pass
    unknown.unlink()
    # Packaged missing library is fail-closed, not a request for Python fallback.
    native_runtime.STORAGE_LIBRARY=str(root/"missing.so")
    try: storage.read(source); raise AssertionError("silent fallback")
    except (OSError,storage.ModelError): pass
    finally: native_runtime.STORAGE_LIBRARY=library
    native_runtime.STORAGE_LIBRARY=str(root/"missing.so")
    try:
        try:
            project_input(source,"tools/mosaic-updater/packages.nix")
            raise AssertionError("catalog accepted missing backend")
        except FileNotFoundError: raise AssertionError("backend failure mistaken for missing input")
        except OSError as exc: assert exc.errno==errno.ENOSYS
    finally: native_runtime.STORAGE_LIBRARY=library
    assert file.read_bytes()==raw
print("Rust storage ABI: exact snapshot/digest, relative/non-link identity, hard-link CAS guard, private exclusion and no-fallback PASS.")

# Compare real CAS staging, not a byte-only toy: retain source mode, group,
# owner and every known or opaque extended attribute, including Linux ACL when
# supported by the actual private test filesystem. A filesystem unable to
# list attributes may not silently lose them: both modes must fail closed.
import struct
payload=b'{ "privatePrecision": 1.123456789012345678901234567890123456789, "change": true }\n'
for mode in (None,library):
    native_runtime.STORAGE_LIBRARY=mode
    with tempfile.TemporaryDirectory(prefix="mosaic-stage-actual-") as name:
        root=Path(name); (root/"settings").mkdir()
        file=root/"settings/package-sources.json";file.write_bytes(raw);file.chmod(0o640)
        xattrs=acl=False
        try:
            os.setxattr(file,"user.mosaic_fixture",b"\x00exact\xff")
            xattrs=True
        except OSError as exc:
            if exc.errno!=errno.ENOTSUP:raise
        access=struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,id_) for tag,perm,id_ in (
            (1,6,0xffffffff),(2,4,os.geteuid()),(4,0,0xffffffff),(16,4,0xffffffff),(32,0,0xffffffff)))
        try:
            os.setxattr(file,"system.posix_acl_access",access)
            acl=True
        except OSError as exc:
            if exc.errno!=errno.ENOTSUP:raise
        before=file.stat()
        try:
            expected={k:os.getxattr(file,k) for k in os.listxattr(file)}
        except OSError as exc:
            if exc.errno!=errno.ENOTSUP:raise
            with storage.directory(root) as fd:
                try:storage.replace_at(fd,raw,payload);raise AssertionError("lost unsupported metadata")
                except OSError as error: assert error.errno==errno.ENOTSUP
            assert file.read_bytes()==raw
            print("CAS metadata query unsupported; explicit refusal proven.")
            continue
        with storage.directory(root) as fd:storage.replace_at(fd,raw,payload)
        after=file.stat()
        assert file.read_bytes()==payload
        assert (after.st_uid,after.st_gid,after.st_mode)==(before.st_uid,before.st_gid,before.st_mode)
        assert before.st_ino!=after.st_ino
        assert expected=={k:os.getxattr(file,k) for k in os.listxattr(file)}
        assert not list(file.parent.glob(".mosaic-save-*"))
        print("CAS exact staged bytes, owner/group/mode", "user.xattr="+str(xattrs),"POSIX_ACL="+str(acl), "native="+str(bool(mode)))
native_runtime.STORAGE_LIBRARY=library
