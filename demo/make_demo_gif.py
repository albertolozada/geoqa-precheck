"""Record demo/demo.gif: GeoQA Precheck run on the synthetic sample of carbon-geo-mcp.

Usage: python demo/make_demo_gif.py PATH/TO/carbon-geo-mcp/data/sample

The animation shows the command, the console summary and the diagnostics of
report.md as the tool writes them (in Spanish), with the temporary folder removed
from the paths. Nothing is typed by hand.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from matplotlib import font_manager
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo" / "demo.gif"
W, H = 960, 540
BG, PANEL, TEXT, MUTED = "#0f1720", "#16212c", "#e6edf3", "#8b98a5"
CMD, OK, WARN, BLOCK = "#7cc4fa", "#5fd38d", "#f5b453", "#f07178"
MONO = font_manager.findfont("DejaVu Sans Mono")
SANS = font_manager.findfont("DejaVu Sans")


def wrap(text: str, width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width:
            lines.append(line)
            line = "    " + w
        else:
            line = f"{line} {w}".strip() if line else w
    return lines + [line]


def frame(title: str, step: str, lines: list[tuple[str, str]]) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 44], fill=PANEL)
    d.text((20, 12), title, font=ImageFont.truetype(SANS, 17), fill=TEXT)
    d.text((W - 20, 13), step, font=ImageFont.truetype(SANS, 15), fill=MUTED, anchor="ra")
    y = 70
    mono = ImageFont.truetype(MONO, 16)
    for text, colour in lines:
        for part in wrap(text, 92):
            d.text((28, y), part, font=mono, fill=colour)
            y += 26
    d.text((28, H - 32), "Synthetic sample data (fictional project, Paraguayan Chaco)",
           font=ImageFont.truetype(SANS, 13), fill=MUTED)
    return im


def main(sample: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copytree(sample, work / "sample", ignore=shutil.ignore_patterns("*.tif"))
        (work / "manifest.json").write_text(json.dumps({"area_checks": [{
            "path": "sample/project_strata.gpkg", "layer": "strata", "expected_ha": 8000.0,
            "relative_tolerance_pct": 0.5, "source": "Fictional PD, table 3"}]}), encoding="utf-8")
        cmd = [sys.executable, str(ROOT / "scripts" / "precheck.py"), "sample",
               "--manifest", "manifest.json", "--check-overlaps", "--out", "out"]
        run = subprocess.run(cmd, cwd=work, capture_output=True, text=True, check=True)
        summary = json.loads(run.stdout.strip().splitlines()[-1])
        report = (work / "out" / "report.md").read_text(encoding="utf-8").replace(f"{work.resolve()}/", "")
        files = sorted((work / "out").iterdir())

    shown = "python scripts/precheck.py sample --manifest manifest.json --check-overlaps --out out"
    s = summary["summary"]
    console = [
        (f"$ {shown}", CMD), ("", TEXT),
        (f"status: {summary['status']}", WARN),
        (f"files checked: {s['files_checked']}   not inspected: {s['files_not_inspected']}", TEXT),
        (f"issues: {s['issues_total']}  " + "  ".join(f"{k}: {v}" for k, v in s["by_severity"].items()), WARN),
        ("", TEXT), ("outputs: " + ", ".join(f.name for f in files), OK),
    ]
    diag = [l[2:] for l in report.splitlines() if l.startswith("- **")]
    colour = {"WARNING": WARN, "BLOCKED": BLOCK, "INFO": OK}
    diag_lines = []
    for l in diag:
        level = l.split("·")[0].strip("* ")
        diag_lines.append((l.replace("**", ""), colour.get(level, TEXT)))
        diag_lines.append(("", TEXT))
    frames = [
        (frame("GeoQA Precheck", "1/3", [(f"$ {shown}", CMD)]), 1200),
        (frame("GeoQA Precheck", "2/3", console), 3000),
        (frame("GeoQA Precheck  >  report.md (diagnostics, written in Spanish)", "3/3", diag_lines), 6000),
    ]
    images = [f.convert("P", palette=Image.ADAPTIVE, colors=64) for f, _ in frames]
    images[0].save(OUT, save_all=True, append_images=images[1:], duration=[d for _, d in frames], loop=0, optimize=True)
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
