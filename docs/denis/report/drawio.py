"""Минимальный генератор файлов draw.io (по образцу _tools/drawio.py Анны).

Отличие: PNG собирается без draw.io desktop — схема открывается в Google Chrome
в режиме headless через просмотрщик viewer.diagrams.net, снимок обрезается по полям.
"""

import json
import re
import subprocess
import tempfile
from html import escape
from pathlib import Path
from xml.sax.saxutils import quoteattr

from PIL import Image, ImageChops

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
VIEWER = "https://viewer.diagrams.net/js/viewer-static.min.js"
FONT = "fontFamily=Times New Roman;fontSize=13;"
SCALE = 2
PAD = 10


class Diagram:
    def __init__(self, name: str):
        self.name = name
        self.cells: list[str] = []
        self._n = 0
        self.max_x = 0
        self.max_y = 0

    def _id(self):
        self._n += 1
        return f"c{self._n}"

    def node(self, label, x, y, w, h, style="", html=True, parent="1"):
        cid = self._id()
        style = FONT + ("html=1;whiteSpace=wrap;" if html else "") + style
        self.cells.append(
            f'<mxCell id="{cid}" value={quoteattr(label)} style={quoteattr(style)} '
            f'vertex="1" parent="{parent}"><mxGeometry x="{x}" y="{y}" width="{w}" '
            f'height="{h}" as="geometry"/></mxCell>'
        )
        self.max_x = max(self.max_x, x + w)
        self.max_y = max(self.max_y, y + h)
        return cid

    def edge(self, src=None, tgt=None, label="", style="", src_pt=None, tgt_pt=None, points=()):
        cid = self._id()
        style = FONT + "html=1;rounded=0;" + style
        attrs = f'id="{cid}" value={quoteattr(label)} style={quoteattr(style)} edge="1" parent="1"'
        if src:
            attrs += f' source="{src}"'
        if tgt:
            attrs += f' target="{tgt}"'
        geo = ""
        if src_pt:
            geo += f'<mxPoint x="{src_pt[0]}" y="{src_pt[1]}" as="sourcePoint"/>'
        if tgt_pt:
            geo += f'<mxPoint x="{tgt_pt[0]}" y="{tgt_pt[1]}" as="targetPoint"/>'
        if points:
            geo += '<Array as="points">' + "".join(
                f'<mxPoint x="{px}" y="{py}"/>' for px, py in points
            ) + "</Array>"
        for px, py in [*points, *(p for p in (src_pt, tgt_pt) if p)]:
            self.max_x = max(self.max_x, px)
            self.max_y = max(self.max_y, py)
        self.cells.append(
            f'<mxCell {attrs}><mxGeometry relative="1" as="geometry">{geo}</mxGeometry></mxCell>'
        )
        return cid

    def xml(self):
        body = "".join(self.cells)
        return (
            f'<mxfile><diagram name={quoteattr(self.name)}><mxGraphModel grid="0" '
            f'background="#ffffff"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            f"{body}</root></mxGraphModel></diagram></mxfile>"
        )

    def save(self, out_dir: Path, stem: str):
        out_dir.mkdir(parents=True, exist_ok=True)
        src = out_dir / f"{stem}.drawio"
        src.write_text(self.xml(), encoding="utf-8")
        png = out_dir / f"{stem}.png"
        render_png(self.xml(), png, self.max_x + 200, self.max_y + 200)
        return png


def render_png(xml: str, png: Path, width: int, height: int):
    config = {"xml": xml, "toolbar": "", "nav": False, "lightbox": False, "resize": False,
              "border": 0, "zoom": 1}
    page = (
        '<!doctype html><html><head><meta charset="utf-8"><style>'
        "html,body{margin:0;background:#fff}"
        "</style></head><body>"
        f'<div class="mxgraph" data-mxgraph={quoteattr(json.dumps(config))}></div>'
        f'<script src="{VIEWER}"></script></body></html>'
    )
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "diagram.html"
        html.write_text(page, encoding="utf-8")
        shot = Path(tmp) / "shot.png"
        subprocess.run(
            [str(CHROME), "--headless=new", "--disable-gpu", "--hide-scrollbars",
             f"--force-device-scale-factor={SCALE}", f"--window-size={int(width)},{int(height)}",
             "--virtual-time-budget=15000", f"--screenshot={shot}", html.as_uri()],
            check=True, capture_output=True, timeout=120,
        )
        image = Image.open(shot).convert("RGB")
    bbox = ImageChops.difference(image, Image.new("RGB", image.size, "white")).getbbox()
    if bbox is None:
        raise RuntimeError(f"Пустой снимок схемы: {png.name}")
    p = PAD * SCALE
    left, top, right, bottom = bbox
    image = image.crop((max(left - p, 0), max(top - p, 0), right + p, bottom + p))
    image.save(png, dpi=(96 * SCALE, 96 * SCALE))


def table_label(title, rows, note=""):
    """HTML-подпись для таблицы ER-диаграммы."""
    head = f"<b>{escape(title)}</b>" + (f" <i>{escape(note)}</i>" if note else "")
    lines = "<br>".join(escape(r) for r in rows)
    return f'<div style="text-align:center">{head}</div><hr>{lines}'


if __name__ == "__main__":
    # проверка: python drawio.py file.drawio out.png
    import sys

    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    xs = [float(v) + float(w) for v, w in re.findall(r'x="([\d.]+)"[^>]*width="([\d.]+)"', text)]
    ys = [float(v) + float(h) for v, h in re.findall(r'y="([\d.]+)"[^>]*height="([\d.]+)"', text)]
    render_png(text, Path(sys.argv[2]), max(xs) + 200, max(ys) + 200)
    print(sys.argv[2])
