"""Runs only inside the private mount, PID and network namespaces."""
import base64
import json
import os
from pathlib import Path
import signal
import struct
import subprocess as sp
import sys
import time

runtime = Path("/run/agent")
runtime.chmod(0o700)
config = Path.home() / ".config/labwc"
config.mkdir(parents=True)
(config / "autostart").write_text("")
(config / "rc.xml").write_text("""<labwc_config>
  <core><decoration>server</decoration></core>
  <keyboard><default /></keyboard>
  <mouse><default /></mouse>
</labwc_config>""")
log = open("/tmp/labwc.log", "wb")
wm = sp.Popen(["labwc", "-C", str(config)], stdin=sp.DEVNULL, stdout=log, stderr=log)
children = []
os.environ["WAYLAND_DISPLAY"] = "wayland-0"
for _ in range(160):
    if wm.poll() is not None:
        raise RuntimeError(Path(log.name).read_text()[-800:])
    if (runtime / "wayland-0").is_socket():
        break
    time.sleep(.05)
else:
    raise TimeoutError("Private Wayland socket unavailable")


def run(argv, timeout=6, data=None):
    p = sp.run(argv, input=data or b"", capture_output=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-500:] or f"{argv[0]} exited {p.returncode}")
    return p.stdout


def capture(scale=1):
    frame = run(["grim", "-s", str(scale), "-"])
    if frame[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("Bad screenshot")
    return frame


def launch(argv):
    children[:] = [p for p in children if p.poll() is None]
    if len(children) >= 16:
        raise ValueError("Too many applications")
    p = sp.Popen(argv, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
                 start_new_session=True)
    children.append(p)
    time.sleep(.25)
    if p.poll() not in (0, None):
        raise RuntimeError(f"Application exited {p.returncode}")
    return {"pid": p.pid}


def command(script, timeout):
    with open("/tmp/output", "w+b") as output:
        p = sp.Popen(["bash", "-c", script], stdin=sp.DEVNULL, stdout=output,
                     stderr=sp.STDOUT, start_new_session=True)
        try:
            p.wait(timeout=timeout)
        except sp.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            raise
        output.seek(0)
        data = output.read(65537)
        return dict(code=p.returncode, output=data[:65536].decode(errors="replace"),
                    truncated=len(data)>65536)


def act(op, a):
    if wm.poll() is not None:
        raise RuntimeError("labwc exited")
    if op == "exec":
        return command(a["script"], a.get("timeout", 20))
    if op == "launch":
        return launch(a["argv"])
    if op in ("screenshot", "preview"):
        return {"png": base64.b64encode(capture(.5 if op=="preview" else 1)).decode()}
    if op == "windows":
        return run(["wlrctl","toplevel","list"]).decode(errors="replace")[:8192]
    if op == "window":
        run(["wlrctl","toplevel",a["action"],"app_id:"+a["app_id"]])
    elif op == "type":
        run(["wtype", "-"], data=a["text"].encode(), timeout=12)
    elif op == "key":
        mods = a.get("modifiers", [])
        run(["wtype", *[s for m in mods for s in ("-M",m)], "-k", a["key"],
             *[s for m in reversed(mods) for s in ("-m",m)]])
    elif op == "pointer":
        x, y = a["x"], a["y"]
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("Coordinates outside private output")
        run(["wlrctl","pointer","move","-30000","-30000"])
        run(["wlrctl","pointer","move",str(x),str(y)])
        if a.get("button","left") != "move":
            run(["wlrctl","pointer","click",a.get("button","left")])
    elif op == "scroll":
        run(["wlrctl","pointer","scroll",str(a["dy"]),str(a.get("dx",0))])
    else:
        raise ValueError("Unknown guest operation")
    return "ok"


width, height = struct.unpack(">II",capture()[16:24])
print(json.dumps({"result":{"width":width,"height":height}}),flush=True)
for line in sys.stdin:
    try:
        req=json.loads(line)
        result={"result":act(req["op"], req["args"])}
    except Exception as e:
        result={"error":str(e)[:800]}
    print(json.dumps(result),flush=True)
wm.terminate()
