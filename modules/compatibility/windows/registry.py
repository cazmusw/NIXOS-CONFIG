"""Read bounded Wine uninstall registry data; metadata is not authority to execute or delete."""
import os
from pathlib import Path, PureWindowsPath
import re
import stat

KEY = re.compile(r'^Software\\(?:WOW6432Node\\)?Microsoft\\Windows\\CurrentVersion\\Uninstall\\[^\\]+$',re.I)
FIELDS = {"DisplayName","DisplayVersion","Publisher","DisplayIcon","InstallLocation","UninstallString","EstimatedSize","WindowsInstaller"}

def unescape(s):
    return re.sub(r'\\(["\\])',r'\1',s)

def scan(prefix):
    out = []
    for name in ("system.reg","user.reg"):
        reg = prefix / name
        if reg.is_symlink() or not reg.is_file():
            continue
        if reg.stat().st_size > 64*1024*1024:
            raise ValueError(f"{name} exceeds safe registry inventory limit")
        current = None
        with reg.open("rb") as f:
            while line := f.readline(65537):
                if len(line)>65536:
                    while line and not line.endswith(b"\n"):
                        line = f.readline(65536)
                    continue
                line = line.decode("utf-8","replace").strip()
                if line.startswith("["):
                    key = unescape(line[1:line.find("]")])
                    current = {"key":key,"hive":name} if KEY.fullmatch(key) else None
                    if current is not None:
                        if len(out) >= 8192:
                            raise ValueError("Too many Windows registry entries")
                        out.append(current)
                elif current is not None:
                    m = re.fullmatch(r'"(\w+)"=(?:"(.*)"|dword:([a-fA-F0-9]{1,8}))',line)
                    if m and m[1] in FIELDS:
                        value = unescape(m[2]) if m[2] is not None else int(m[3],16)
                        if m[1]=="EstimatedSize":
                            if isinstance(value,int):
                                current[m[1]] = value * 1024
                        elif isinstance(value,str):
                            current[m[1]] = value[:8192]
                        elif m[1]=="WindowsInstaller":
                            current[m[1]] = value
    return [r for r in out if r.get("DisplayName")]

def local_target(prefix, raw):
    text = raw.strip().strip('"')
    p = PureWindowsPath(text)
    if p.drive.casefold()!="c:" or not p.root or ".." in p.parts or not p.parts[1:] or any(":" in c for c in p.parts[1:]):
        return None
    root = prefix / "drive_c"
    if root.is_symlink() or not root.is_dir():
        return None
    cur = root
    for part in p.parts[1:]:
        cur = cur / part
        try:
            st = cur.lstat()
        except OSError:
            return None
        if stat.S_ISLNK(st.st_mode) or st.st_dev!=root.stat().st_dev or os.path.ismount(cur):
            return None
    return cur

def candidates(prefix):
    for record in scan(prefix):
        icon = re.sub(r',-?\d+$',"",record.get("DisplayIcon","")).strip('"')
        path = local_target(prefix,icon)
        if path and path.suffix.casefold()==".exe" and path.is_file() and not path.name.casefold().startswith(("unins","uninst")):
            yield record,path

