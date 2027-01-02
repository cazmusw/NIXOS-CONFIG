from pathlib import Path
import os,subprocess as sp,json,time,base64,socket,sys,tempfile
with tempfile.TemporaryDirectory() as home:
 p=sp.Popen([str(Path(__file__).resolve().with_name("run")),"mcp"],stdin=sp.PIPE,stdout=sp.PIPE,text=True,env={**os.environ,"HOME":home})
 def rpc(method,**kw):
    print(json.dumps(dict(jsonrpc="2.0",id=1,method=method,params=kw)),file=p.stdin,flush=True)
    return json.loads(p.stdout.readline())["result"]
 def call(op,fail=False,**args):
    v=rpc("tools/call",name="desktop_"+op,arguments=args)
    assert bool(v.get("isError"))==fail,str(v)[:250]
    if fail:return
    c=v["content"][0]
    return json.loads(c["text"]) if "text" in c else base64.b64decode(c["data"])
 try:
    print(rpc("initialize",protocolVersion="2025-06-18")["serverInfo"],flush=True)
    assert len(rpc("tools/list")["tools"])>=10 and call("list")==[]
    call("start",True,workspace="../escape")
    a=call("start",label="alpha",idle_seconds=30)["id"]
    b=call("start",label="beta",idle_seconds=30)["id"]
    print(a,b,flush=True)
    assert len(call("list"))==2
    call("launch",id=a,argv=["alacritty"])
    call("exec",id=b,script="echo beta > b")
    time.sleep(1)
    assert "Alacritty" in call("windows",id=a)
    assert not call("windows",id=b)
    call("window",id=a,action="focus",app_id="Alacritty")
    call("pointer",id=a,x=555,y=320)
    call("type",id=a,text="echo alpha > a")
    call("key",id=a,key="Return")
    time.sleep(.5)
    assert call("exec",id=a,script="cat a; test ! -f b && test ! -e /run/user && test ! -e /home/catalyst && test -z \"$DISPLAY\"")=={"code":0,"output":"alpha\n","truncated":False}
    assert call("exec",id=b,script="cat b; test ! -e a")["output"]=="beta\n"
    assert call("screenshot",id=a)[:8]==b"\x89PNG\r\n\x1a\n"
    print("isolated input, display, files OK",flush=True)
    call("stop",id=a)
    call("screenshot",True,id=a)
    call("start",workspace=a)
    assert call("exec",id=a,script="cat a")["output"]=="alpha\n"
    s=socket.socket(socket.AF_UNIX)
    s.connect(f"/run/user/{os.getuid()}/mosaic-agent-desks/{a}.sock")
    s.sendall(b"S")
    assert json.loads(s.recv(1024))["stopped"]==a
    print("resume and panel stop OK",flush=True)
    time.sleep(32)
    assert not call("list")
    print("idle stop OK",flush=True)
    c=call("start",label="disconnect")["id"]
 finally:
    p.stdin.close()
    assert p.wait(8)==0
 assert not Path(f"/run/user/{os.getuid()}/mosaic-agent-desks/{c}.sock").exists()
 print("disconnect OK")
