"""Audit small checked-in evidence without requiring a simulator, GPU or FPGA license."""
import csv
import hashlib
import json
import math
from pathlib import Path
from xml.etree import ElementTree

if not __debug__:
    raise RuntimeError("run with assertions enabled")
root = Path(__file__).resolve().parents[1]
def table(name):
    with (root/"results"/name).open(encoding="utf8") as f:
        return list(csv.DictReader(f))

def processor():
    from trace_lesson import render
    assert (root/"results/collision.html").read_text(encoding="utf8")==render()
    trials=json.loads((root/"results/random.json").read_text())
    assert sum(trials["original_first_outcomes"].values())==trials["distinct_programs"]==trials["repaired_pass"]==1000
    events=trials["repaired_events"]
    assert events["conflicts"]==events["retries"]==481
    cover=table("coverage.csv")
    assert len(cover)==48 and sum(int(r["programs"]) for r in cover)==1000
    assert all((r["status"]=="hit")==(int(r["programs"])>0) for r in cover)
    raw=table("original_directed.csv")
    assert len(raw)==26 and sum(r["status"]=="FAIL" for r in raw)==13
    assert sum(r["status"]=="FAIL" and r["final_dump_matches"]=="1" for r in raw)==2
    assert len(table("faults.csv"))==3
    with (root/"xsim.csv").open() as f:
        matched=list(csv.DictReader(f))
    assert len(matched)==52
    for build in ("original","repaired"):
        records=[r for r in matched if r["build"]==build]
        assert len(records)==26
        for case,r in zip(table(build+"_directed.csv"),records):
            assert case["program"]==r["program"] and r["comparison"]=="MATCH"
            assert (case["status"]=="PASS")==(r["outcome"]=="PASS")
            if case["status"]=="FAIL":
                assert ("check="+case["check"]+" ") in r["outcome"]
                assert r["outcome"].startswith("cycle="+case["cycle"]+" ")
            assert int(r["events"]) and len(bytes.fromhex(r["events_sha256"]))==32
            if case["program"]=="collision" or (build=="repaired" and case["program"]=="late_flush"):
                name=build+"_collision" if case["program"]=="collision" else "branch"
                trace=[json.loads(line) for line in (root/"results"/(name+".jsonl")).read_text().splitlines()]
                assert len(trace)==int(r["events"])
                digest=hashlib.sha256(json.dumps(trace,sort_keys=True).encode()).hexdigest()
                assert digest==r["events_sha256"]
    rows=table("timing.csv")
    assert len(rows)==180
    for a,b in zip(rows[::2],rows[1::2]):
        assert a["mode"]=="blocking" and b["mode"]=="nonblocking"
        assert (a["core"],a["case"])==(b["core"],b["case"])
        if a["status"]==b["status"]=="PASS":
            assert a["instructions"]==b["instructions"] and a["busy"]==b["busy"]
            for r in (a,b):
                assert r["conflicts"]==r["retries"]
                assert math.isclose(float(r["cpi"]),int(r["cycles"])/int(r["instructions"]),abs_tol=1e-6)
                assert math.isclose(float(r["paired_ratio"]),int(a["cycles"])/int(b["cycles"]),abs_tol=1e-6)
        else:
            assert a["core"]=="original" and not a["paired_ratio"] and not b["paired_ratio"]
    print("PASS ARM first failures, dynamic effects, timing denominators and exclusions")

processor()
for svg in (root/"results").glob("*.svg"):
    ElementTree.parse(svg)
for wave in (root/"results").glob("*.vcd"):
    assert "$enddefinitions" in wave.read_text() and wave.stat().st_size < 150000
