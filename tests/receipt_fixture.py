"""OFFLINE contract experiment, not installed. No host paths, commands or privileges.

The generation is a text marker; grant objects are one-time fixture tokens, NOT
Polkit. This exercises persistence boundaries for a future independent worker.
It cannot switch or repair a real system, even when called with a forged token.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile

class Gate(Exception): pass
class Fault(Exception): pass

def h(data): return hashlib.sha256(data).hexdigest()

def write(path, data):
    tmp=path.with_name(path.name+".new")
    with tmp.open("xb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp,path)
    d=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try: os.fsync(d)
    finally: os.close(d)

@dataclass(frozen=True)
class Receipt:
    previous: bytes
    proposed: bytes
    configuration: tuple

class ReceiptLab:
    def __init__(self):
        if os.geteuid()==0: raise Gate("the offline fixture does not run as root")
        self.tmp=tempfile.TemporaryDirectory(prefix="mosaic-recovery-fixture-")
        self.root=Path(self.tmp.name)
        self.project=self.root/"project";self.project.mkdir(mode=0o700)
        (self.project/"manifest.json").write_bytes(b"{}")
        (self.project/"modules.nix").write_text("{}")
        (self.root/"generation-marker").write_bytes(b"G1")
        self.registry={}
        self.grants={}
        self.proposed=b""
    def review(self, new):
        old=(self.project/"manifest.json").read_bytes()
        new=json.dumps(new,sort_keys=True,separators=(",",":")).encode()
        entries=self.inventory()
        fingerprint=h(json.dumps([h(old),h(new),entries,"G1","G2"],separators=(",",":")).encode())
        self.registry[fingerprint]=Receipt(old,new,entries)
        self.proposed=new
        return fingerprint
    def inventory(self):
        items=[]
        for path in sorted(self.project.iterdir()):
            if path.is_symlink() or not path.is_file(): raise Gate("non-file")
            items.append((path.name,h(path.read_bytes())))
        return tuple(items)
    def fixture_grant(self, operation):
        token=object();self.grants[token]=operation;return token
    @contextmanager
    def hold_lock(self):
        with (self.root/"lock").open("a+b") as f:
            try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError: raise Gate("busy") from None
            yield
    def journal(self,stage):
        with (self.root/"journal").open("ab") as f:
            f.write(stage.encode("ascii")+b"\n");f.flush();os.fsync(f.fileno())
    def stages(self):
        path=self.root/"journal"
        return tuple(path.read_text().splitlines()) if path.exists() else ()
    def run(self,receipt_id,op,grant,*,stop_after=None):
        if op not in ("apply","restore-files","restore-generation") or self.grants.pop(grant,None)!=op:
            raise Gate("no matching independent fixture grant")
        if not isinstance(receipt_id,str) or receipt_id not in self.registry: raise Gate("no approved receipt")
        receipt=self.registry[receipt_id]
        with self.hold_lock():
            target=self.project/"manifest.json"; gen=self.root/"generation-marker"
            current=self.inventory()
            before=dict(receipt.configuration)
            after=before|{"manifest.json":h(receipt.proposed)}
            if op=="apply":
                if dict(current)!=before or gen.read_bytes()!=b"G1": raise Gate("stale signed-off starting state")
                backup=self.root/("backup-"+receipt_id)
                write(backup,receipt.previous)
                self.journal("prepared")
                write(target,receipt.proposed)
                self.journal("published")
                if stop_after=="published": raise Fault("fixture crash point")
                if dict(self.inventory())!=after or gen.read_bytes()!=b"G1": raise Gate("stale before transition")
                write(gen,b"G2")
                self.journal("generation-marker-switched")
            elif op=="restore-files":
                if dict(current)!=after: raise Gate("external edit")
                backup=self.root/("backup-"+receipt_id)
                if backup.read_bytes()!=receipt.previous: raise Gate("missing or incorrect backup")
                write(target,receipt.previous)
                self.journal("files-restored")
            else:
                if gen.read_bytes()!=b"G2" or "generation-marker-switched" not in self.stages():
                    raise Gate("unconfirmed generation marker")
                write(gen,b"G1")
                self.journal("generation-marker-restored")
    def external_edit(self,name,text):
        if name not in ("manifest.json","modules.nix"):raise ValueError("fixture-only operand")
        (self.project/name).write_text(text)
    def status(self):
        data=(self.project/"manifest.json").read_bytes()
        return ("original" if data==b"{}" else "proposed" if data==self.proposed else "external",
                (self.root/"generation-marker").read_text())
    def close(self): self.tmp.cleanup()
