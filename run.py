"""Run this file from the repository root. All evidence comes from live Icarus simulations."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
import shutil

import isa
import original
from checker import check, Divergence
from programs import directed, random_programs, timing_cases
from sim import simulate, simulator, variant
from source import BUILD, OUT, baseline


def save(name, records):
    path = OUT / (name+".csv")
    with path.open("w", newline="") as out:
        w=csv.DictWriter(out, list(records[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(records)


def regress(cases, fixed=True, block=False):
    results = {}
    cmd=simulator(fixed,block)
    for i in range(0,len(cases),50):
        for case,data,final in simulate(cmd,cases[i:i+50]):
            try:
                counts=check(case,data,final)
                if block:
                    assert not counts["overlap"] and not counts["conflicts"],case.name
                results[case.name]=counts
            except Divergence as exc:
                if fixed:
                    print(case.name, " ".join(f"{w:08x}" for w in case.code))
                    raise
                results[case.name]={"failure":exc}
    return results


def measure():
    cases=list(timing_cases())
    assert isa.run(cases[-1].code)[2][0]==507
    rows=[]
    for fixed in (False,True):
        nb=regress(cases,fixed)
        block=regress(cases,fixed,True)
        for case in cases:
            n,b = nb[case.name],block[case.name]
            ref=isa.run(case.code)[0]
            pair="failure" not in n and "failure" not in b
            if pair:
                assert n["instructions"]==b["instructions"]==len(ref)
                assert n["busy"]==b["busy"]==33*n["multiplies"]
            for mode,entry in [("blocking",b),("nonblocking",n)]:
                stats = dict.fromkeys(["cycles","instructions","busy","blocked_reads","conflicts",
                       "overlap","flushes","decode_stalls","retries","multiplies","first_conflict"],"")
                if "failure" in entry:
                    status = entry["failure"].field
                    cpi=""
                else:
                    stats.update(entry)
                    status="PASS"
                    cpi=round(entry["cycles"]/entry["instructions"],6)
                rows.append(dict(core="repaired" if fixed else "original",case=case.name,
                         gap=case.name.split("_")[-1] if case.group else "",mode=mode,
                         status=status,**stats,cpi=cpi,
                         paired_ratio=round(b["cycles"]/n["cycles"],6) if pair else ""))
    save("timing",rows)


def fault_checks():
    cases={c.name:c for c in directed()}
    rows=[]
    for fixed,fault,name,field in [(False,"drop_mul","immediate_raw","write_enable"),
                                 (True,"early_release","immediate_raw","stale_read"),
                                 (True,"drop_retry","collision","retry_required")]:
        c=cases[name]
        assert regress([c],fixed)[name].get("cycles")
        _,data,final=next(simulate(simulator(fixed,False,fault),[c]))
        try:
            check(c,data,final)
        except Divergence as exc:
            assert exc.field==field,exc
            rows.append(dict(build="repaired" if fixed else "original",fault=fault,case=name,
                             control="PASS",detected=exc.field,cycle=exc.cycle,id=exc.ident))
        else:
            raise AssertionError(f"undetected fault {fault}")
    save("faults",rows)


def random_sweep(count,seed,save_results):
    cases=list(random_programs(count,seed))
    assert len({c.code for c in cases}) == count
    repaired = regress(cases)
    raw = regress(cases,False)
    outcomes=Counter()
    coverage=Counter()
    totals=Counter()
    opcounts=Counter()
    first={}
    for c in cases:
        r=repaired[c.name]
        f=raw[c.name].get("failure")
        key=f.field if f else "PASS"
        outcomes[key]+=1
        first.setdefault(key,c.name)
        for k in ("instructions","multiplies","overlap","conflicts","retries","flushes","blocked_reads"):
            totals[k]+=r[k]
        steps=isa.run(c.code)[0]
        for s in steps:
            opcounts[(s.op,int(s.passes))]+=1
        # All programs have the same 5-word setup, followed by a measured
        # number of executed fillers (destinations 6..8) then the target.
        gap=0
        for s in steps[5:]:
            if s.op=="add" and s.dest in (6,7,8):
                gap+=1
            else:
                break
        bucket="0" if gap==0 else "1-30" if gap<31 else "31" if gap==31 else "32+"
        coverage[(c.group,bucket,r["first_conflict"])]+=1
    print(f"seed={seed} distinct={count} repaired_pass={len(repaired)} original_outcomes={dict(outcomes)}")
    assert totals["conflicts"]==totals["retries"]
    if save_results:
        report = dict(seed=seed,distinct_programs=count,original_first_outcomes=dict(outcomes),
                      first_example=first,repaired_pass=len(repaired),repaired_events=dict(totals),
                      workload_sha256=hashlib.sha256(b"".join(bytes([len(c.code)])+
                            b"".join(w.to_bytes(4,"big") for w in c.code) for c in cases)).hexdigest())
        (OUT/"random.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
        save("isa_counts",[dict(op=op,predicate=cond,events=n) for (op,cond),n in sorted(opcounts.items())])
        bins=[]
        for kind in sorted({c.group for c in cases}):
            for gap in ("0","1-30","31","32+"):
                for conflict in (0,1):
                    # A W request at launch+32 corresponds to the 31st filler
                    # after the multiply. With <=30, non-independent targets interlock.
                    required = gap in ("31","32+")
                    impossible = (required and not conflict) or (not required and conflict and
                                  (kind!="independent" or gap=="0"))
                    n=coverage[kind,gap,conflict]
                    assert not (impossible and n),(kind,gap,conflict,n)
                    bins.append(dict(target=kind,gap=gap,conflict=conflict,programs=n,
                                     status="unreachable" if impossible else "hit" if n else "missing"))
        assert sum(row["programs"] for row in bins)==count
        save("coverage",bins)


def evidence():
    cases=directed()
    stats=regress(cases)
    save("repaired_directed",[dict(program=c.name,status="PASS",reset_at=c.reset_at,**stats[c.name]) for c in cases])
    collision=next(c for c in cases if c.name=="collision")
    for fixed in (False,True):
        name="repaired" if fixed else "original"
        status,trace=original.replay(collision,fixed)
        assert (status=="PASS")==fixed
        shutil.copyfile(BUILD/"events.jsonl",OUT/f"{name}_collision.jsonl")
        wave=(BUILD/"collision.vcd").read_text().split("$end",1)[1]
        (OUT/f"{name}_collision.vcd").write_text(wave.lstrip())
        if not fixed:
            (OUT/"first_divergence.txt").write_text(status+"\npython run.py --replay collision\n")
    original.replay(next(c for c in cases if c.name=="late_flush"),True)
    shutil.copyfile(BUILD/"events.jsonl",OUT/"branch.jsonl")
    fault_checks()
    measure()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--full",action="store_true")
    p.add_argument("--replay")
    p.add_argument("--fixed",action="store_true",help="use repaired design for replay")
    args=p.parse_args()
    if not __debug__:
        raise RuntimeError("run with Python assertions enabled")
    isa.self_test()
    if args.replay:
        cases=directed()+list(random_programs(1000))
        c=next((c for c in cases if c.name==args.replay),None)
        if not c:
            p.error("unknown replay program")
        original.replay(c,args.fixed)
        return
    original.run()
    baseline(variant(True),True)
    evidence()
    random_sweep(1000 if args.full else 24,2027,args.full)
    print("PASS: directed checks, known failures, faults, control pairs and random sweep")

if __name__=="__main__":
    main()
