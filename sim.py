"""Compile and drive test-only processor builds, preserving the source checkout."""
import subprocess as sp
from dataclasses import make_dataclass
from source import BUILD, compile_sim, sources

FIELDS = """pc word d e m stall hold flush_d flush_e early late cond flag_en start busy
owner opa opb wr addr data next_pc state hold_w w reg_w wa_w done we wa wd flags
busy_post owner_post pc_post""".split()
Sample = make_dataclass("Sample", FIELDS, slots=True)


def change(text, before, after):
    if text.count(before) != 1:
        raise RuntimeError(f"unrecognized source at: {before!r}")
    return text.replace(before, after)


def variant(fixed=False, blocking=False, fault=None):
    src = sources()
    path = BUILD / ("fixed" if fixed else "original")
    path.mkdir(parents=True,exist_ok=True)
    a, h = (src[n].read_text() for n in ("ARM3.v","Hazard unit.v"))
    if fixed:
        from repair import repair
        a, h = repair(a, h)
    if blocking:
        # One extra interlock only. Keep the same multiplier and RAM timing.
        h = change(h,"wire MulDependency =", "wire MulDependency = M_BusyE ||")
    if fault == "drop_mul":
        a = change(a, ".WE3(Final_WE3)", ".WE3(Final_WE3 && !Mul_Done)")
    if fault == "early_release":
        h = change(h, "wire MulDependency =", "wire MulDependency = 1'b0 &&")
    if fault == "drop_retry":
        a = change(a,"retry <= Mul_Done && RegWriteW;", "retry <= 1'b0;")
    if fixed or blocking or fault:
        for name, text in (("ARM3.v",a),("Hazard unit.v",h)):
            src[name] = path/name
            src[name].write_text(text)
    return src


def core_sources(fixed=False, blocking=False, fault=None):
    src = variant(fixed,blocking,fault)
    return {k:v for k,v in src.items() if k not in (
        "Wrapper3.v","tb_Processor_System.v","CORDIC_Accelerator.v","PWM_Generator.v")}


def simulator(fixed=False, blocking=False, fault=None):
    src = core_sources(fixed,blocking,fault)
    name = ("fixed" if fixed else "original") + ("_block" if blocking else "") + (fault or "")
    return compile_sim(name,src,["adapter"],["adapter.sv"])


def val(s):
    s = s.lower()
    return None if "x" in s or "z" in s else int(s,16)


def simulate(cmd, cases, wave=False):
    from isa import run
    with (BUILD/"images.txt").open("w") as stream:
        for case in cases:
            steps,_,_ = run(case.code)
            bound = 15 + len(steps)*2 + 40*sum(s.op=="mul" for s in steps)
            if case.reset_at >= 0:
                bound = case.reset_at + 45
            print(len(case.code),bound,case.reset_at,file=stream)
            print(" ".join(f"{w:08x}" for w in case.code),file=stream)
    if wave:
        assert len(cases)==1
    # Use bounded batches so a simulation failure never consumes unbounded memory.
    proc = sp.run(cmd + (["+wave"] if wave else []),text=True,capture_output=True,timeout=90)
    if proc.returncode:
        raise RuntimeError(proc.stderr + proc.stdout[-1000:])
    yield from parse(proc.stdout.splitlines(), cases)


def parse(lines, cases):
    count=0
    for line in lines:
        parts=line.split()
        if not parts:
            continue
        if parts[0]=="BEGIN":
            assert int(parts[1]) == count
            samples=[]
        elif parts[0]=="C":
            samples.append(Sample(*map(val, parts[1:])))
        elif parts[0]=="END":
            assert len(parts)==144
            yield cases[count], samples, list(map(val,parts[1:]))
            count+=1
        elif not (line.startswith("VCD info:") or "$finish" in line):
            raise ValueError(line)
    assert count==len(cases)
