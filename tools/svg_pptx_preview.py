"""SVG の図が PowerPoint の図形になったときに崩れないかを、目で見比べるための画像を作る

使い方 (開発用。LibreOffice・pdftoppm・ImageMagick・Node.js の Playwright が必要):
    python tools/svg_pptx_preview.py                      # examples/svg/*.svg
    python tools/svg_pptx_preview.py a.svg b.svg -o out/  # ファイルを指定

SVG ごとに、skills/marp-slides/editable_pptx.py で図形のグループにした 1 枚のスライドを作り、
LibreOffice で PNG にする。同じ SVG をブラウザ (Chromium) でも同じ位置に描き、
左にブラウザ、右に PowerPoint (LibreOffice) を並べた画像を `<出力>/<名前>.png` に書く。
最後に、ぼかした 2 つの画像の違い (0〜1、小さいほど近い) を一覧にする。
図形にできなかった SVG は、その理由を表示する。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
SKILL = KIT / "skills" / "marp-slides"
SLIDE_W, SLIDE_H = 1280, 720

RENDER_JS = r"""
const { chromium } = require('playwright');
const [,, jobsPath] = process.argv;
const jobs = JSON.parse(require('fs').readFileSync(jobsPath, 'utf8'));
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  for (const job of jobs) {
    await page.goto('file://' + job.html);
    await page.screenshot({ path: job.png });
  }
  await browser.close();
})();
"""


def load_converter():
    spec = importlib.util.spec_from_file_location(
        "editable_pptx", SKILL / "editable_pptx.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def place(ep, data: bytes) -> tuple[float, float, float, float]:
    """図をスライドの真ん中に、そのままの大きさ (入らなければ縮めて) 置く"""
    w, h = ep.svg_size(data)
    s = min(1.0, (SLIDE_W - 40) / w, (SLIDE_H - 40) / h)
    w, h = w * s, h * s
    return (SLIDE_W - w) / 2, (SLIDE_H - h) / 2, w, h


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("svgs", nargs="*", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=KIT / ".build" / "svg")
    args = parser.parse_args(argv)
    svgs = args.svgs or sorted((KIT / "examples" / "svg").glob("*.svg"))
    out: Path = args.output
    out.mkdir(parents=True, exist_ok=True)
    ep = load_converter()

    pages, names, boxes, failed = [], [], [], {}
    for path in svgs:
        data = path.read_bytes()
        x, y, w, h = place(ep, data)
        try:
            shape = ep.svg_drawing(data, x, y, w, h, path.stem, base=path.parent)
        except ep.SvgError as e:
            failed[path.stem] = str(e)
            shape = ep.Picture(x, y, w, h, path)
        pages.append(ep.PageShapes("FFFFFF", [shape]))
        names.append(path)
        boxes.append((x, y, w, h))

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        pptx = out / "preview.pptx"
        ep.build_package(pages, "SVG preview").write(pptx)
        subprocess.run(
            ["soffice", "--headless", "--convert-to", "pdf", "--outdir", tmp, pptx],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["pdftoppm", "-r", "96", "-png", tmp / "preview.pdf", tmp / "pptx"],
            check=True,
        )
        pptx_pngs = sorted(tmp.glob("pptx-*.png"))

        jobs = []
        for i, (path, (x, y, w, h)) in enumerate(zip(names, boxes)):
            html = tmp / f"svg-{i}.html"
            html.write_text(
                "<html><body style='margin:0;background:#fff'>"
                f"<img src='{path.resolve().as_uri()}' style='position:absolute;"
                f"left:{x}px;top:{y}px;width:{w}px;height:{h}px'></body></html>",
                encoding="utf-8",
            )
            jobs.append({"html": str(html), "png": str(tmp / f"svg-{i}.png")})
        (tmp / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
        (tmp / "render.js").write_text(RENDER_JS, encoding="utf-8")
        subprocess.run(["node", tmp / "render.js", tmp / "jobs.json"], check=True)

        print(f"{'名前':<28} 違い  備考")
        for i, path in enumerate(names):
            svg_png, pptx_png = tmp / f"svg-{i}.png", pptx_pngs[i]
            blurred = []
            for src, size in ((svg_png, ""), (pptx_png, "1280x720!")):
                dst = tmp / f"blur-{len(blurred)}.png"
                resize = ["-resize", size] if size else []
                subprocess.run(
                    ["convert", src, *resize, "-blur", "0x3", dst], check=True
                )
                blurred.append(dst)
            result = subprocess.run(
                ["compare", "-metric", "RMSE", *blurred, "null:"],
                capture_output=True,
                text=True,
            )
            metric = result.stderr.split("(")[-1].rstrip(")\n ")
            subprocess.run(
                [
                    "montage",
                    *("-label", "SVG (browser)", svg_png),
                    *("-label", "PPTX (LibreOffice)", pptx_png),
                    *("-tile", "2x1", "-geometry", "+4+4", "-pointsize", "18"),
                    out / f"{path.stem}.png",
                ],
                check=True,
            )
            note = f"画像のまま ({failed[path.stem]})" if path.stem in failed else ""
            print(f"{path.stem:<28} {float(metric):.3f} {note}")
    print(f"出力: {out}")
    return 0


if __name__ == "__main__":
    if not shutil.which("soffice"):
        sys.exit("LibreOffice (soffice) がありません")
    sys.exit(main())
