"""Pipeline shadow IDs. Use stalls to transport identity, never to predict a result."""
from dataclasses import dataclass
from isa import BUBBLE, run


class Divergence(AssertionError):
    def __init__(self, cycle, field, ident, expected, actual):
        self.cycle, self.field, self.ident = cycle, field, ident
        self.expected, self.actual = expected, actual
        super().__init__(f"cycle={cycle} id={ident} check={field} expected={expected} observed={actual}")


@dataclass
class Token:
    seq: int
    pc: int
    word: int
    step: object = None
    written: bool = False


def check(case, rows, final, trace=None):
    expected, regs, ram = run(case.code)
    cold_state = [0]*143
    stats = dict(cycles=0,instructions=0,busy=0,blocked_reads=0,conflicts=0,overlap=0,
                 flushes=0,decode_stalls=0,retries=0,multiplies=0,first_conflict=0)
    d = e = m = pending = retry = None
    pc = flags = seq = index = 0
    killed = set()
    def same(field, want, got, t=None):
        if want != got:
            raise Divergence(cycle,field,t.seq if t else "-",want,got)
    def log(t, event, **kw):
        if trace is not None:
            trace.append(dict(cycle=cycle,id=t.seq if t else None,pc=t.pc if t else None,
                             bits=f"{t.word:08x}" if t else None,valid=int(t is not None),
                             killed=int(t is not None and t.seq in killed),event=event,**kw))
    def kill(t):
        if t:
            killed.add(t.seq)
            log(t,"kill")
    def write(t, desc):
        same("write_enable",1,x.we,t)
        same("write_destination",t.step.dest,x.wa,t)
        same("write_value",t.step.value,x.wd,t)
        same("duplicate_or_killed_write",False,t.written or t.seq in killed,t)
        t.written = True
        cold_state[x.wa] = x.wd
        log(t,desc,rd=x.wa,value=x.wd)

    for cycle,x in enumerate(rows):
        if case.reset_at >= 0 and cycle >= case.reset_at:
            if cycle == case.reset_at:
                same("outstanding_at_reset",True,pending is not None)
                for t in (d,e,m,pending,retry):
                    kill(t)
                log(None,"reset")
            same("reset_side_effect",(0,0,0,0,0),(x.we,x.wr,x.done,x.flag_en,x.start))
            same("reset_pending",0,x.busy_post)
            continue
        same("pc",pc,x.pc)
        same("fetch",case.code[pc//4] if pc < len(case.code)*4 else BUBBLE,x.word)
        for token,word,stage in [(d,x.d,"decode"),(e,x.e,"execute"),(m,x.m,"memory")]:
            if token:
                same(stage,token.word,word,token)
        same("retry_required",int(retry is not None),x.hold_w,retry)
        same("atomic_freeze",x.hold_w,x.hold)
        if x.hold:
            same("frontend_freeze",1,x.stall)
        if pending:
            same("pending_owner",pending.step.dest,x.owner,pending)
            same("busy_until_result",1,x.busy,pending)
        if x.busy:
            stats["busy"] += 1
        # Only retire the *identity* of the next architectural instruction here.
        # Its register result may arrive much later than a younger instruction's.
        step = None
        if e and not x.hold:
            same("extra_execute",True,index < len(expected),e)
            step = expected[index]
            same("architectural_pc",step.pc,e.pc,e)
            same("instruction",step.word,e.word,e)
            same("squashed_execute",False,e.seq in killed,e)
            same("predicate",int(step.passes),x.cond,e)
            e.step = step
            index += 1
            stats["instructions"] += 1
            if pending and step.passes:
                same("stale_read",False,pending.step.dest in step.reads,e)
                same("pending_waw",False,pending.step.dest == step.dest,e)
                if step.op != "mul":
                    stats["overlap"] += 1
            flags = step.flags
            log(e,"execute",order=index-1,op=step.op,condition=x.cond,
                flags=x.flags,flag_en=x.flag_en,branch=step.branch)
        same("flag_enable",step.flag_en if step else 0,x.flag_en,e)
        same("flags",flags,x.flags,e)
        launch = step is not None and step.op=="mul" and step.passes
        same("mul_launch",int(launch),x.start,e)
        if launch:
            same("exclusive_multiplier",True,pending is None and x.state==0,e)
            same("capture_destination",step.dest,x.owner_post,e)
            same("mul_operands",step.value,(x.opa*x.opb)&0xffffffff,e)
            pending = e
            stats["multiplies"] += 1
            log(e,"launch",rd=x.owner_post)
        if pending and x.stall and d and index < len(expected) and expected[index].pc==d.pc:
            if pending.step.dest in expected[index].reads:
                stats["blocked_reads"] += 1

        # Branch prediction uses only architectural PC, condition and independent target.
        late = step and step.branch is not None and step.word>>28 != 14
        same("late_branch",int(bool(late)),x.late if not x.hold else 0,e)
        redirect = step.branch if late else None
        if not (late or x.hold or x.stall) and d and index < len(expected):
            upcoming = expected[index]
            early = upcoming.branch is not None and upcoming.word>>28 == 14
            same("early_branch",int(early),x.early,d)
            if early:
                redirect = upcoming.branch
        if redirect is not None:
            same("redirect",redirect,x.next_pc)
            stats["flushes"] += 1
        pc = redirect if redirect is not None else (pc if x.stall else pc+4)
        same("pc_after",pc,x.pc_post)

        store = m.step.store if m and not x.hold else None
        same("store_enable",int(store is not None),x.wr,m)
        if store:
            same("store",store,(x.addr,x.data),m)
            same("killed_store",False,m.seq in killed,m)
            cold_state[15+(x.addr-512)//4]=x.data
            log(m,"store",addr=x.addr,value=x.data)

        w = retry if x.hold else m
        if w:
            same("wb_identity",w.word,x.w,w)
        normal = w is not None and w.step.dest is not None and w.step.op!="mul"
        same("pipeline_write",int(normal),x.reg_w,w)
        if normal:
            same("normal_destination",w.step.dest,x.wa_w,w)
        if x.hold:
            stats["retries"] += 1
        retry = None
        if x.done:
            same("orphan_completion",True,pending is not None)
            if normal:
                stats["conflicts"] += 1
                if stats["multiplies"]==1:
                    stats["first_conflict"] = 1
                retry = w
                log(w,"deferred",winner=pending.seq)
            write(pending,"mul_complete")
            pending = None
        elif normal:
            write(w,"write")
        else:
            same("orphan_write",0,x.we)
        if x.stall:
            stats["decode_stalls"] += 1
        if not x.hold:
            m = e
            if x.flush_e:
                if not x.stall:
                    kill(d)
                e = None
            else:
                e = d
            if x.flush_d:
                if x.stall:
                    kill(d)
                d = None
            elif not x.stall:
                if x.word==BUBBLE:
                    d = None
                else:
                    d = Token(seq,x.pc,x.word)
                    seq += 1
                    log(d,"accept")
        if not stats["cycles"] and index == len(expected) and not any((d,e,m,pending,retry)):
            stats["cycles"] = cycle+1
    if case.reset_at<0:
        same("drain_timeout",len(expected),index)
        same("lost_result",False,bool(d or e or m or pending or retry))
        same("drained",True,stats["cycles"]>0)
        same("shadow_state",regs+ram,cold_state)
    for slot,(want,got) in enumerate(zip(cold_state,final)):
        same(f"final_{slot}",want,got)
    return stats
