"""On-demand desktop MCP. No guest or listener is created by initialize/list."""
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import select
import signal
import socket
import sys
import time
from sandbox import Guest

RUNTIME = Path(f"/run/user/{os.getuid()}/mosaic-agent-desks")
PROJECTS = Path.home()/"Documents/AgentWorkspaces"
ID = {"type":"string","pattern":"^[a-f0-9]{24}$"}
def string(n=200,**kw):
    return {"type":"string","minLength":1,"maxLength":n,**kw}
def number(lo,hi):
    return {"type":"integer","minimum":lo,"maximum":hi}
def choice(*values):
    return string(enum=list(values))
def array(spec,n):
    return {"type":"array","minItems":1,"maxItems":n,"items":spec}

TOOLS={}
def tool(name,desc,fields=None,optional=(),session=True):
    props={"id":ID} if session else {}
    props.update(fields or {})
    key="desktop_"+name
    TOOLS[key]={"name":key,"description":desc,"inputSchema":{
        "type":"object","properties":props,"additionalProperties":False,
        "required":[k for k in props if k not in optional]}}

tool("list","List this MCP connection's running desktops. Never starts one.",session=False)
tool("start","Only on explicit request for a virtual GUI. Creates an offline isolated labwc. Store code in /project. Optionally resume an existing workspace by its ID. Stop when done.",
     {"label":string(40,pattern=r"^[\w .-]+$"),"idle_seconds":number(30,3600),"workspace":ID},
     ["label","idle_seconds","workspace"],False)
tool("stop","Close the virtual desktop and all its applications. Saved /project files persist.")
tool("exec","Run a foreground Bash command inside the isolated desktop in /project. No host files, network or credentials. Use launch for GUI.",
     {"script":string(65536),"timeout":number(1,90)},["timeout"])
tool("launch","Launch an application in this desktop only, for example [\"alacritty\"] or [\"firefox\",\"--no-remote\",\"about:blank\"].",
     {"argv":array(string(4096),64)})
tool("windows","List virtual windows as app_id: title.")
tool("window","Apply to matching virtual windows only.",
     {"action":choice("focus","minimize","maximize","fullscreen"),"app_id":string(128)})
tool("screenshot","PNG of this virtual display only. Coordinates start at top left.")
tool("pointer","Move or click at pixel coordinates inside the virtual desktop. Default left click.",
     {"x":number(0,8191),"y":number(0,8191),"button":choice("left","right","middle","move")},["button"])
tool("scroll","Scroll at the virtual cursor location.",{"dy":number(-2000,2000),"dx":number(-2000,2000)},["dx"])
tool("type","Type Unicode into the focused virtual window.",{"text":string(2048)})
tool("key","Send an XKB key name, e.g. Return, Tab, F4, or a modifier chord.",
     {"key":string(48,pattern="^[A-Za-z0-9_]+$"),"modifiers":array(choice("ctrl","shift","alt","logo","altgr"),5)},["modifiers"])


def validate(spec,v):
    t=spec["type"]
    if t=="object":
        if type(v)!=dict or set(v)-spec["properties"].keys() or set(spec["required"])-v.keys():
            raise ValueError("Invalid or missing arguments")
        for k,x in v.items():
            validate(spec["properties"][k],x)
    elif t=="integer":
        if type(v)!=int or not spec["minimum"]<=v<=spec["maximum"]:
            raise ValueError("Integer out of range")
    elif t=="array":
        if type(v)!=list or not spec["minItems"]<=len(v)<=spec["maxItems"]:
            raise ValueError("Invalid list")
        for x in v:
            validate(spec["items"],x)
    elif (type(v)!=str or not v or "\0" in v or len(v)>spec.get("maxLength",65536)
          or "pattern" in spec and not re.fullmatch(spec["pattern"],v)
          or "enum" in spec and v not in spec["enum"]):
        raise ValueError("Invalid string")


class Desktop:
    def __init__(self,label="Agent",idle_seconds=900,workspace=None):
        self.id=workspace or secrets.token_hex(12)
        self.label=label
        self.ttl=idle_seconds
        self.path=PROJECTS/self.id
        self.sock=RUNTIME/(self.id+".sock")
        for base in (RUNTIME, PROJECTS):
            base.mkdir(parents=True,mode=0o700,exist_ok=True)
            st=base.lstat()
            if base.is_symlink() or st.st_uid!=os.getuid() or st.st_mode & 0o077:
                raise ValueError(f"Expected a private user directory (0700): {base}")
        if not workspace:
            self.path.mkdir(mode=0o700)
        self.lock=os.open(self.path,os.O_DIRECTORY|os.O_NOFOLLOW)
        self.listener=socket.socket(socket.AF_UNIX)
        self.guest=None
        try:
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            self.listener.close()
            os.close(self.lock)
            raise ValueError("Project is already in use")
        try:
            self.sock.unlink(missing_ok=True)
            self.listener.bind(str(self.sock))
            self.listener.listen(4)
            self.guest=Guest(self.path,"agent-desk-"+self.id+"-"+secrets.token_hex(4))
            self.touch()
        except BaseException:
            self.close()
            raise

    def touch(self):
        self.deadline=time.monotonic()+self.ttl

    def info(self):
        return dict(id=self.id,label=self.label,workspace=str(self.path),
                    idle_remaining=max(0,round(self.deadline-time.monotonic())),
                    **self.guest.geometry)

    def close(self):
        self.listener.close()
        self.sock.unlink(missing_ok=True)
        try:
            if self.guest:
                self.guest.close()
        finally:
            os.close(self.lock)


