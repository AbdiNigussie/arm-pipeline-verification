# When a multiply steals the write port

An older multiply can finish after a younger ADD. Which result reaches the register file when both arrive together? This experiment attaches a checker to the ARM module from [MotorControl-SoC at 063eba8](https://github.com/AbdiNigussie/MotorControl-SoC/tree/063eba85d8478b8a81c7bf296575f9af8969dc18). The existing five-stage processor, iterative multiplier, destination tracking, forwarding, branch redirection and shared port belong to that project. The adapter, oracle, regression, temporary repair and blocking experiment were added here with AI assistance.

## Reproduce

Use Python 3.10 or newer with assertions enabled. Run `python3 tools/audit.py` to check the saved evidence using the standard library. To rebuild in a clean temporary directory, start at this repository's root on Linux or WSL with Git, GNU Make and Icarus Verilog 12. The existing hardware stays in its own repository. Use a new sibling directory for the clone below, or set `ARM_ROOT` to an existing checkout at that exact revision.

```sh
git clone --no-checkout https://github.com/AbdiNigussie/MotorControl-SoC.git ../MotorControl-SoC
git -C ../MotorControl-SoC checkout --detach 063eba85d8478b8a81c7bf296575f9af8969dc18
export ARM_ROOT=$(realpath ../MotorControl-SoC)
make reproduce
```

The local handoff also supports `../inputs/arm` without setting an environment variable. [source.py](source.py) verifies all upstream Verilog blobs against [pinned.json](pinned.json), allowing Git line-ending conversion. No upstream RTL is vendored. Build products stay under ignored `build/`.

```sh
python3 source.py                       # observe the original SoC test
python3 run.py --replay collision        # print first divergence and hex
python3 run.py --replay collision --fixed
python3 run.py --replay random_0014
python3 run.py                          # directed, faults, timings, 24 random programs
python3 run.py --full                   # regenerate the 1,000-program results
python3 xsim_check.py                   # optional Vivado + Icarus cross-check
```

Replay is diagnostic. It prints the original failure and writes `build/events.jsonl` and `build/collision.vcd`. The regression fails if the baseline diverges from its known outcomes or the repaired build fails. Quick runs leave the previous full random summary untouched. An expected failure on the original still describes a real violation of the tested contract.

## Existing design and test additions

```text
Existing hardware
 Fetch → Decode → Execute → Memory → Writeback ──┐
           │          └→ MCycle + saved Rd ──────┴→ mux → falling-edge RF
           └→ early B                 Busy → HazardUnit → stall / flush

Test setup
 Program ─┬→ external ARM + test RAM → two-edge adapter → stage IDs ──┐
          └→ sequential subset model → ordered expected effects ──────┴→ compare
 Optional build edits → interlock, retry, MOV and reset fixes
 Optional control     → hold younger decode until multiplier completes
```

### Baseline and signal map

The project selects synthesis module `TOP` and simulation module `tb_Processor_System`. The synthesis-only source contains two TOP definitions and is excluded. The untouched simulation testbench instantiates `uut` (Wrapper), which instantiates `ARM1`. Its 10 ns clock and active-high reset are testbench choices. [observe.sv](observe.sv) samples the original test at 20 µs before its 20.17 µs finish.

| Source | Observed signals and contract |
|---|---|
| Wrapper3.v | PC indexes 128 ROM words. Constant memory below 0x200. Variable RAM 0x200–0x9fc aliases on bits 8 through 2. PWM at 0xa00 and CORDIC at 0xb00. Self-branch EAFFFFFE is a software wait loop. |
| ARM3.v, ProgramCounter.v | PCF, InstrD/E/M/W, NextPC, Real_StallD/E/W, FlushD/E. Posedge stages. Decode reads PC+8. BranchTakenD redirects AL branches. PCSrcE resolves conditional redirects. |
| Decoder.v, CondLogic.v, ALU.v | CondEx, FlagW, N/Z/C/V, SrcAE, WriteDataE. Flags update on rising edges when the predicate and enable pass. |
| Hazard unit.v | ForwardAE/BE select M/W or saved multiply data. ForwardM can supply a load to a store. Original design tracks one destination. |
| MCycle.v, ARM3.v | Start, state, count, M_BusyE, M_WA3E, M_Busy_Prev, Mul_Done. Launch plus 32 iterations. The original falling-edge busy sample generates a short completion pulse. |
| RegisterFile.v | RF1.WE3/A3/WD3 are sampled before the falling edge. R0–R14 initialize once. R15 is external. The architectural registers and flags have no general reset clearing contract. |
| ARM memory ports | MemWrite, OpResult, WriteData are checked at the rising edge. The standalone adapter supplies asynchronous reads and a private zeroed 128-word window at 0x200–0x3fc. |

The testbench's final message still says PWM. The active ROM starts CORDIC with 0xc910. The observer counted 16 iterations and internal X/Y of 46,341/46,342. The original delay word E1A00000 (MOV R0,R0) fell through to ADD, doubling the address repeatedly. R0 ended at 738,197,504 and both readbacks were zero. With MOV fixed, R0 stayed 2,816 and R4/R5 read 46,341/46,342. See [original](results/cordic_original.txt) and [corrected](results/cordic_fixed.txt). The one-unit difference in X and Y is retained. Icarus also warns about truncation at Extend, which consumes only the intended low 24 instruction bits.

### ISA boundary

| Forms exercised | Checks and limits |
|---|---|
| ADD, SUB, AND, ORR | imm8 or unshifted registers within this subset. S variants check NZCV for arithmetic, NZ with preserved CV for logic. |
| CMP, CMN, predication | Compare flags with no destination. EQ, NE and randomized ARM predicates, AL, and failed conditional effects. [Event counts](results/isa_counts.csv) cover the generated corpus only. |
| MUL | Low 32 bits, unshifted registers, including R0 destination and failed predicates. Original issue ignores a false predicate. No accumulate, MULS or division claims. |
| MOV | Immediate and register delay forms tested. Requires repair for general nonzero R0. |
| B | Signed word displacement from PC+8, early AL and late conditional branches. Includes a bounded backward loop. No link or writes to PC. |
| LDR, STR | Positive immediate, aligned word, no writeback. Includes store data forwarding. Negative offsets, byte modes, shifts, interrupts, exception behavior and arbitrary ARM software are outside scope. |

[isa.py](isa.py) evaluates each program before simulation. Its literal instruction self-tests check flags, PC-relative reads, skipped writes, memory and a taken branch. [adapter.sv](adapter.sv) initializes only between cases, then drives inputs and samples signals. A cold start drains six inactive clocks. Fetch past program end presents a condition-false filler. Reset cases stop fetching, assert reset for three ticks, cancel in-flight effects and check for late leaks. This tests cancellation, without promising a full architectural reset or post-reset boot.

[checker.py](checker.py) assigns an ID at IF/ID admission, follows holds, logs kills, checks accepted EX instructions in architectural order and associates later events with those IDs. The oracle never follows a DUT branch or reads DUT data. It predicts an effect once, even if the instruction stays in EX. It checks pending reads, owners, WAW, concurrent launches, register and memory effects, branch targets, flag enables, drain and final state. The scoreboard expects this implementation's specific one-edge retry protocol. Other arbitration policies need matching transport rules. The [branch trace](results/branch.jsonl) shows ID 5 killed while older ID 2 completes at cycle 36.

## The lost ADD

Download the [offline trace lab](results/collision.html) and open it locally. Select cycles 34–40 to see both designs side by side. [The generator](tools/trace_lesson.py) samples the previous complete VCD timestamp at each edge and checks the conflicting IDs against the repaired event log. Rebuild from the repository root with `python3 tools/trace_lesson.py`.

| Cycle from first fetch | Event in [collision trace](results/repaired_collision.jsonl) |
|---|---|
| 4 | ID 2 starts 7 × 9 into R3. |
| 6 onward | Younger independent results reach the RF before ID 2. |
| 36 | ID 33 requests R6 ← 101. ID 2 takes the same falling edge for R3 ← 63. |
| 37 | Original Real_StallW is already low. ID 33 disappears. Repaired W holds and replays ID 33. |
| 40 | Repaired ID 36 writes R4 ← 70. The program drains after 41 ticks. |

Inspect [original VCD](results/original_collision.vcd), [repaired VCD](results/repaired_collision.vcd) and [first divergence](results/first_divergence.txt). In `overwrite_lost`, instruction 33 writes R9 ← 11 and the next instruction overwrites it with 22. Final state matches despite the lost write. In `late_flush`, the flushed all-zero encoding can write R0 while Z is set. That extra write also escapes a final dump.

[repair.py](repair.py) transforms verified build copies. The falling edge remembers an actual conflict, retaining W and upstream stages for the next rising edge. Memory writes and flag updates are gated during retry. An interlock protects source reads, store data, competing destinations and second launches. A stale multiply bypass is disabled once the RF contains the result. Issue respects predicates. A condition-false decode bubble, reset gating and MOV handling address the remaining directed failures. Original inputs remain unchanged. This is a simulation-verified patch proposal, without FPGA timing or full ISA sign-off.

## Results and controls

[XSim 2024.1 versus Icarus](xsim.csv) matched all 26 directed cases on both versions of the core. For passing tests the script compares the event sequence and counters. For a failure it compares the prefix and exact first divergence. It compares the final register and memory dump in either case. The CSV stores SHA-256 of canonicalized event JSON for each comparison. These are repeated checks on the same inputs. Run with Vivado's bin directory on PATH. XSim requires a default timescale for upstream modules lacking a directive, supplied as 1 ns / 1 ps at elaboration. The warnings for the unconnected PCS port and wide instruction input remain visible in the local elaboration log.

* [Directed baseline](results/original_directed.csv) passed 13 of 26. [Repaired](results/repaired_directed.csv) passed 26 of 26. [Injected faults](results/faults.csv) are separate. Removing a physical multiply write, releasing a consumer early and dropping retry all failed the intended checks on passing controls.
* [Seed 2027](results/random.json) produced 1,000 different instruction streams. Original passed 117. Repaired passed 1,000, executing 36,539 instructions with 1,625 multiply launches, 481 conflicts, 481 retries and 306 taken branches. These programs deliberately concentrate hazards. First-failure counts do not estimate a field defect rate. The summary records a replay name per failure class and a corpus hash.
* [Cross coverage](results/coverage.csv) uses the first multiply and first chosen target. RAW-A, RAW-B, store, WAW, next multiply and independent target cross four gap ranges and conflict/no conflict. All 25 feasible bins hit. The 23 impossible bins follow from this generator. The 31st independent write meets completion. With fewer fillers, dependent targets wait. An independent target and its tail can still produce that write in the 1–30 range. The zero-gap tail is too short. The 24 smoke programs are a prefix.

### Controlled experiment

[Timing CSV](results/timing.csv) has 45 programs × two source variants × two issue policies. The control adds M_BusyE to decode interlock, retaining multiplier latency, memory, branch machinery and program. The first fetch is tick zero. Count through the last effect or pipeline drain inclusive. CPI divides elapsed cycles by instructions reaching EX once, including failed predicates. Busy covers launch and iterations. Blocked reads, front-end holds, overlap (younger passing non-multiply EX during pending work), conflicts, retries and redirects are diagnostics that can coincide. Never add those counts to derive total ticks.

| Program | Blocking | Original | Repaired | Blocking / repaired |
|---|---:|---:|---:|---:|
| Immediate consumer | 40 | 40 | 40 | 1.000 |
| 24 independent operations | 64 | 40 | 40 | 1.600 |
| Four dependent products | 142 | 142 | 142 | 1.000 |
| Four-term dot product, sum 507 | 155 | 147 | 147 | 1.054 |
| 33 independent writes | 73 | fails | 41 | 1.780 |

The blocking values here agree for both sources. The dot product stages the next inputs during multiply. The chain offers no such work. Gaps 31–40 break the original, so the [original cycle](results/original_cycles.svg) and [CPI](results/original_cpi.svg) plots stop at 30. The repaired plots below include the retry. These ratios assume equal clocks on the same program and say nothing about measured application latency.

![Elapsed cycles](results/repaired_cycles.svg)
![CPI](results/repaired_cpi.svg)

## Provenance

This standalone import preserves the verification evidence from the private architecture portfolio at `8d3357b63f31`. Processor ownership and original contributions remain with the upstream project. The import commit represents packaging of the AI-assisted verification work.
