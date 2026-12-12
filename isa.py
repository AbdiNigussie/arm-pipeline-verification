"""Sequential subset oracle. No DUT or adapter data enters this module."""
from dataclasses import dataclass

MASK = 0xffffffff
BUBBLE = 0xf0000000  # condition 15 never executes on this core
OPS = {0:"and", 2:"sub", 4:"add", 10:"cmp", 11:"cmn", 12:"orr", 13:"mov"}


@dataclass(frozen=True)
class Step:
    pc: int
    word: int
    op: str
    passes: bool
    reads: tuple
    dest: int | None
    value: int | None
    store: tuple | None
    flags: int
    flag_en: int
    branch: int | None


def condition(c, flags):
    n, z, carry, v = [bool(flags & x) for x in (8, 4, 2, 1)]
    return (z, not z, carry, not carry, n, not n, v, not v, carry and not z,
            not carry or z, n == v, n != v, not z and n == v, z or n != v, True, False)[c]


def signed(x):
    return x - (1 << 32) if x & (1 << 31) else x


def run(words, limit=256):
    regs = [0] * 15
    flags = pc = 0
    memory = [0] * 128
    steps = []
    while pc != len(words)*4:
        if pc % 4 or not 0 <= pc < len(words)*4 or len(steps) >= limit:
            raise ValueError(f"bad control flow at pc={pc}")
        w = words[pc//4]
        ok = condition(w >> 28, flags)
        assert w >> 28 < 15
        rd, rn, rm = (w >> 12) & 15, (w >> 16) & 15, w & 15
        def reg(i):
            return pc+8 if i == 15 else regs[i]
        value = store = branch = None
        en = 0
        if (w >> 24) & 15 == 10:
            op = "b"
            displacement = (w & 0xffffff) * 4
            if displacement >= 1 << 25:
                displacement -= 1 << 26
            if ok:
                branch = pc+8+displacement
            reads = ()
            rd = None
        elif w & 0x0ff0f0f0 == 0x00000090:
            op = "mul"
            rs = (w >> 8) & 15
            reads = (rs, rm)
            rd = rn
            value = reg(rs) * reg(rm) & MASK
        elif w & 0x0fe00000 == 0x05800000:
            address = reg(rn) + (w & 0xfff)
            if address % 4 or not 0x200 <= address < 0x400:
                raise ValueError("memory access outside the private RAM window")
            if w & (1<<20):
                op = "ldr"
                reads = (rn,)
                value = memory[(address - 0x200)//4]
            else:
                op = "str"
                reads = (rn, rd)
                if ok:
                    store = (address, reg(rd))
                    memory[(address-0x200)//4] = store[1]
                rd = None
        elif w & 0x0c000000 == 0:
            op = OPS[(w >> 21) & 15]
            imm = bool(w & (1<<25))
            if w & (0xf00 if imm else 0xff0):
                raise ValueError("only imm8 or unshifted register operations supported")
            reads = (() if op == "mov" else (rn,)) + (() if imm else (rm,))
            a, b = reg(rn), (w & 255) if imm else reg(rm)
            big = {"add": a+b, "cmn": a+b, "sub": a-b, "cmp": a-b,
                   "and": a&b, "orr": a|b, "mov": b}[op]
            value = big & MASK
            if ok and w & (1<<20):
                if op == "mov":
                    raise ValueError("MOVS is outside the verified subset")
                en = 2 if op in ("and", "orr") else 3
                nz = (8 if signed(value) < 0 else 0) | (4 if value == 0 else 0)
                if en == 3:
                    sub = op in ("sub", "cmp")
                    carry = a >= b if sub else big > MASK
                    math = signed(a) + (-signed(b) if sub else signed(b))
                    overflow = not -(1<<31) <= math < (1<<31)
                    flags = nz | (carry << 1) | overflow
                else:
                    flags = nz | (flags & 3)
            if op in ("cmp", "cmn"):
                assert w & (1<<20)
                rd = value = None
        else:
            raise ValueError(f"unsupported word {w:08x}")
        if not ok:
            rd = value = None
        if rd is not None:
            assert rd < 15
            regs[rd] = value
        steps.append(Step(pc, w, op, ok, reads, rd, value, store, flags, en, branch))
        pc = pc+4 if branch is None else branch
    return steps, regs, memory


def self_test():
    # Literal opcodes and expected snapshots worked independently of the assembler.
    steps, regs, mem = run([0xe28a1007, 0xe28a2009, 0xe0030291, 0xe353003f,
                            0x12833001, 0x02834002, 0xe58a4200, 0xe59a5200,
                            0xea000000, 0xe28a6001, 0xe04a7001])
    assert [(s.pc, s.dest, s.value, s.flags) for s in steps] == [
        (0,1,7,0),(4,2,9,0),(8,3,63,0),(12,None,None,6),(16,None,None,6),
        (20,4,65,6),(24,None,None,6),(28,5,65,6),(32,None,None,6),(40,7,0xfffffff9,6)]
    assert steps[6].store == (512,65) and mem[0] == regs[5] == 65
    assert steps[-2].branch == 40 and not steps[4].passes and regs[6] == 0
    steps, _, _ = run([0xe25a1001, 0xe2912001, 0xe18f300a])
    assert [s.flags for s in steps] == [8,6,6] and steps[-1].value == 16
    assert condition(10,9) and not condition(11,9) and condition(13,4)
    try:
        run([0xeafffffe], limit=3)
    except ValueError:
        pass
    else:
        raise AssertionError("unbounded branch accepted")
