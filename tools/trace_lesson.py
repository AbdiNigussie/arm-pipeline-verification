"""Build the offline, edge-by-edge ARM lesson from the two small stored Icarus dumps."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results"
STEPS = range(34, 41)


def edges(path):
    # Sample the complete previous timestep. VCD can list clock changes last.
    text = path.read_text()
    assert "$timescale\n\t1ps" in text
    header, values = text.split("$enddefinitions $end")
    keys = {}
    for line in header.splitlines():
        if line.startswith("$var "):
            words = line.split()
            keys[words[3]] = words[4]
    state = {}
    changes = re.split(r"^#(\d+)$", values, flags=re.M)
    result = []
    for timestamp, body in zip(changes[1::2], changes[2::2], strict=True):
        previous = state.copy()
        for line in body.splitlines():
            if not line or line.startswith("$"):
                continue
            if line.startswith("b"):
                bits, name = line[1:].split()
            else:
                bits, name = line[0], line[1:]
            state[keys[name]] = None if set(bits) - set("01") else int(bits, 2)
        if previous.get("rst") == 0 and previous["clk"] != state["clk"]:
            assert state["clk"] == 1-len(result)%2
            result.append((int(timestamp),previous))
    return list(zip(result[::2],result[1::2],strict=True))


def request(enable, rd, value):
    if not enable:
        return "Idle"
    assert rd is not None and value is not None
    return f"R{rd} ← {value}"


def panel(name, build, samples, tick):
    (rise, before), (fall, data) = samples[tick]
    assert rise == (65 + 10*tick)*1000 and fall == rise+5000
    hold = before["Real_StallW"]
    proposal = request(data["RegWriteW"], data["WA3W"], data["ResultW"])
    written = request(data["Final_WE3"], data["Final_WA3"], data["Final_WD3"])
    instruction = data["InstrW"]
    return f"""<article class="{build}"><h2>{name}</h2>
    <div class="edge">↑ {rise//1000} ns · stage update</div>
    <dl><dt>Real_StallW before ↑</dt><dd>{hold} · {'hold W' if hold else 'advance W'}</dd></dl>
    <div class="edge">↓ {fall//1000} ns · register file</div>
    <dl><dt>Instruction in W</dt><dd>0x{instruction:08x}</dd>
    <dt>Pipeline request</dt><dd>{proposal}</dd>
    <dt>Mul_Done before ↓</dt><dd>{data['Mul_Done']}</dd></dl>
    <div class="write"><span>Actual port write</span><b>{written}</b></div></article>"""


def render():
    original, repaired = [edges(OUT/(build+"_collision.vcd")) for build in ("original","repaired")]
    events = [json.loads(x) for x in (OUT/"repaired_collision.jsonl").read_text().splitlines()]
    assert any(e["cycle"]==36 and e["id"]==33 and e["event"]=="deferred" and
               e["winner"]==2 for e in events)
    for trace in (original,repaired):
        assert trace[36][1][1]["Mul_Done"] == 1
        assert trace[36][1][1]["Final_WD3"] == 63
    assert [t[37][0][1]["Real_StallW"] for t in (original,repaired)] == [0,1]
    assert [t[37][1][1]["Final_WD3"] for t in (original,repaired)] == [104,101]
    notes = [
        "The multiplier is still busy. Independent results can use the register file. Find the request that reaches W two clocks from now.",
        "The next falling edge has two contenders. Predict where the younger result will wait if the multiplier wins.",
        "ID 2 wins the shared port for 7 × 9. The ordinary pipeline is also offering ID 33. Which signal must still be high at the next rising edge?",
        "The original completion pulse has ended. W advances and loses ID 33. The proposed repair remembers the conflict, holds W and writes 101 to R6.",
        "The held stage can now move. Find the write to R7 that the original performed one cycle earlier. The retry costs one tick.",
        "The original writes the final sum. That sum depends on the multiply and R1, so checking it alone would miss the lost independent write.",
        "The repaired version now writes the same sum. R6 distinguishes the two outcomes. In the separate overwrite_lost case a later write hides the loss."
    ]
    sections=[]
    controls=[]
    css=[]
    for tick,note in zip(STEPS,notes,strict=True):
        active = " checked" if tick==36 else ""
        controls.append(f'<input type="radio" name="tick" id="t{tick}"{active}><label for="t{tick}">{tick}</label>')
        css.append(f"#t{tick}:checked ~ #s{tick} {{display:block}}")
        a = panel("Original core","original",original,tick)
        b = panel("Repair overlay","repaired",repaired,tick)
        sections.append(f'<section id="s{tick}"><div class="pair">{a}{b}</div><p class="note"><strong>Cycle {tick}</strong>　{note}</p></section>')
    return (ROOT/"lesson.html.in").read_text(encoding="utf8").replace(
        "@CSS@", "\n".join(css)).replace("@PICK@", "\n".join(controls)).replace(
        "@STEPS@", "\n".join(sections))


if __name__ == "__main__":
    (OUT/"collision.html").write_text(render(),encoding="utf8",newline="\n")
