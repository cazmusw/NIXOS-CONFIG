"""InstallCheck: compare compound queue edits against the preserved source semantics.

Both paths operate on the same disposable document and receive independent model
instances. The native branch must use the installed binary, not a mock. No save,
network lookup, staging or system changes occur.
"""
from itertools import combinations
from pathlib import Path
import sys
import tempfile

root=Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0,str(root))
import native_runtime
from project_model import ProjectModel
from project_storage import ModelError, as_bytes

engine=native_runtime.ENGINE
assert engine and Path(engine).is_absolute()
a,b="a"*64,"b"*64
old={"version":"1","hash":a,"url":"https://example.test/1","buildNumber":"1"}
snew={"url":"https://example.test/2","hash":b}
cases=[
    ("packages",kind,dict(source="stable", group="tools", type=kind, expectedVersion="1", release=dict(old)),
     {"version":"2","hash":b,"url":snew["url"],"buildNumber":"2","future":"untouched"})
    for kind in ("archive","appimage","github","binaryRecipe")
]
cases.extend([
    ("packages","sourceOverride",dict(type="sourceOverride",source="stable",expectedVersion="1",release={"version":"1","src":{"url":"https://example.test/1","hash":a,"private":True}}),
     {"version":"2","src":snew,"future":"untouched"}),
    ("packages","sourceOverride",dict(type="sourceOverride",source="stable",expectedVersion="other",release={"version":"1","src":{"url":"https://example.test/1","hash":a}}),
     {"version":"2","src":snew}),
    ("packages","nixpkgs",dict(source="stable"),{"version":"2","hash":b}),
    ("shell",None,dict(repo="o/r",ref="main",rev="a"*40,narHash=a,package="x"),
     dict(ref="release",repo="p/q",rev="b"*40,narHash=b)),
    ("runtime",None,dict(version="1",sha256=a),dict(version="2",sha256=b)),
    ("editor",None,dict(name="idea",version="1",sha256=a,buildNumber="1",title="old"),
     dict(version="2",sha256=b,buildNumber="2",title="new")),
    ("appImages",None,dict(name="app",version="1",sha256=a,title="old",category="Media"),
     dict(version="2",sha256=b,title="new")),
])
cases.extend([("packages",kind,dict(type=kind,expectedVersion="1",archiveHash=a,source="stable"),dict(expectedVersion="2",archiveHash=b)) for kind in ("fetchzip","tarball")])

def run(directory,mode,section,values):
    native_runtime.ENGINE=mode
    m=ProjectModel.open(directory)
    try:
        changed=m.set_release_fields(section,"app",values)
    except ModelError as e:
        assert not m.plan().changes
        return ("error",str(e))
    p=m.plan()
    assert not p.changes or changed
    return ("accepted",p.content,tuple((c.path,c.kind,c.reason) for c in p.changes),p.errors,p.warnings)

accepted=denied=0
try:
    with tempfile.TemporaryDirectory() as d:
        d=Path(d); (d/"settings").mkdir()
        f=d/"settings/package-sources.json"
        for section,kind,old_record,fields in cases:
            obj=({"app":old_record} if section=="packages" else [old_record] if section=="appImages" else old_record)
            from manifest import pack
            doc=pack({section:obj,"futurePrecision":"__exact_number__"})
            raw=as_bytes(doc).replace(b'"__exact_number__"', b'1.123456789012345678901234567890123456789')
            f.write_bytes(raw)
            for n in range(1,len(fields)+1):
                for keys in combinations(fields,n):
                    values={k:fields[k] for k in keys}
                    previous=run(d,None,section,values)
                    current=run(d,engine,section,values)
                    assert current==previous,(section,kind,keys,previous[:1],current[:1])
                    if current[0]=="accepted":
                        accepted+=1
                        assert b"1.123456789012345678901234567890123456789" in current[1]
                    else: denied+=1
            assert f.read_bytes()==raw
        # A missing installed core is a fail-closed error, never a request to
        # use the source implementation or leave a partial edit in the queue.
        failed=run(d,str(d/"missing-native-engine"),"packages",{"expectedVersion":"2","archiveHash":b})
        assert failed[0]=="error" and "проверить план" in failed[1] and f.read_bytes()==raw
finally:
    native_runtime.ENGINE=engine
assert accepted>=10 and denied>=100,(accepted,denied)
print(f"Rust release queue: {accepted} accepted, {denied} rejected, all identical; sources unchanged.")
