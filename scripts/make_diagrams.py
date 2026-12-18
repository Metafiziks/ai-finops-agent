#!/usr/bin/env python3
"""Draw the README diagrams as SVG into docs/images/.

    python3 scripts/make_diagrams.py            # write
    python3 scripts/make_diagrams.py --check    # fail if the files are out of date

Standard library only. The results chart reads the numbers from the committed decision.json files, and the
gates diagram from workload.toml, so neither can drift from the evidence. Colours follow the validated
categorical slots 1 to 3 and status palette (light and dark), switching with prefers-color-scheme.
"""

import json
import sys
import textwrap
import tomllib
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"

STYLE = """
  :root { --bg:#ffffff; --card:#f5f6f8; --line:#d8dce2; --grid:#e7e9ed; --t1:#191919; --t2:#5a5f68;
          --s1:#257de0; --s2:#f47230; --s3:#00b894; --good:#0a8f1f; --warn:#c98a00; --crit:#d23536;
          --good-bg:#e5f5e8; --warn-bg:#fdf1d4; --crit-bg:#fbe4e4; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#191919; --card:#232323; --line:#3b3b3b; --grid:#2d2d2d; --t1:#efefef; --t2:#a6a6a6;
            --s1:#338ced; --s2:#e76624; --s3:#00a888; --good:#0aac23; --warn:#fbb315; --crit:#eb6263;
            --good-bg:#16301b; --warn-bg:#3a2e0d; --crit-bg:#3b1c1c; }
  }
  text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: var(--t1); }
  .bg { fill: var(--bg); stroke: var(--line); }
  .card { fill: var(--card); stroke: var(--line); }
  .t2 { fill: var(--t2); }
  .b { font-weight: 600; }
  .grid { stroke: var(--grid); stroke-width: 1; }
  .axis { stroke: var(--line); stroke-width: 1; }
  .ref { stroke: var(--t2); stroke-width: 1.5; stroke-dasharray: 6 4; }
  .arrow { stroke: var(--t2); stroke-width: 2; fill: none; stroke-linecap: round; stroke-linejoin: round; }
  .arrowhead { fill: var(--t2); }
  .s1 { fill: var(--s1); } .s2 { fill: var(--s2); } .s3 { fill: var(--s3); }
  .good { fill: var(--good); } .warn { fill: var(--warn); } .crit { fill: var(--crit); }
  .good-bg { fill: var(--good-bg); } .warn-bg { fill: var(--warn-bg); } .crit-bg { fill: var(--crit-bg); }
  .tint { fill-opacity: .5; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
"""


class Svg:
    def __init__(self, width: int, height: int, title: str, description: str):
        self.w, self.h, self.parts = width, height, []
        self.title, self.description = title, description

    def add(self, markup: str) -> None:
        self.parts.append(markup)

    def rect(self, x, y, w, h, cls, rx=0, extra=""):
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" class="{cls}" {extra}/>')

    def text(self, x, y, s, size=14, cls="", anchor="start", extra=""):
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}" '
                 f'class="{cls}" {extra}>{escape(s)}</text>')

    def line(self, x1, y1, x2, y2, cls):
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" class="{cls}"/>')

    def arrow(self, x1, y, x2):
        self.add(f'<path d="M{x1:.1f} {y:.1f} H{x2 - 3:.1f}" class="arrow"/>'
                 f'<path d="M{x2:.1f} {y:.1f} l-9 -6 v12 z" class="arrowhead"/>')

    def circle(self, cx, cy, r, cls):
        self.add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" class="{cls}"/>')

    def icon(self, kind, cx, cy, colour_cls):
        """Status icons drawn as shapes, so no font has to supply them."""
        self.circle(cx, cy, 11, colour_cls)
        if kind == "check":
            self.add(f'<path d="M{cx - 5:.1f} {cy:.1f} l3.6 3.8 l6.4 -7.4" fill="none" stroke="#fff" '
                     f'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>')
        elif kind == "cross":
            self.add(f'<path d="M{cx - 4.5:.1f} {cy - 4.5:.1f} l9 9 M{cx + 4.5:.1f} {cy - 4.5:.1f} l-9 9" '
                     f'fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/>')
        else:
            self.add(f'<text x="{cx:.1f}" y="{cy + 5.5:.1f}" font-size="16" font-weight="700" fill="#fff" '
                     f'text-anchor="middle" style="fill:#fff">?</text>')

    def render(self) -> str:
        body = "\n".join(self.parts)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
                f'role="img" aria-labelledby="t d">\n<title id="t">{escape(self.title)}</title>\n'
                f'<desc id="d">{escape(self.description)}</desc>\n<style>{STYLE}</style>\n'
                f'<rect x=".5" y=".5" width="{self.w - 1}" height="{self.h - 1}" rx="16" class="bg"/>\n'
                f'{body}\n</svg>\n')


