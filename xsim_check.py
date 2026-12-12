"""Replay directed Icarus tests under the Vivado simulator and compare effects."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from checker import check, Divergence
from original import KNOWN
from programs import directed
from sim import BUILD, core_sources, parse, simulate, simulator


def tool(work, name, *args):
    executable = shutil.which(name)
    if not executable and os.environ.get("VIVADO"):
        executable = shutil.which(name, path=str(Path(os.environ["VIVADO"]).parent))
    if not executable:
        raise RuntimeError(f"Missing {name}. Put the Vivado bin directory on PATH.")
    p = subprocess.run([executable, *args], cwd=work, timeout=300,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log = work / (name + "_stdout.log")
    log.write_text(p.stdout)
    if p.returncode or "ERROR:" in p.stdout:
        raise RuntimeError(f"See {log}\n{p.stdout[-1400:]}")
    return p.stdout.splitlines()


def replay(build, fixed, cases):
    work = BUILD / ("xsim_" + build)
    (work / "build").mkdir(exist_ok=True, parents=True)
    shutil.copyfile(BUILD / "images.txt", work / "build/images.txt")
    source_files = [p.resolve() for p in core_sources(fixed).values()]
    tool(work, "xvlog", "-sv", *source_files, Path("adapter.sv").resolve())
    tool(work, "xelab", "-timescale", "1ns/1ps", "-mt", "2", "adapter", "-s", "cpu")
    lines = tool(work, "xsim", "cpu", "-runall")
    data = (line for line in lines if line.startswith(("BEGIN ", "C ", "END ")))
    return list(parse(data, cases))


def summarize(case, samples, final):
    events = []
    try:
        stats = check(case, samples, final, events)
        verdict = "PASS"
    except Divergence as error:
        stats = {}
        verdict = str(error)
    return verdict, stats, events


def main():
    if not __debug__:
        raise RuntimeError("enable assertions")
    cases = directed()
    results = []
    for build, fixed in [("original", False), ("repaired", True)]:
        icarus = list(simulate(simulator(fixed), cases))
        xsim = replay(build, fixed, cases)
        for a, b in zip(icarus, xsim, strict=True):
            c = a[0]
            left, right = summarize(*a), summarize(*b)
            assert left == right, (build, c.name, left[0], right[0])
            assert a[2] == b[2], (build, c.name, "final dump")
            verdict, _, events = left
            if fixed or c.name not in KNOWN:
                assert verdict == "PASS", (build, c.name, verdict)
            else:
                assert f"check={KNOWN[c.name]} " in verdict, verdict
            digest = hashlib.sha256(json.dumps(events, sort_keys=True).encode()).hexdigest()
            results.append((build, c.name, verdict, len(events), digest, "MATCH"))
        print(build, len(xsim), "matched Icarus and XSim traces, outcomes and final dumps")
    with Path("xsim.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["build","program","outcome","events","events_sha256","comparison"])
        writer.writerows(results)


if __name__ == "__main__":
    main()
