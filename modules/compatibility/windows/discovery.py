"""Conservative inventory for Start Menu and desktop Shell Links (MS-SHLLINK §2.3).
Network, relative, argument-bearing and link-only desktop shortcuts are never auto-registered.
"""
from pathlib import Path, PureWindowsPath
import os
import struct
from .registry import local_target
from .formats import LNK

def link_target(prefix,raw):
    if len(raw)<0x4c or len(raw)>1024*1024 or not raw.startswith(LNK):
        return None
    def u32(b,i): return struct.unpack_from("<I",b,i)[0]
    try:
        flags=u32(raw,20)
        if flags & 0x20 or not flags & 2:return None
        pos=0x4c
        if flags & 1: pos+=2+struct.unpack_from("<H",raw,pos)[0]
        size=u32(raw,pos)
        if size<0x1c or pos+size>len(raw):return None
        data=raw[pos:pos+size]
        hdr=u32(data,4)
        if hdr<0x1c or hdr>len(data) or u32(data,8)!=1:return None
        def string(offset,wide):
            if not offset:return ""
            if offset<hdr or offset>=len(data):raise ValueError("Invalid shortcut offset")
            buf=data[offset:]
            if wide:
                end=next((i for i in range(0,len(buf)-1,2) if buf[i:i+2]==b"\0\0"),None)
                if end is None: raise ValueError("Unterminated UTF-16")
                return buf[:end].decode("utf-16le")
            return buf[:buf.index(b"\0")].decode("ascii")
        wide=hdr>=0x24 and u32(data,0x1c)!=0
        base=string(u32(data,0x1c if wide else 16),wide)
        suffix=string(u32(data,0x20 if wide else 24),wide)
        text=PureWindowsPath(base)
        if suffix and not str(text).casefold().endswith(suffix.casefold()):
            s=PureWindowsPath(suffix)
            if s.drive or s.root or ".." in s.parts:return None
            text=text/s
        target=local_target(prefix,str(text))
        return target if target and target.is_file() and target.suffix.casefold()==".exe" else None
    except (ValueError,IndexError,struct.error,OSError,UnicodeError):
        return None

def shortcut_apps(prefix):
    c=prefix/"drive_c"
    if c.is_symlink() or not c.is_dir():return
    roots=[c/"ProgramData/Microsoft/Windows/Start Menu/Programs"]
    users=c/"users"
    if users.is_dir() and not users.is_symlink():
        with os.scandir(users) as entries:
            for n,entry in enumerate(entries):
                if n>=128:break
                if entry.is_dir(follow_symlinks=False):
                    home=Path(entry.path)
                    roots.extend([home/"Desktop",home/"AppData/Roaming/Microsoft/Windows/Start Menu/Programs"])
    remain=16384
    for root in roots:
        if not root.is_dir() or root.resolve()!=root:continue
        for parent,dirs,names in os.walk(root,followlinks=False):
            dirs[:]=[d for d in dirs if not (Path(parent)/d).is_symlink() and (Path(parent)/d).stat().st_dev==c.stat().st_dev]
            if len(Path(parent).relative_to(root).parts)>=10:dirs[:]=[]
            remain-=len(dirs)+len(names)+1
            if remain<0:raise ValueError("Windows shortcut inventory limit exceeded")
            for name in names:
                path=Path(parent)/name
                if path.suffix.casefold()!=".lnk" or path.is_symlink() or not path.is_file() or path.stat().st_size>1024*1024:continue
                with path.open("rb") as f: target=link_target(prefix,f.read(1024*1024+1))
                if not target:continue
                relative=target.relative_to(c).parts
                if not relative:continue
                allowed=relative[0].casefold() in ("program files","program files (x86)") or (len(relative)>4 and relative[0].casefold()=="users" and relative[2].casefold()=="appdata")
                if not allowed or target.stem.casefold().startswith(("unins","uninst")):continue
                yield {"DisplayName":path.stem},target