def wrap(text: str, width: int = 22) -> list[str]:
    return textwrap.wrap(text, width)


def heading(svg: Svg, title: str, sub: str) -> None:
    svg.text(48, 66, title, 28, "b")
    svg.text(48, 96, sub, 16, "t2")


def pill(svg, x, y, w, kind, label, colour, bg):
    svg.rect(x, y, w, 34, bg, 8)
    svg.icon(kind, x + 20, y + 17, colour)
    svg.text(x + 40, y + 22, label, 14.5, "b")


def pipeline() -> str:
    cases, held_out = _count("cases.jsonl"), _count("holdout.jsonl")
    s = Svg(1200, 560, "How ai-finops-agent works",
            "Five steps: take the agent's prompt, documents and eval cases; run every case against every model; "
            "grade the answers; decide on cost per successful task; a person reviews the pull request.")
    heading(s, "Is there a cheaper model that still does this job?",
            "Measure it on your own cases, then let a person decide.")
    x0, step, w, y, h = 48, 228, 192, 132, 322
    cards = [
        ("1", "Your agent", "What it is told, what it can look up, and what it is asked."),
        ("2", "Run it", "Every case against every model, three times each."),
        ("3", "Grade it", "A task succeeds if the answer is correct, cites its source and invents nothing."),
        ("4", "Decide", "Cost per successful task, against a quality floor, a safety rule and a time limit."),
        ("5", "Human review", "The result is a pull request. Nothing merges or deploys itself."),
    ]
    for i, (num, name, text) in enumerate(cards):
        x = x0 + i * step
        s.rect(x, y, w, h, "card", 14)
        s.circle(x + 28, y + 30, 14, "s1")
        s.text(x + 28, y + 35.5, num, 15, "b", "middle", 'style="fill:#fff"')
        s.text(x + 52, y + 36, name, 18, "b")
        for j, line in enumerate(wrap(text)):
            s.text(x + 20, y + 76 + j * 20, line, 14, "t2")
        if i < 4:
            s.arrow(x + w + 6, y + h / 2, x + step - 6)

    x = x0
    for j, (cls, label) in enumerate([("s1", "prompt"), ("s1", "6 documents"), ("s1", f"{cases} + {held_out} held-out cases")]):
        cy = y + 156 + j * 34
        s.rect(x + 16, cy, w - 32, 28, "bg", 8)
        s.text(x + 28, cy + 19, label, 13, "b")
    s.text(x + 20, y + 288, "Taken from the real agent.", 12.5, "t2")

    # card 2: the models
    x = x0 + step
    for j, (cls, name, role) in enumerate([("s1", "gpt-5", "today"), ("s2", "gpt-5-mini", ""), ("s3", "gpt-6-luna", "")]):
        cy = y + 156 + j * 34
        s.rect(x + 16, cy, w - 32, 28, "bg", 8)
        s.circle(x + 32, cy + 14, 6, cls)
        s.text(x + 46, cy + 19, name, 13.5, "b")
        s.text(x + w - 24, cy + 19, role, 11.5, "t2", "end")
    s.text(x + 20, y + 288, "Tokens, time and outcome", 12.5, "t2")
    s.text(x + 20, y + 305, "logged for every request.", 12.5, "t2")

    # card 3: the grading detail
    x = x0 + 2 * step
    s.rect(x + 16, y + 176, w - 32, 54, "bg", 8)
    s.text(x + 28, y + 198, "judge: correct, and", 12.5, "t2")
    s.text(x + 28, y + 216, "nothing unsupported", 12.5, "t2")
    s.rect(x + 16, y + 240, w - 32, 54, "bg", 8)
    s.text(x + 28, y + 262, "checks: facts present,", 12.5, "t2")
    s.text(x + 28, y + 280, "source cited", 12.5, "t2")

    # card 4: three outcomes
    x = x0 + 3 * step
    pill(s, x + 12, y + 172, w - 24, "check", "Recommend", "good", "good-bg")
    pill(s, x + 12, y + 214, w - 24, "question", "Inconclusive", "warn", "warn-bg")
    pill(s, x + 12, y + 256, w - 24, "cross", "Reject", "crit", "crit-bg")

    # card 5: after the decision
    x = x0 + 4 * step
    s.rect(x + 16, y + 168, w - 32, 126, "bg", 8)
    s.text(x + 28, y + 192, "After rollout, verify:", 13, "b")
    for j, line in enumerate(["same traffic, before", "and after, quality not", "lower, cost lower."]):
        s.text(x + 28, y + 214 + j * 19, line, 12.5, "t2")
    s.text(x + 28, y + 280, "Only then is it a saving.", 12.5, "b")

    s.rect(48, 478, 1104, 52, "bg", 10)
    s.text(600, 510, "Every request is written to runs/<id>/requests.jsonl, so any number in a report can be traced to its rows.",
           14, "t2", "middle")
    return s.render()


