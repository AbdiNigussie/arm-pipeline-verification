"""Lock in the behavior observed at the pinned upstream revision."""
import csv
import json
import isa
from checker import check, Divergence
from programs import directed
from sim import simulator, simulate, BUILD
from source import OUT, baseline

KNOWN = {
    "waw":"pending_waw","collision":"retry_required","second_mul":"exclusive_multiplier",
    "stale_bypass":"write_value","store_pending":"stale_read","late_store":"stale_read",
    "late_flush":"pipeline_write","mul_predicate":"mul_launch","mov_after_r0":"write_value",
    "reset_mid_mul":"reset_side_effect","reset_inflight":"reset_side_effect",
    "reset_near_finish":"reset_side_effect","overwrite_lost":"retry_required",
}


def run():
    isa.self_test()
    baseline()
    cases = directed()
    found = {}
    with (OUT/"original_directed.csv").open("w",newline="") as f:
        w = csv.writer(f,lineterminator="\n")
        w.writerow(["program","status","cycle","check","dynamic_id","expected","observed","final_dump_matches"])
        for case, data, final in simulate(simulator(),cases):
            _, regs, ram = isa.run(case.code)
            matches = int(final == regs+ram) if case.reset_at<0 else ""
            try:
                check(case,data,final)
            except Divergence as exc:
                found[case.name]=exc.field
                w.writerow([case.name,"FAIL",exc.cycle,exc.field,exc.ident,exc.expected,exc.actual,matches])
            else:
                w.writerow([case.name,"PASS","","","","","",matches])
    assert found == KNOWN,found
    print(f"Original core: {len(cases)-len(found)} passed, {len(found)} known failures reproduced")


def replay(case, fixed=False):
    trace=[]
    _,data,final = next(simulate(simulator(fixed),[case],wave=True))
    status = "PASS"
    try:
        counts = check(case,data,final,trace)
        print(counts)
    except Divergence as exc:
        status = str(exc)
        if fixed:
            raise
    print(case.name, status)
    print("hex", " ".join(f"{word:08x}" for word in case.code))
    (BUILD/"events.jsonl").write_text("".join(json.dumps(r)+"\n" for r in trace))
    return status, trace


if __name__=="__main__":
    run()
