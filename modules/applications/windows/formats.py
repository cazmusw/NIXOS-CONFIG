"""Bounded file identification. Format hints never grant execution permission."""
from pathlib import Path
import struct

FORMATS = {".exe", ".msi", ".msp", ".lnk", ".reg", ".bat", ".cmd"}
MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
LNK = bytes.fromhex("4c0000000114020000000000c000000000000046")
MARKERS = {
    "Inno Setup": (b"Inno Setup Setup Data", b"Inno Setup"),
    "NSIS": (b"NullsoftInst", b"Nullsoft Install System"),
    "InstallShield": (b"InstallShield",),
    "Squirrel": (b"Squirrel",),
    "WiX Burn": (b".wixburn", b"WixBundle"),
    "MSI Bootstrapper": (b"MsiBootstrapper",),
}

def inspect_file(path):
    path = Path(path)
    ext = path.suffix.casefold()
    if ext not in FORMATS or not path.is_file():
        raise ValueError("Unsupported Windows file")
    with path.open("rb") as f:
        head = f.read(65536)
        if ext == ".exe":
            if head[:2] != b"MZ" or len(head) < 64:
                raise ValueError("Invalid PE image")
            off = struct.unpack_from("<I",head,60)[0]
            if not 64 <= off <= 16*1024*1024:
                raise ValueError("Invalid PE header offset")
            f.seek(off)
            pe = f.read(24)
            if len(pe) != 24 or pe[:4] != b"PE\x00\x00":
                raise ValueError("Missing PE signature")
            sections, optional = struct.unpack_from("<H",pe,6)[0], struct.unpack_from("<H",pe,20)[0]
            if not 1 <= sections <= 96 or not 2 <= optional <= 4096:
                raise ValueError("Invalid PE section table")
            opt, table = f.read(optional), f.read(40*sections)
            if len(opt)!=optional or opt[:2] not in (b"\x0b\x01",b"\x0b\x02") or len(table)!=40*sections:
                raise ValueError("Truncated or invalid PE image")
            samples = [table,head]
            for i in range(sections):
                entry = table[i*40:i*40+40]
                if entry[:8].rstrip(b"\0") in (b".rsrc",b".wixburn",b".data"):
                    size,pos = struct.unpack_from("<II",entry,16)
                    f.seek(pos)
                    samples.append(f.read(min(131072, size)))
            f.seek(max(0,path.stat().st_size - 131072))
            samples.append(f.read(131072))
            for family, signs in MARKERS.items():
                if any(s in chunk or s.decode('ascii').encode('utf-16le') in chunk for chunk in samples for s in signs):
                    return {"kind":"installer","family":family}
            return {"kind":"choice","family":"PE"}
        if ext in (".msi",".msp"):
            if not head.startswith(MAGIC) or len(head) < 512:
                raise ValueError("Invalid Windows Installer compound file")
            return {"kind":"installer" if ext==".msi" else "patch","family":ext[1:].upper()}
        if ext == ".lnk":
            if not head.startswith(LNK):
                raise ValueError("Invalid Windows shortcut")
            return {"kind":"shortcut","family":"LNK"}
        return {"kind":"registry" if ext==".reg" else "script","family":ext[1:].upper()}


def arguments(path, confirmed):
    ext = path.suffix.casefold()
    if ext == ".exe":
        return [path]
    if ext not in FORMATS or not confirmed:
        raise ValueError("Explicit confirmation is required for this Windows operation")
    # Wine start /unix resolves the host path via ShellExecute. No host shell.
    # cmd.exe interprets metacharacters even inside certain quoted arguments:
    # invoke the file association instead of constructing a command string.
    if ext in (".msi",".msp"):
        return ["msiexec", "/i" if ext==".msi" else "/p", "Z:" + str(path).replace("/", "\\")]
    if ext == ".reg":
        return ["regedit", "Z:" + str(path).replace("/", "\\")]
    if ext == ".lnk":
        return ["start", "/unix", path]
    if any(c in str(path) for c in '%!&|<>()^"\r\n'):
        raise ValueError("Rename the command file before running it: shell metacharacters in its path")
    return ["cmd","/d","/c","Z:" + str(path).replace("/", "\\")]