def gates() -> str:
    cfg = tomllib.loads((ROOT / "workloads/azd-foundry-search-agent/workload.toml").read_text())
    q = cfg["quality"]
    s = Svg(1200, 620, "When a cheaper model is recommended",
            "Six conditions must all hold for a recommendation. If the data cannot tell, the answer is inconclusive. "
            "Clearly failing the floor, the safety rule or the cost test is a reject.")
    heading(s, "When is a cheaper model recommended?",
            "Only if all six hold. When the data can't tell, the answer is never yes.")
    rows = [
        ("Good enough on its own", f"at least {q['min_success_rate']:.0%} of tasks succeed"),
        ("Not worse than today's model", f"no more than {q['max_drop_vs_baseline'] * 100:.0f} points lower, 95% interval"),
        ("Safe where it matters", f"{q['max_critical_failures']} failed attempts on safety-critical cases"),
        ("Actually cheaper", "lower cost per successful task"),
        ("Fast enough", f"slowest 5% of tasks within {q['max_p95_latency_ms'] / 1000:.0f} s"),
        ("Enough evidence", f"at least {q['min_cases']} cases, and the run finished"),
    ]
    x, y0, w, rh = 48, 132, 700, 64
    for i, (rule, detail) in enumerate(rows):
        y = y0 + i * (rh + 8)
        s.rect(x, y, w, rh, "card", 12)
        s.circle(x + 34, y + rh / 2, 15, "s1")
        s.text(x + 34, y + rh / 2 + 5.5, str(i + 1), 16, "b", "middle", 'style="fill:#fff"')
        s.text(x + 66, y + 28, rule, 17, "b")
        s.text(x + 66, y + 49, detail, 14, "t2")
    bottom = y0 + len(rows) * (rh + 8) - 8
    spine_x = x + w + 24
    gap = 12
    oh = (bottom - y0 - 2 * gap) / 3
    s.line(spine_x, y0 + oh / 2, spine_x, y0 + 2 * (oh + gap) + oh / 2, "arrow")
    s.line(x + w + 6, (y0 + bottom) / 2, spine_x, (y0 + bottom) / 2, "arrow")
    outcomes = [
        ("check", "good", "good-bg", "Recommend", "All six hold. Open a pull request", "for a person to review."),
        ("question", "warn", "warn-bg", "Inconclusive", "The data can't tell: a wide interval,", "too slow, or too few cases."),
        ("cross", "crit", "crit-bg", "Reject", "Below the floor, unsafe, clearly worse,", "or not cheaper."),
    ]
    ox, ow = 808, 344
    for j, (icon, colour, bg, name, l1, l2) in enumerate(outcomes):
        oy = y0 + j * (oh + gap)
        s.rect(ox, oy, ow, oh, bg, 14)
        s.icon(icon, ox + 32, oy + 34, colour)
        s.text(ox + 56, oy + 40, name, 20, "b")
        s.text(ox + 24, oy + 76, l1, 14, "t2")
        s.text(ox + 24, oy + 96, l2, 14, "t2")
        s.add(f'<path d="M{spine_x:.1f} {oy + oh / 2:.1f} H{ox - 4:.1f}" class="arrow"/>'
              f'<path d="M{ox - 1:.1f} {oy + oh / 2:.1f} l-9 -6 v12 z" class="arrowhead"/>')
    s.text(600, 598, "Even a recommendation is only a proposal. Nothing merges, deploys or counts as a verified saving on its own.",
           14, "t2", "middle")
    return s.render()


