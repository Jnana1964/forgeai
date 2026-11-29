"""Export the committed runs into a static site (site/index.html) that any static host can serve.

    python scripts/export_static.py

No model calls and no API key: the site only shows what is already in runs/. Live chat with a
generated agent needs a model key, so it stays local (streamlit run app.py).
"""
from __future__ import annotations

import html as _html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
OUT = ROOT / "site"
NICE = {"hr_policy": "HR policy assistant", "ship_spares": "Ship spares procurement"}


def load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _inline(t: str) -> str:
    t = _html.escape(t, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w])_([^_]+)_(?![\w])", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', t)
    return t


def md_to_html(md: str) -> str:
    """Small markdown subset used by the reports: headings, paragraphs, bullet lists, tables, bold, italics, code."""
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", ln)
        if m:
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
            i += 1
        elif ln.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                head = "".join(f"<th>{_inline(c)}</th>" for c in rows[0])
                body = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
                out.append(f"<table><tr>{head}</tr>{body}</table>")
        elif re.match(r"^\s*[*-]\s+", ln):
            items = []
            while i < len(lines) and re.match(r"^\s*[*-]\s+", lines[i]):
                items.append(re.sub(r"^\s*[*-]\s+", "", lines[i]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(r"^(#{1,4}\s|\s*[*-]\s+|\s*\|)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)


def collect() -> list[dict]:
    runs = []
    for d in sorted(p for p in RUNS.iterdir() if (p / "run_summary.json").exists()):
        res = {r["case_id"]: r for r in (load(d / "final_results.json") or [])}
        cases = (load(d / "06_evalset.json") or {}).get("cases", [])
        runs.append({
            "id": d.name,
            "name": NICE.get(d.name, d.name.replace("_", " ")),
            "brief": (d / "input_brief.txt").read_text(encoding="utf-8").strip() if (d / "input_brief.txt").exists() else "",
            "score": (load(d / "run_summary.json") or {}).get("final_score", {}),
            "report_html": md_to_html((d / "REPORT.md").read_text(encoding="utf-8")) if (d / "REPORT.md").exists() else "",
            "requirements_html": md_to_html((d / "requirements.md").read_text(encoding="utf-8")) if (d / "requirements.md").exists() else "<p>No requirements file.</p>",
            "cases": [
                {"id": c["id"], "type": c["type"].replace("_", " "), "split": c["split"], "question": c["question"],
                 "passed": res.get(c["id"], {}).get("verdict", {}).get("passed"),
                 "note": res.get(c["id"], {}).get("verdict", {}).get("reason", "")}
                for c in cases
            ],
        })
    return runs


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ForgeAI</title>
<style>
:root {--bg:#000; --fg:#fff; --mut:#a3a3a3; --dim:#737373; --line:#1f1f1f; --card:#0d0d0d;}
* {box-sizing:border-box;}
body {margin:0; background:var(--bg); color:var(--fg); font-family: "Source Sans 3", "Segoe UI", system-ui, sans-serif;}
.mono {font-family: ui-monospace, "JetBrains Mono", Consolas, monospace;}
.wrap {max-width:1000px; margin:0 auto; padding:2.2rem 2rem 4rem;}
#splash {position:fixed; inset:0; background:#000; cursor:pointer; z-index:10;}
#splash .in {max-width:860px; margin:11vh auto 0; padding:0 2rem;}
.logo {width:46px; height:46px; border-radius:11px; background:#fff; color:#000; font-weight:800; font-size:1.35rem; display:flex; align-items:center; justify-content:center; margin:6rem 0 1.6rem;}
.type {font-size:2.1rem; color:var(--mut); white-space:nowrap; overflow:hidden; border-right:3px solid #fff; width:0;
       animation: typing 1.6s steps(19,end) .3s forwards, caret .5s step-end 4, caretoff .1s linear 2.1s forwards;}
.type b {color:#fff;}
.sub {color:var(--mut); font-size:1.05rem; line-height:1.6; margin-top:1.2rem; opacity:0; animation: fade .6s ease 2s forwards;}
.meta {color:var(--dim); font-size:.8rem; margin-top:1.4rem; opacity:0; animation: fade .6s ease 2.3s forwards;}
@keyframes typing {to {width:19ch}} @keyframes caret {50% {border-color:transparent}} @keyframes caretoff {to {border-color:transparent}} @keyframes fade {to {opacity:1}}
h1.t {font-size:3rem; margin:.2rem 0 .3rem; letter-spacing:-.02em;}
.cap {color:var(--mut); margin:0 0 1.6rem;}
.tabs {display:flex; gap:1.6rem; border-bottom:1px solid var(--line); margin-bottom:1.4rem;}
.tabs button {background:none; border:none; color:var(--mut); font-size:1rem; padding:.6rem 0; cursor:pointer; border-bottom:2px solid transparent;}
.tabs button.on {color:#fff; border-bottom-color:#fff;}
select {background:var(--card); color:#fff; border:1px solid #2a2a2a; border-radius:8px; padding:.55rem .7rem; font-size:.95rem; width:100%; margin-bottom:1.2rem;}
.kpis {display:grid; grid-template-columns:repeat(4,1fr); gap:.8rem; margin-bottom:1.4rem;}
.k {border:1px solid var(--line); border-radius:10px; padding:.8rem 1rem; background:var(--card);}
.k .l {color:var(--dim); font-size:.72rem; text-transform:uppercase; letter-spacing:.12em;} .k .v {font-size:1.6rem; font-weight:700; margin-top:.2rem;}
.md {line-height:1.6; color:#e5e5e5;} .md h1 {font-size:1.7rem;} .md h2 {font-size:1.25rem; margin-top:1.8rem; border-bottom:1px solid var(--line); padding-bottom:.3rem;}
.md table {border-collapse:collapse; width:100%; font-size:.85rem; display:block; overflow-x:auto;} .md th, .md td {border:1px solid var(--line); padding:.35rem .5rem; text-align:left;}
.md code {background:#151515; padding:.05rem .3rem; border-radius:4px;} .md a {color:#fff;}
table.cases {width:100%; border-collapse:collapse; font-size:.88rem;} table.cases td, table.cases th {border-bottom:1px solid var(--line); padding:.5rem .4rem; text-align:left; vertical-align:top;}
table.cases th {color:var(--dim); font-weight:500; font-size:.75rem; text-transform:uppercase; letter-spacing:.1em;}
.ok {color:#fff;} .no {color:var(--dim);}
.box {border:1px solid var(--line); border-radius:10px; padding:1rem 1.2rem; background:var(--card); line-height:1.6; color:#e5e5e5;}
pre {background:#0d0d0d; border:1px solid var(--line); border-radius:8px; padding:.8rem 1rem; overflow-x:auto;}
.brief {color:var(--mut); font-style:italic; margin:-.4rem 0 1.2rem;}
@media (max-width:700px) {.kpis {grid-template-columns:repeat(2,1fr);} .type {font-size:1.5rem;} h1.t {font-size:2.2rem;}}
</style></head><body>
<div id="splash" onclick="this.remove()"><div class="in">
  <div class="logo">F</div>
  <div class="type mono">welcome to <b>ForgeAI</b></div>
  <div class="sub">Write one paragraph and hand over a folder of documents.<br>ForgeAI generates the agent, tests it, fixes what fails and reports what still does.</div>
  <div class="meta mono">__META__</div>
  <div class="meta mono" style="margin-top:2.6rem; animation-delay:2.8s">click to begin</div>
</div></div>
<div class="wrap">
  <h1 class="t">ForgeAI</h1>
  <p class="cap">Turns a one paragraph brief and a folder of documents into a tested agent, with an honest report of what still fails.</p>
  <div class="tabs"><button class="on" data-t="rep">Run reports</button><button data-t="cases">Eval cases</button><button data-t="req">Requirements</button><button data-t="local">Run it yourself</button></div>
  <select id="run"></select>
  <div id="view"></div>
</div>
<script>
const RUNS = __DATA__;
const pct = x => x == null ? "n/a" : Math.round(x * 100) + "%";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let tab = "rep";
const sel = document.getElementById("run");
RUNS.forEach((r, i) => sel.add(new Option(r.name, i)));
function draw() {
  const r = RUNS[sel.value], v = document.getElementById("view");
  sel.style.display = tab === "local" ? "none" : "";
  if (tab === "rep") {
    const s = r.score;
    v.innerHTML = `<p class="brief">${esc(r.brief)}</p><div class="kpis">
      <div class="k"><div class="l">final score</div><div class="v">${pct(s.overall)}</div></div>
      <div class="k"><div class="l">dev</div><div class="v">${pct(s.dev)}</div></div>
      <div class="k"><div class="l">holdout</div><div class="v">${pct(s.holdout)}</div></div>
      <div class="k"><div class="l">cases passed</div><div class="v">${s.passed} / ${s.total}</div></div></div>
      <div class="md">${r.report_html}</div>`;
  } else if (tab === "cases") {
    v.innerHTML = `<table class="cases"><tr><th>id</th><th>type</th><th>split</th><th>question</th><th>result</th></tr>` +
      r.cases.map(c => `<tr><td class="mono">${esc(c.id)}</td><td>${esc(c.type)}</td><td>${esc(c.split)}</td><td>${esc(c.question)}<div class="no" style="font-size:.78rem">${c.passed ? "" : esc(c.note)}</div></td>
        <td class="${c.passed ? "ok" : "no"}">${c.passed ? "pass" : "fail"}</td></tr>`).join("") + `</table>`;
  } else if (tab === "req") {
    v.innerHTML = `<div class="md">${r.requirements_html}</div>`;
  } else {
    v.innerHTML = `<div class="box">This page is a static export of the committed runs, so it needs no server and no API key.
      Chatting with a generated agent, or running the factory on a new brief, calls a model, so it runs on your machine:
      <pre class="mono">git clone https://github.com/Jnana1964/forgeai.git
cd forgeai
pip install -r requirements.txt
copy .env.example .env      # add your GROQ_API_KEY
streamlit run app.py</pre>
      Source, prompts and full run artifacts: <a href="https://github.com/Jnana1964/forgeai" style="color:#fff">github.com/Jnana1964/forgeai</a></div>`;
  }
}
document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => {
  document.querySelectorAll(".tabs button").forEach(x => x.classList.remove("on"));
  b.classList.add("on"); tab = b.dataset.t; draw();
});
sel.onchange = draw; draw();
</script></body></html>
"""


def main() -> int:
    runs = collect()
    if not runs:
        print("No completed runs found under runs/.")
        return 1
    meta = f"{len(runs)} demo runs · " + " · ".join(f"{r['name'].split()[0]} {round(r['score'].get('overall', 0) * 100)}%" for r in runs)
    html = PAGE.replace("__DATA__", json.dumps(runs, ensure_ascii=False).replace("</", "<\\/")).replace("__META__", meta)
    OUT.mkdir(exist_ok=True)
    (OUT / "index.html").write_text(html, encoding="utf-8")
    print(f"Wrote {OUT / 'index.html'} with {len(runs)} runs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
