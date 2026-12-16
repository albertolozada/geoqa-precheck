"""Build the sample spatial QA report shown in the README.

Usage: python demo/make_report_preview.py PATH/TO/carbon-geo-mcp/data/sample

Runs scripts/spatial_qa.py on the synthetic sample of carbon-geo-mcp and writes
demo/informe_qa_ejemplo.pdf plus a PNG preview of its first two pages.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import spatial_qa  # noqa: E402


def main(sample: str) -> None:
    s = Path(sample)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "qa"
        code = spatial_qa.main([
            "--strata", str(s / "project_strata.gpkg"), "--stratum-field", "stratum",
            "--points", str(s / "plots.gpkg"), "--other", str(s / "protected_area.gpkg"),
            "--pdf", "--aplicar", "--out", str(out)])
        if code:
            raise SystemExit(code)
        shutil.copy(out / "informe_qa.pdf", ROOT / "demo" / "informe_qa_ejemplo.pdf")
        doc = pymupdf.open(out / "informe_qa.pdf")
        pages = []
        for i in (0, 1):
            pix = doc[i].get_pixmap(dpi=80)
            pages.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        gap = 16
        sheet = Image.new("RGB", (sum(p.width for p in pages) + gap * 3, pages[0].height + gap * 2), "#e9ece9")
        x = gap
        for p in pages:
            sheet.paste(p, (x, gap))
            x += p.width + gap
        sheet.save(ROOT / "demo" / "informe_qa_preview.png", optimize=True)


if __name__ == "__main__":
    main(sys.argv[1])