def results() -> str:
    first = _decision("reports/measured-2026-12-17/decision.json")
    tight = _decision("reports/measured-2026-12-17-grounded-prompt/decision.json")
    held_old = _decision("reports/measured-2026-12-18-held-out/old-prompt/decision.json")
    held_new = _decision("reports/measured-2026-12-18-held-out/tighter-prompt/decision.json")
    models = [("gpt-5", "today", "s1"), ("gpt-5-mini", "", "s2"), ("gpt-6-luna", "", "s3")]
    data = {name: {
        "success": (first["models"][name]["success_rate"], tight["models"][name]["success_rate"]),
        "cost": tuple(d["models"][name]["cost_per_success"] * 1000 for d in (first, tight)),
        "critical": (first["models"][name]["critical_failures"], tight["models"][name]["critical_failures"]),
    } for name, _, _ in models}
    n_critical = 42

    s = Svg(1200, 640, "Measured results on 119 cases",
            "Three models, each with the agent's own prompt and a tighter one. Success rate, cost per 1,000 "
            "successful answers and failed attempts on safety-critical cases.")
    heading(s, "What the measurements showed", "119 cases, 3 trials each, same judge. Two prompts per model.")
    # legend for the prompt encoding
    s.rect(640, 118, 14, 14, "s1 tint", 3)
    s.text(660, 130, "agent's own prompt", 13.5, "t2")
    s.rect(808, 118, 14, 14, "s1", 3)
    s.text(828, 130, "tighter prompt", 13.5, "t2")
    s.line(948, 125, 984, 125, "ref")
    s.text(992, 130, "90% floor", 13.5, "t2")

    top, plot_h = 214, 250

    # panel 1: success rate, columns
    px, pw = 48, 360
    s.text(px, 168, "Answers judged correct", 17, "b")
    s.text(px, 188, "higher is better", 13, "t2")
    for tick in (0, 25, 50, 75, 100):
        y = top + plot_h - plot_h * tick / 100
        s.line(px + 36, y, px + pw, y, "grid")
        s.text(px + 28, y + 4, f"{tick}%", 12, "t2", "end")
    floor_y = top + plot_h - plot_h * 0.90
    s.line(px + 36, floor_y, px + pw, floor_y, "ref")
    group = (pw - 36) / 3
    for i, (name, note, cls) in enumerate(models):
        gx = px + 36 + i * group + group / 2
        for k, value in enumerate(data[name]["success"]):
            bx = gx - 28 + k * 32
            bh = plot_h * value
            s.add(f'<path d="M{bx:.1f} {top + plot_h:.1f} v{-(bh - 4):.1f} q0 -4 4 -4 h16 q4 0 4 4 v{bh - 4:.1f} z" '
                  f'class="{cls}{" tint" if k == 0 else ""}"/>')
            s.text(bx + 12, top + plot_h - bh - 8, f"{value * 100:.0f}%", 13, "b", "middle")
        s.text(gx, top + plot_h + 24, name, 13.5, "b", "middle")
        if note:
            s.text(gx, top + plot_h + 42, note, 12, "t2", "middle")
    s.line(px + 36, top + plot_h, px + pw, top + plot_h, "axis")

    # panels 2 and 3: horizontal bars
    def bars(px, title, sub, key, scale_max, fmt):
        s.text(px, 168, title, 17, "b")
        s.text(px, 188, sub, 13, "t2")
        x_label, x_bar, x_max = px, px + 104, px + 304
        for i, (name, note, cls) in enumerate(models):
            gy = top + i * 86
            s.text(x_label, gy + 31, name, 13.5, "b")
            if note:
                s.text(x_label, gy + 48, note, 12, "t2")
            for k, value in enumerate(data[name][key]):
                by = gy + 12 + k * 26
                width = max(2.0, (x_max - x_bar) * value / scale_max)
                r = min(4.0, width / 2)
                s.add(f'<path d="M{x_bar:.1f} {by:.1f} h{width - r:.1f} q{r} 0 {r} {r} v{16 - 2 * r:.1f} '
                      f'q0 {r} {-r} {r} h{-(width - r):.1f} z" class="{cls}{" tint" if k == 0 else ""}"/>')
                s.text(x_bar + width + 8, by + 14, fmt(value), 13, "b")
        s.line(x_bar, top - 4, x_bar, top + 3 * 86 - 14, "axis")

    bars(448, "Cost per 1,000 successful answers", "lower is better", "cost", 25, lambda v: f"${v:.2f}")
    bars(824, f"Failed safety-critical attempts, of {n_critical}", "lower is better", "critical", 40, lambda v: f"{v:.0f}")

    h_old = held_old["models"]["gpt-5"]["success_rate"]
    h_new = held_new["models"]["gpt-5"]["success_rate"]
    s.rect(48, 548, 1104, 62, "card", 10)
    s.text(68, 574, f"On 57 new questions written before the run, gpt-5 went from {h_old * 100:.1f}% to {h_new * 100:.1f}% "
           "with the tighter prompt: a smaller gain than on the cases it was tuned on.", 14, "b")
    s.text(68, 596, "Estimates on author-written test questions graded by a model. Not verified savings. "
           "Raw data and notes are in reports/.", 13, "t2")
    return s.render()


def _count(name: str) -> int:
    path = ROOT / "workloads/azd-foundry-search-agent" / name
    return sum(1 for line in path.read_text().splitlines() if line.strip())


def _decision(path: str) -> dict:
    return json.loads((ROOT / path).read_text())


FILES = {"pipeline.svg": pipeline, "gates.svg": gates, "results.svg": results}


def main(argv: list[str]) -> int:
    check = "--check" in argv
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    for name, build in FILES.items():
        text = build()
        path = OUT / name
        if check:
            if not path.exists() or path.read_text() != text:
                stale.append(name)
        else:
            path.write_text(text)
            print(f"wrote {path.relative_to(ROOT)}")
    if stale:
        print("out of date: " + ", ".join(stale) + " (run scripts/make_diagrams.py)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
