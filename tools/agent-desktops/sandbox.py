"""Only the session's project directory is writable on the host."""
import json
import os
from pathlib import Path
import select
import subprocess as sp
import time
import tempfile

ROOT = Path(__file__).resolve().parent
TOOLS = os.environ.get("DESK_TOOLS","")
SW = "/run/current-system/sw"


class Guest:
    def __init__(self, path, unit):
        env = dict(HOME="/home/agent", USER="agent", LOGNAME="agent", SHELL="/bin/bash",
                   LANG="C.UTF-8", PATH=TOOLS+":"+SW+"/bin", XDG_RUNTIME_DIR="/run/agent",
                   XDG_DATA_DIRS=SW+"/share", XDG_SESSION_TYPE="wayland",
                   WLR_BACKENDS="headless", WLR_RENDERER="pixman", WLR_HEADLESS_OUTPUTS="1",
                   LIBGL_ALWAYS_SOFTWARE="1", GDK_BACKEND="wayland", GSK_RENDERER="cairo",
                   QT_QPA_PLATFORM="wayland", MOZ_ENABLE_WAYLAND="1", TERM="xterm-256color")
        self.unit=unit
        argv = ["systemd-run","--user","--scope","--quiet","--collect","--unit="+unit,
                "-p","MemoryMax=4G","-p","CPUQuota=200%","-p","TasksMax=384",
                "-p","RuntimeMaxSec=4h","--",TOOLS.split(":")[0]+"/bwrap",
                "--unshare-all","--new-session","--die-with-parent","--clearenv",
                "--dev","/dev","--proc","/proc","--tmpfs","/tmp","--tmpfs","/home",
                "--dir","/home/agent","--dir","/run/agent","--symlink",SW+"/bin","/bin",
                "--ro-bind",str(ROOT/"session.conf"),"/etc/dbus-1/session.conf",
                "--ro-bind",str(ROOT/"guest.py"),"/guest.py",
                "--bind",str(path),"/project","--chdir","/project"]
        for d in ["/nix/store",SW,"/etc/fonts","/etc/os-release","/run/opengl-driver"]:
            argv.extend(["--ro-bind",d,d])
        for k,v in env.items():
            argv.extend(["--setenv",k,v])
        argv += [SW+"/bin/dbus-run-session","--",SW+"/bin/python3","-I","-u","/guest.py"]
        with tempfile.TemporaryFile() as passwd:
            passwd.write(f"agent:x:{os.getuid()}:{os.getgid()}:Agent:/home/agent:/bin/bash\n".encode())
            passwd.seek(0)
            i=argv.index("--dev")
            argv[i:i]=["--ro-bind-data",str(passwd.fileno()),"/etc/passwd"]
            self.p=sp.Popen(argv,stdin=sp.PIPE,stdout=sp.PIPE,bufsize=0,cwd="/",
                            pass_fds=(passwd.fileno(),))
        try:
            self.geometry=self.read(15)
        except BaseException:
            self.close()
            raise

    def read(self,timeout):
        deadline=time.monotonic()+timeout
        data=bytearray()
        while len(data)<12_000_000:
            if not select.select([self.p.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                raise TimeoutError("Guest timed out")
            part=os.read(self.p.stdout.fileno(),65536)
            if not part:
                raise BrokenPipeError("Virtual desktop exited. Check the user bus and labwc log.")
            data.extend(part)
            if data.endswith(b"\n"):
                msg=json.loads(data)
                if "error" in msg:
                    raise ValueError(msg["error"])
                return msg["result"]
        raise RuntimeError("Oversize guest reply")

    def call(self,op,**args):
        data=memoryview((json.dumps(dict(op=op,args=args))+"\n").encode())
        while data:
            data=data[os.write(self.p.stdin.fileno(),data):]
        return self.read(args.get("timeout",20)+5)

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=1)
        except sp.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()
        sp.run(["systemctl","--user","stop",self.unit+".scope"], stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=6)
