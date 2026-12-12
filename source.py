"""Select a verified, external MotorControl-SoC checkout. Never edit its RTL."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp

HERE = Path(__file__).resolve().parent
PIN = json.loads((HERE / "pinned.json").read_text())
BUILD = HERE / "build"
OUT = HERE / "results"


def sources():
    root = Path(os.environ.get("ARM_ROOT", HERE.parent / "inputs/arm")).resolve()
    src = {}
    for name, sha in PIN["blobs"].items():
        p = root / name
        if not p.is_file():
            raise FileNotFoundError(f"Set ARM_ROOT to checkout of {PIN['repo']} at {PIN['commit']}. Missing {p}")
        # Git may check out CRLF on Windows. Match original blob, allowing that conversion.
        data = p.read_bytes()
        if not any(hashlib.sha1(b"blob %d\0" % len(s) + s).hexdigest() == sha
                   for s in (data, data.replace(b"\r\n", b"\n"))):
            raise ValueError(f"Unrecognized upstream blob {name}. Use the pinned revision.")
        src[p.name] = p
    # Two definitions of TOP in this synthesis-only source. Neither is part of simulation.
    src.pop("TOP_Nexys43.v")
    return src


def compile_sim(name, src, tops, extra):
    BUILD.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    dest = BUILD / (name + ".vvp")
    cmd = [os.getenv("IVERILOG", "iverilog"), "-g2012", "-o", dest]
    for top in tops:
        cmd += ["-s", top]
    p = sp.run(cmd + list(src.values()) + extra, capture_output=True, text=True)
    (BUILD / (name + ".log")).write_text(p.stderr)
    if p.returncode:
        raise RuntimeError(p.stderr)
    return [os.getenv("VVP", "vvp"), str(dest)]


def baseline(src=None, corrected=False):
    name = "cordic_fixed" if corrected else "cordic_original"
    cmd = compile_sim(name, src or sources(), ["tb_Processor_System", "observe"], ["observe.sv"])
    stdout = sp.check_output(cmd, text=True, timeout=30)
    lines = [s for s in stdout.splitlines() if s.startswith(("trigger ", "starts=", "Simulation Complete"))]
    print(*lines, sep="\n")
    r0, r4, r5 = (2816, 46341, 46342) if corrected else (738197504, 0, 0)
    assert lines[0] == "trigger addr=00000b00 data=0000c910"
    assert lines[1] == f"starts=1 iterations=16 x=46341 y=46342 r0={r0} r4={r4} r5={r5} pc=96"
    assert len(lines) == 3
    (OUT / (name + ".txt")).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    baseline()