class Manager:
    def __init__(self):
        self.active={}

    def stop(self,id):
        d=self.active.pop(id)
        d.close()
        return dict(stopped=id,workspace=str(d.path))

    def reap(self):
        for d in list(self.active.values()):
            if time.monotonic()>=d.deadline or d.guest.p.poll() is not None:
                self.stop(d.id)

    def call(self,name,args):
        self.reap()
        validate(TOOLS[name]["inputSchema"],args)
        op=name.removeprefix("desktop_")
        if op=="list":
            return [d.info() for d in self.active.values()]
        if op=="start":
            if len(self.active)>=3:
                raise ValueError("Limit of three concurrent desktops per connection")
            d=Desktop(**args)
            self.active[d.id]=d
            return d.info()
        args=dict(args)
        id=args.pop("id")
        if id not in self.active:
            raise ValueError("Desktop is stopped or belongs to a different connection")
        if op=="stop":
            return self.stop(id)
        d=self.active[id]
        try:
            result=d.guest.call(op,**args)
        except (OSError,RuntimeError):
            self.stop(id)
            raise
        d.touch()
        return result

    def panel(self,d):
        # The local viewer can observe and stop, never execute a command.
        with d.listener.accept()[0] as c:
            c.settimeout(1)
            try:
                op=c.recv(1)
                if op==b"S":
                    data=self.stop(d.id)
                elif op==b"P":
                    data={**d.info(),**d.guest.call("preview")}
                else:
                    return
                c.sendall(json.dumps(data).encode())
            except (OSError,ValueError,RuntimeError):
                return

    def rpc(self,r):
        method=r["method"]
        params=r.get("params",{})
        if method=="initialize":
            version=params.get("protocolVersion")
            if version not in ("2024-11-05","2025-03-26","2025-06-18","2025-11-25"):
                version="2025-06-18"
            return {"protocolVersion":version,"capabilities":{"tools":{"listChanged":False}},
                    "serverInfo":{"name":"mosaic-agent-desktops","version":"1.0.0"},
                    "instructions":"Do not create a desktop for ordinary chat, listing or editing. Start only when asked to use a virtual desktop. Call desktop_stop when done."}
        if method=="ping":
            return {}
        if method=="tools/list":
            return {"tools":list(TOOLS.values())}
        if method!="tools/call":
            raise KeyError("Method not found")
        try:
            name=params["name"]
            value=self.call(name,params.get("arguments",{}))
            if name=="desktop_screenshot":
                return {"content":[{"type":"image","mimeType":"image/png","data":value["png"]}]}
            return {"content":[{"type":"text","text":json.dumps(value,ensure_ascii=False)}]}
        except Exception as e:
            return {"isError":True,"content":[{"type":"text","text":str(e)[:1024]}]}

    def serve(self):
        buf=b""
        try:
            while True:
                self.reap()
                sockets={d.listener:d for d in self.active.values()}
                ready=select.select([0,*sockets],[],[],1 if sockets else None)[0]
                for listener in ready:
                    if listener!=0:
                        self.panel(sockets[listener])
                if 0 not in ready:
                    continue
                chunk=os.read(0,65536)
                if not chunk:
                    break
                buf+=chunk
                if len(buf)>2_000_000:
                    break
                while b"\n" in buf:
                    raw,buf=buf.split(b"\n",1)
                    reply={"jsonrpc":"2.0","id":None}
                    try:
                        req=json.loads(raw)
                        if "id" not in req:
                            continue
                        reply["id"]=req["id"]
                        reply["result"]=self.rpc(req)
                    except (ValueError,TypeError,KeyError) as e:
                        reply["error"]={"code":-32601 if isinstance(e,KeyError) else -32600,"message":str(e)}
                    print(json.dumps(reply),flush=True)
        finally:
            for id in list(self.active):
                self.stop(id)


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1:]==["panel"]:
        from panel import show
        show(RUNTIME)
    elif sys.argv[1:] in ([],["mcp"]):
        signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
        Manager().serve()
    else:
        sys.exit("Usage: run [mcp|panel]")
