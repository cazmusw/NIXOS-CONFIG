"""Differential packaged-inventory tests. Arbitrary future JSON isn't native UI input."""
from decimal import Decimal
from pathlib import Path
import sys
sys.path.insert(0,str(Path(sys.argv[1]).resolve(strict=True)))
import native_runtime
from apps_catalog import inventory_rows
engine=native_runtime.ENGINE
assert engine and Path(engine).is_absolute()
def doc(value):return {"packages":{"s":{"source":"stable","future":value}}}
cases=[(Decimal('12.1000'),Decimal('12.10'),False),
       (True,1,False),
       ({"$serde_json::private::Number":"1"},1,True),
       ({"future":[Decimal("1.123456789012345678901234567890123456789"),"x"*4900000]},
        {"future":[Decimal("1.123456789012345678901234567890123456788"),"x"*4900000]},True)]
for old,new,drafted in cases:
    results=[]
    for mode in (None,engine):
        native_runtime.ENGINE=mode
        results.append(inventory_rows(doc(old),doc(new),{}, {},None))
    assert results[0]==results[1] and results[1][0]['drafted'] is drafted
print("Four exact future-field inventory comparisons pass, including large and high-precision values.")
