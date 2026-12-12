"""Small instruction builders. R10 stays zero. No assembler or course fixtures."""
import random
from dataclasses import dataclass

@dataclass(frozen=True)
class Case:
    name: str
    code: tuple
    reset_at: int = -1
    group: str = ""


def dp(op, d, a, b, imm=False, s=False, cond=14):
    assert 0 <= b < (256 if imm else 15)
    return (cond<<28) | (int(imm)<<25) | (op<<21) | (int(s)<<20) | (a<<16) | (d<<12) | b


def const(d, n):
    return dp(4, d, 10, n, True)


def add(d, a, b):
    return dp(4, d, a, b)


def mul(d=3, a=1, b=2, cond=14):
    return (cond<<28) | (d<<16) | (a<<8) | 0x90 | b


def branch(skip, cond=14):
    return (cond<<28) | 0xa000000 | ((skip-1) & 0xffffff)


def mem(d, offset=0, load=False, cond=14):
    return (cond<<28) | 0x058a0200 | (int(load)<<20) | (d<<12) | offset


def cmp(a, n):
    return dp(10,0,a,n,True,True)


def filler(n, seed=0):
    return [const(6 + i%3, (seed+i*3+11)%251) for i in range(n)]


INIT = [const(1,7),const(2,9)]
CONSUMER = add(4,3,1)


def directed():
    def case(name, pre, reset=-1):
        return Case(name, tuple(pre), reset)
    start = INIT+[mul()]
    return [
        case("immediate_raw",start+[CONSUMER]),
        case("independent",start+filler(9)+[CONSUMER]),
        case("waw",start+[const(3,17),add(5,3,2)]),
        case("collision",start+filler(33)+[CONSUMER]),
        case("second_mul",start+[mul(4,2,2),add(5,3,4)]),
        case("chain",start+[mul(4,3,2),add(5,3,4)]),
        case("forward",INIT+[add(3,1,2),add(4,3,2),add(5,3,4)]),
        case("stale_bypass",start+[CONSUMER,const(3,11),add(5,3,1)]),
        case("store_pending",start+[mem(3),mem(4,load=True)]),
        case("late_store",start+filler(4)+[mem(3,4),mem(5,4,True)]),
        case("load_use",INIT+[mem(2),mem(3,load=True),add(5,3,2),mem(6,load=True),mem(6,8)]),
        case("branch_flush",start+[branch(1),const(8,88),CONSUMER]),
        case("late_flush",start+[cmp(1,7),branch(2,0),mul(8),mem(1),CONSUMER]),
        case("no_branch",INIT+[cmp(1,7),branch(1,1),const(4,44)]),
        case("cond_false",INIT+[cmp(1,7),dp(4,5,2,1,cond=1),mem(2,cond=1),dp(2,6,1,2,s=True)]),
        case("mul_predicate",INIT+[cmp(1,9),mul(cond=0),add(5,1,2)]),
        case("mov_after_r0", [const(0,7),0xe1a00000,0xe3a01001]),
        case("destination_zero",INIT+[mul(0),add(5,0,1)]),
        case("sign_wrap",[dp(2,1,10,1,True,True),const(2,27),mul(),CONSUMER]),
        case("flags",INIT+[dp(11,0,1,2,s=True),dp(0,3,1,2,s=True),dp(12,4,1,2,s=True),
                          dp(2,5,1,2,s=True),dp(4,6,5,2,s=True)]),
        case("read_pc",[dp(4,1,15,4,True),dp(4,2,15,8,True)]),
        case("countdown",[const(1,3),dp(2,1,1,1,True,True),branch(-2,1),const(7,1)]),
        case("reset_mid_mul",start,10),
        case("reset_inflight",start+[mem(1),const(9,33)],6),
        case("reset_near_finish",start,36),
        case("overwrite_lost",start+filler(30)+[const(9,11),const(9,22),CONSUMER]),
    ]


def random_programs(count, seed=2027):
    rng = random.Random(seed)
    for i in range(count):
        # Unique, legal initialization encodes i. Keep unpredictable payload values as well.
        base = [const(11,i&255), const(12,(i>>8)&255), const(1,rng.randrange(1,256)),
                const(2,rng.randrange(1,256)), mul()]
        kind = ("raw_a","raw_b","store","waw","next_mul","independent")[i%6]
        gap = rng.choice([0,1,2,8,29,30,31,32,33,34,38,rng.randrange(42)])
        target = {"raw_a":add(4,3,1),"raw_b":add(4,2,3),"store":mem(3),
                  "waw":const(3,53),"next_mul":mul(4,1,2),"independent":const(4,11)}[kind]
        code = base + filler(gap,rng.randrange(128)) + [target]
        off = rng.randrange(32)*4
        for _ in range(rng.randrange(2,9)):
            d, a, b = (rng.randrange(1,10) for _ in range(3))
            op = rng.randrange(8)
            if op < 4:
                code.append(dp((0,2,4,12)[op], d,a,b,s=bool(rng.randrange(2))))
            elif op == 4:
                code.extend([cmp(a,rng.randrange(5)),branch(1,rng.randrange(2)),const(d,rng.randrange(256))])
            elif op == 5:
                code.extend([mem(a,off),mem(b,off,True)])
            elif op == 6:
                code.append(mul(d,a,b,rng.choice([0,1,14,14])))
            else:
                code.append(dp(4,d,a,rng.randrange(256),True,cond=rng.randrange(15)))
        code += [mem(3,128), mem(5,128,True)]
        yield Case(f"random_{i:04d}",tuple(code),group=kind)


def timing_cases():
    for gap in range(41):
        yield Case(f"distance_{gap}",tuple(INIT+[mul()]+filler(gap)+[CONSUMER]),group="distance")
    yield Case("chain4",tuple(INIT+[mul(),mul(4,3,2),mul(5,4,1),mul(6,5,2),add(9,6,1)]))
    yield Case("independent_24",tuple(INIT+[mul()]+filler(24)+[CONSUMER]))
    yield Case("collision_33",tuple(INIT+[mul()]+filler(33)+[CONSUMER]))
    # Four unrolled terms. Prepare the next operands while the previous product runs.
    code = [const(9,0),const(1,2),const(2,3)]
    for a,b in [(5,7),(11,13),(17,19),(0,0)]:
        code += [mul(),const(1,a),const(2,b),add(9,9,3)]
    yield Case("dot4",tuple(code+[mem(9)]))
