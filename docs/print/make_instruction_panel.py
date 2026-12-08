#!/usr/bin/env python3
"""Prints the player instruction panel (instruction_panel.html) to PDF.

    python3 docs/print/make_instruction_panel.py [output folder]

Writes:
  MisterOperator_Instruction_Panel_500x75.pdf        finished size, 500 x 75 mm
  MisterOperator_Instruction_Panel_500x75_bleed.pdf  506 x 81 mm: 3 mm bleed and crop marks
  MisterOperator_Instruction_Panel_preview.png       a preview, 300 dpi at 500 x 75 mm
"""
import os
import sys

from playwright.sync_api import sync_playwright
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject

MM = 72 / 25.4

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "instruction_panel.html")
NAME = "MisterOperator_Instruction_Panel"


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..")
    os.makedirs(out, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page()
        pg.goto("file://" + SRC)
        pg.wait_for_load_state("networkidle")
        pg.pdf(path=os.path.join(out, NAME + "_500x75.pdf"), width="500mm", height="75mm",
               print_background=True, margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        pg.evaluate("""() => { document.documentElement.style.setProperty('--bleed', '3mm');
                              document.body.classList.add('bleed'); }""")
        pg.pdf(path=os.path.join(out, NAME + "_500x75_bleed.pdf"), width="506mm", height="81mm",
               print_background=True, margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        # preview at the finished size, 300 dpi (5906 x 886 px)
        pv = b.new_page(viewport={"width": 1890, "height": 284}, device_scale_factor=300 / 96)
        pv.goto("file://" + SRC)
        pv.wait_for_load_state("networkidle")
        pv.screenshot(path=os.path.join(out, NAME + "_preview.png"), clip={"x": 0, "y": 0, "width": 1890, "height": 283.46})
        b.close()
    # Chromium rounds the page to whole pixels: set the boxes to the exact size,
    # and mark the trim on the bleed version for the printer's software.
    exact(os.path.join(out, NAME + "_500x75.pdf"), 500, 75, 0)
    exact(os.path.join(out, NAME + "_500x75_bleed.pdf"), 506, 81, 3)
    for f in sorted(os.listdir(out)):
        if f.startswith(NAME):
            print(os.path.join(out, f))


def exact(path, w_mm, h_mm, bleed_mm):
    r = PdfReader(path)
    w = PdfWriter()
    page = r.pages[0]
    top = float(page.mediabox.top)
    box = RectangleObject([0, top - h_mm * MM, w_mm * MM, top])
    page.mediabox = box
    page.cropbox = box
    page.bleedbox = box
    b = bleed_mm * MM
    page.trimbox = RectangleObject([b, top - h_mm * MM + b, w_mm * MM - b, top - b])
    w.add_page(page)
    w.add_metadata({"/Title": "MisterOperator player instruction panel, 500 x 75 mm"})
    with open(path, "wb") as f:
        w.write(f)


if __name__ == "__main__":
    main()
