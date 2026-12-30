"""Resolve one explicit runner. No automatic replay after a process was started."""
import json
import re
from pathlib import Path

NAMES=("auto","wineland","ge-proton","wine-stable","wine-staging")
SAFE_ENV={"LANG","LC_ALL","TZ","DXVK_HUD","WINEDEBUG"}
def config(raw):
    value=json.loads(raw)
    if not isinstance(value,dict) or not set(value)<= {"runner","display","logging","dxvk","vkd3d","arguments","environment","cwd","scale","desktop","version"}:
        raise ValueError("Unknown compatibility setting")
    if value.get("runner","auto") not in NAMES or value.get("display","auto") not in ("auto","wayland","xwayland") or value.get("logging","default") not in ("default","quiet","debug"):
        raise ValueError("Invalid runner/display/logging choice")
    value.setdefault("runner","auto")
    for key in ("dxvk","vkd3d"):
        if key in value and value[key] not in ("default","off"):
            raise ValueError(f"Invalid {key} choice")
    argv=value.get("arguments",[])
    if not isinstance(argv,list) or len(argv)>64 or not all(isinstance(s,str) and len(s)<=2048 and '\0' not in s for s in argv):
        raise ValueError("Invalid application arguments")
    env=value.get("environment",{})
    if not isinstance(env,dict) or not all(k in SAFE_ENV and isinstance(v,str) and len(v)<=256 and '\0' not in v for k,v in env.items()):
        raise ValueError("Unapproved environment override")
    cwd=value.get("cwd")
    if cwd and (not isinstance(cwd,str) or not Path(cwd).is_absolute() or not Path(cwd).is_dir()):
        raise ValueError("Invalid working directory")
    if "scale" in value and not (type(value["scale"])==int and 96<=value["scale"]<=384):
        raise ValueError("DPI must be between 96 and 384")
    if "desktop" in value and not re.fullmatch(r'[1-9]\d{2,3}x[1-9]\d{2,3}',str(value["desktop"])):
        raise ValueError("Expected virtual desktop resolution, e.g. 1280x720")
    # Do not silently write system-wide Wine registry or fake per-application DPI/Windows version.
    if "scale" in value or "version" in value:
        raise ValueError("Per-process Wine registry profiles are not supported by this runner")
    return value

def select(args, requested, special):
    if requested=="auto" and special:
        return special, None
    if requested=="auto":
        requested="wineland" if args.wineland and (args.wineland/"proton").is_file() else "ge-proton"
    if requested in ("wine-stable","wine-staging"):
        wine=args.wine if requested=="wine-stable" else args.wine_staging
        if not wine or not wine.is_file():
            raise ValueError("Selected Wine runner is unavailable")
        return wine, None
    proton=args.wineland if requested=="wineland" else args.proton
    if not proton or not (proton/"proton").is_file():
        raise ValueError("Selected Proton runner is unavailable")
    return None,proton

def environment(value):
    env=dict(value.get("environment",{}))
    if value.get("display")=="wayland":
        env.update(PROTON_ENABLE_WAYLAND="1",DISPLAY="")
    elif value.get("display")=="xwayland":
        env.update(PROTON_ENABLE_WAYLAND="0",WAYLAND_DISPLAY="")
    if value.get("dxvk")=="off":
        env["PROTON_USE_WINED3D"]="1"
    if value.get("vkd3d")=="off":
        env["WINEDLLOVERRIDES"]="d3d12,d3d12core=d"
    if value.get("logging")=="quiet":
        env.update(WINEDEBUG="-all",PROTON_LOG="0")
    elif value.get("logging")=="debug":
        env.update(WINEDEBUG="+warn",PROTON_LOG="1")
    return env

