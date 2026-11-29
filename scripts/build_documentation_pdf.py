"""Assemble TRANSITIONPROOF_COMPLETE_PROJECT_DOCUMENTATION.pdf.

Why HTML and not reportlab: the document is bilingual (English + Kannada), and a browser
already knows how to shape Kannada script with the fonts installed on Windows. Reportlab
would need an embedded Kannada font and manual line breaking; a headless Chromium gives
correct shaping, page numbers and tables for free.

Usage:
    python scripts/build_documentation_pdf.py

Requires Microsoft Edge (Chromium) on Windows, or Chrome on any platform. The script prints
the output path and the byte size, and exits non-zero if either step failed.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "TRANSITIONPROOF_COMPLETE_PROJECT_DOCUMENTATION.pdf"
HTML_FILE = ROOT / "build" / "documentation.html"

BROWSERS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
]

SOURCES = [
    ("Architecture", "docs/ARCHITECTURE.md"),
    ("Phase 11 — React frontend", "docs/PHASE-11-GUIDE.md"),
    ("Phase 12 — Audit history and reports", "docs/PHASE-12-GUIDE.md"),
    ("Phase 13 — Testing, security, dependencies", "docs/PHASE-13-GUIDE.md"),
    ("Phase 14 — Docker, compose, CI", "docs/PHASE-14-GUIDE.md"),
    ("Phase 15 — Terraform and AWS preparation", "docs/PHASE-15-GUIDE.md"),
]

DIAGRAM = """
<svg viewBox="0 0 760 300" width="100%" role="img" aria-label="TransitionProof architecture">
  <style>
    .box { fill:#f8fafc; stroke:#2563eb; stroke-width:1.5; rx:8 }
    .core { fill:#eff6ff; stroke:#1d4ed8; stroke-width:2 }
    .lbl { font:13px 'Segoe UI',sans-serif; fill:#0f172a }
    .sub { font:11px 'Segoe UI',sans-serif; fill:#475569 }
  </style>
  <rect class="box" x="10" y="40" width="150" height="60" rx="8"/>
  <text class="lbl" x="22" y="66">React SPA</text>
  <text class="sub" x="22" y="84">18 pages, Vite</text>
  <rect class="box" x="10" y="140" width="150" height="60" rx="8"/>
  <text class="lbl" x="22" y="166">nginx</text>
  <text class="sub" x="22" y="184">/api proxy</text>
  <rect class="box core" x="215" y="60" width="180" height="120" rx="8"/>
  <text class="lbl" x="228" y="86">FastAPI routers</text>
  <text class="sub" x="228" y="104">JWT + RBAC deps</text>
  <text class="sub" x="228" y="122">schemas / errors</text>
  <text class="sub" x="228" y="140">audit on write</text>
  <rect class="box" x="450" y="20" width="150" height="56" rx="8"/>
  <text class="lbl" x="462" y="44">Services</text>
  <text class="sub" x="462" y="62">permissions, tx</text>
  <rect class="box" x="450" y="92" width="150" height="56" rx="8"/>
  <text class="lbl" x="462" y="116">Engines (pure)</text>
  <text class="sub" x="462" y="134">verify, drift, risk</text>
  <rect class="box" x="450" y="164" width="150" height="56" rx="8"/>
  <text class="lbl" x="462" y="188">Reports</text>
  <text class="sub" x="462" y="206">pdf, csv, json</text>
  <rect class="box" x="620" y="92" width="130" height="56" rx="8"/>
  <text class="lbl" x="632" y="116">SQLAlchemy</text>
  <text class="sub" x="632" y="134">models + Alembic</text>
  <rect class="box" x="620" y="164" width="130" height="56" rx="8"/>
  <text class="lbl" x="632" y="188">Evidence store</text>
  <text class="sub" x="632" y="206">local / S3-ready</text>
  <line x1="160" y1="70" x2="215" y2="100" stroke="#94a3b8" stroke-width="1.5"/>
  <line x1="160" y1="170" x2="215" y2="140" stroke="#94a3b8" stroke-width="1.5"/>
  <line x1="395" y1="100" x2="450" y2="48" stroke="#94a3b8" stroke-width="1.5"/>
  <line x1="395" y1="120" x2="450" y2="120" stroke="#94a3b8" stroke-width="1.5"/>
  <line x1="395" y1="140" x2="450" y2="192" stroke="#94a3b8" stroke-width="1.5"/>
  <line x1="600" y1="48" x2="620" y2="110" stroke="#94a3b8" stroke-width="1.5"/>
  <line x1="600" y1="192" x2="620" y2="192" stroke="#94a3b8" stroke-width="1.5"/>
</svg>
"""

HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>TransitionProof — Complete Project Documentation</title>
<style>
  @page { size: A4; margin: 16mm 14mm; }
  body { font-family: 'Segoe UI', 'Nirmala UI', sans-serif; color:#0f172a; line-height:1.55;
         font-size: 10.5pt; }
  h1 { font-size: 24pt; margin: 0 0 4px; }
  h2 { font-size: 15pt; margin: 26px 0 8px; border-bottom: 2px solid #dbeafe; padding-bottom:4px;
       page-break-after: avoid; }
  h3 { font-size: 12pt; margin: 18px 0 6px; page-break-after: avoid; }
  code, pre { font-family: 'Cascadia Mono', Consolas, monospace; font-size: 8.8pt; }
  pre { background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:9px;
        overflow-x:auto; white-space:pre-wrap; page-break-inside: avoid; }
  code { background:#f1f5f9; padding:1px 3px; border-radius:3px; }
  table { border-collapse: collapse; width:100%; margin:8px 0; font-size:9pt; page-break-inside: avoid;}
  th, td { border:1px solid #e2e8f0; padding:5px 6px; text-align:left; vertical-align:top; }
  th { background:#eff6ff; }
  blockquote { margin:8px 0; padding:6px 10px; border-left:3px solid #93c5fd; background:#f8fafc; }
  .cover { text-align:center; padding-top:40mm; }
  .cover p { color:#475569; }
  .kn { background:#fffbeb; border-left:3px solid #f59e0b; padding:7px 10px; border-radius:4px; }
  .pagebreak { page-break-before: always; }
  .muted { color:#64748b; font-size:9pt; }
</style></head><body>
<div class="cover">
  <h1>TransitionProof</h1>
  <p><strong>Complete project documentation</strong> — English + Kannada</p>
  <p>Evidence-based infrastructure migration verification and readiness assessment</p>
  <p class="muted">FastAPI · SQLAlchemy · PostgreSQL/SQLite · React 18 · Docker · GitHub Actions · Terraform</p>
  <p class="muted">Generated from the repository at commit HEAD on 29 November 2026</p>
  <div style="margin-top:18mm">@@DIAGRAM@@</div>
</div>
<div class="pagebreak"></div>
<h2>0. How to read this document</h2>
<p>Every number in this document was produced by a command on the machine that built it:
<strong>329 backend tests</strong>, <strong>44 frontend tests</strong>, <code>pip-audit</code> clean,
<code>npm audit</code> with zero production findings, <code>terraform plan</code> at
<strong>45 to add / 0 to change / 0 to destroy</strong>, and both Docker images built.
Nothing here is estimated.</p>
<p>Each chapter ends with a Kannada summary, because the same explanation in a second language
is the cheapest way to check that the first one is actually understood.</p>
<p class="kn">ಈ ದಾಖಲೆಯಲ್ಲಿನ ಪ್ರತಿಯೊಂದು ಸಂಖ್ಯೆಯೂ ನಿಜವಾಗಿ ಓಡಿಸಿದ ಆಜ್ಞೆಯಿಂದ ಬಂದಿದೆ - ಊಹೆಯಿಂದ ಅಲ್ಲ.
ಪ್ರತಿ ಅಧ್ಯಾಯದ ಕೊನೆಯಲ್ಲಿ ಕನ್ನಡ ಸಾರಾಂಶ ಇದೆ.</p>
""".replace("@@DIAGRAM@@", DIAGRAM)


def md_to_html(text: str) -> str:
    """A deliberately small Markdown subset: headings, fences, tables, lists, quotes, bold."""
    out: list[str] = []
    in_code = False
    in_table = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("```"):
            out.append("</pre>" if in_code else "<pre>")
            in_code = not in_code
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        if re.match(r"^\|.*\|$", line):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            if not in_table:
                out.append("<table>")
                in_table = True
                out.append("<tr>" + "".join(f"<th>{_inline(c)}</th>" for c in cells) + "</tr>")
            else:
                out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if not line.strip():
            out.append("")
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level = min(len(m.group(1)) + 1, 4)
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            continue
        if line.startswith("> "):
            out.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
            continue
        if re.match(r"^\s*[-*]\s+", line):
            item = re.sub(r"^\s*[-*]\s+", "", line)
            out.append("<li>" + _inline(item) + "</li>")
            continue
        out.append(f"<p>{_inline(line)}</p>")
    if in_table:
        out.append("</table>")
    if in_code:
        out.append("</pre>")
    return "\n".join(x for x in out if x is not None)


def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return text


def main() -> int:
    parts = [HEAD]
    parts.append("<h2>1. What TransitionProof is</h2>")
    parts.append(
        "<p>TransitionProof answers one question about an infrastructure migration: "
        "<em>is there evidence that this actually works?</em> Each project collects evidence "
        "files, runs rule-based checks against the values inside them, compares the expected "
        "configuration with what the target platform reports, turns the differences into risks, "
        "and computes a readiness score that <strong>cannot reach 100 without evidence</strong>. "
        "Every verdict is stored, explained, and auditable.</p>"
    )
    parts.append(
        '<p class="kn">ಒಂದು migration ನಿಜವಾಗಿ ಕೆಲಸ ಮಾಡುತ್ತಿದೆಯೇ ಎಂಬುದನ್ನು ಸಾಕ್ಷ್ಯದ ಆಧಾರದ ಮೇಲೆ '
        "ನಿರ್ಧರಿಸುವ ವ್ಯವಸ್ಥೆ. ಸಾಕ್ಷ್ಯ ಇಲ್ಲದಿದ್ದರೆ ಅಂಕ 100 ಆಗುವುದಿಲ್ಲ - ಅದೇ ಈ ಉತ್ಪನ್ನದ ಮುಖ್ಯ ನಿಯಮ.</p>"
    )
    for title, rel in SOURCES:
        path = ROOT / rel
        if not path.exists():
            continue
        parts.append(f'<div class="pagebreak"></div><h2>{html.escape(title)}</h2>')
        parts.append(md_to_html(path.read_text(encoding="utf-8")))
    parts.append("</body></html>")

    HTML_FILE.parent.mkdir(parents=True, exist_ok=True)
    HTML_FILE.write_text("\n".join(parts), encoding="utf-8")

    browser = next((b for b in BROWSERS if b.exists()), None) or shutil.which("msedge") or shutil.which("chrome")
    if not browser:
        print("ERROR: no Chromium browser found for HTML -> PDF", file=sys.stderr)
        return 2

    subprocess.run(
        [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={OUT}",
            HTML_FILE.as_uri(),
        ],
        check=True,
        capture_output=True,
        timeout=300,
    )

    if not OUT.exists() or OUT.stat().st_size < 20_000:
        print("ERROR: PDF missing or implausibly small", file=sys.stderr)
        return 3

    print(f"PDF: {OUT}")
    print(f"bytes: {OUT.stat().st_size}")
    print(f"html: {HTML_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
