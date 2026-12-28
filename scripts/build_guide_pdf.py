"""Build TRANSITIONPROOF_COMPLETE_PROJECT_GUIDE.pdf from the Markdown guide.

Pipeline: Markdown -> styled HTML -> headless Microsoft Edge -> PDF.

Why a browser instead of a Python PDF library: the guide is full of Kannada text, and
Kannada needs real Indic text shaping (conjuncts and vowel signs). A browser does that
correctly with the system fonts; most Python PDF libraries do not.

Usage (from the repository root, Windows):
    python scripts/build_guide_pdf.py

Requires: `pip install markdown`, and Microsoft Edge (installed on every Windows 10/11).
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "TRANSITIONPROOF-COMPLETE-GUIDE.md"
OUTPUT = ROOT / "TRANSITIONPROOF_COMPLETE_PROJECT_GUIDE.pdf"

EDGE_CANDIDATES = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)

CSS = """
@page { size: A4; margin: 18mm 15mm 18mm 15mm; }
body { font-family: "Segoe UI", "Nirmala UI", sans-serif; font-size: 10.5pt;
       line-height: 1.5; color: #1b1f24; }
h1 { font-size: 22pt; color: #0b3d6b; border-bottom: 3px solid #0b3d6b;
     padding-bottom: 6px; margin-top: 0; }
h2 { font-size: 15pt; color: #0b3d6b; margin-top: 22px; padding-bottom: 3px;
     border-bottom: 1px solid #c9d6e3; page-break-after: avoid; }
h3 { font-size: 12pt; color: #14496f; margin-top: 16px; page-break-after: avoid; }
h4 { font-size: 11pt; margin-top: 12px; page-break-after: avoid; }
code { font-family: "Cascadia Mono", Consolas, monospace; font-size: 9pt;
       background: #f2f4f7; padding: 1px 4px; border-radius: 3px; }
pre { background: #f6f8fa; border: 1px solid #d7dde5; border-left: 3px solid #0b3d6b;
      padding: 8px 10px; overflow: hidden; page-break-inside: avoid; }
pre code { background: none; padding: 0; font-size: 8.4pt; line-height: 1.35;
            white-space: pre-wrap; word-break: break-word; }
table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 9pt;
        page-break-inside: avoid; }
th, td { border: 1px solid #c9d6e3; padding: 4px 7px; text-align: left;
         vertical-align: top; }
th { background: #eaf1f8; }
blockquote { border-left: 3px solid #7ea6c9; margin: 10px 0; padding: 4px 12px;
             background: #f7fafc; color: #24323f; }
hr { border: none; border-top: 1px solid #d7dde5; margin: 18px 0; }
ul, ol { margin: 6px 0 6px 18px; }
em { color: #4a5a6a; }
strong { color: #0b3d6b; }
a { color: #14508a; text-decoration: none; }
"""

HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>TransitionProof - Complete Project Guide</title>
<style>{css}</style></head><body>
{body}
</body></html>
"""


def find_edge() -> Path:
    for candidate in EDGE_CANDIDATES:
        if candidate.exists():
            return candidate
    found = shutil.which("msedge")
    if found:
        return Path(found)
    raise SystemExit("Microsoft Edge not found; cannot render the PDF.")


def main() -> int:
    if not SOURCE.exists():
        raise SystemExit(f"missing source: {SOURCE}")

    try:
        import markdown
    except ImportError:
        raise SystemExit("install the converter first:  pip install markdown")

    text = SOURCE.read_text(encoding="utf-8")
    body = markdown.markdown(
        text,
        extensions=["fenced_code", "tables", "sane_lists", "toc"],
        output_format="html5",
    )

    with tempfile.TemporaryDirectory(prefix="tp-guide-") as tmp:
        html_path = Path(tmp) / "guide.html"
        html_path.write_text(
            HTML.format(css=CSS, body=body), encoding="utf-8"
        )

        pdf_path = Path(tmp) / "guide.pdf"
        command = [
            str(find_edge()),
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        # check=False is deliberate: Edge exits non-zero for harmless reasons on some
        # machines (GPU and DevTools warnings) even when the PDF is written, so the one
        # thing that decides success is the file itself. When it is missing, stderr is
        # surfaced verbatim in the error below instead of being swallowed by a traceback.
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=300, check=False
        )
        if not pdf_path.exists():
            raise SystemExit(f"Edge did not produce a PDF.\n{result.stderr[-1500:]}")

        shutil.copyfile(pdf_path, OUTPUT)

    size_kb = OUTPUT.stat().st_size / 1024
    print(f"wrote {OUTPUT.name} ({size_kb:,.0f} KB) from {SOURCE.name}")
    print(f"words: ~{len(text.split()):,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
