"""図形にできる書き方をランダムに組み合わせた SVG を作る (変換の崩れを探すため)

使い方 (開発用。標準ライブラリだけ):
    python tools/svg_fuzz.py                  # .build/fuzz/ に 30 個
    python tools/svg_fuzz.py -n 100 --seed 7 -o out/

見本 (examples/svg/) の決まった書き方だけでなく、要素・変形・塗り・線・矢じり・<style>・
use・入れ子の svg・文字の組み合わせを、乱数で選んで作る。同じ seed なら同じ SVG になる。
作った SVG は tools/svg_pptx_preview.py で、ブラウザと PowerPoint (LibreOffice) の見た目を
見比べる。文字は傾けない (平行移動と拡大だけ)。
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
COLORS = [
    "#1f4e8c",
    "#4f7fc0",
    "#86a3cc",
    "#d32f2f",
    "#2e7d32",
    "#f9a825",
    "#666666",
    "#222222",
    "#f3f5f8",
    "steelblue",
    "tomato",
    "rgb(120, 80, 200)",
    "hsl(30, 80%, 55%)",
]
WORDS = [
    "受付",
    "確認",
    "承認",
    "分析",
    "API",
    "DB",
    "Web サーバー",
    "顧客",
    "Q3",
    "完了",
]


class Fuzz:
    def __init__(self, seed: int, w: int = 800, h: int = 450) -> None:
        self.r = random.Random(seed)
        self.w, self.h = w, h
        self.defs: list[str] = []
        self.css: list[str] = []
        self.n = 0

    def uid(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def color(self) -> str:
        return self.r.choice(COLORS)

    def num(self, lo: float, hi: float) -> float:
        return round(self.r.uniform(lo, hi), 1)

    def paint(self) -> str:
        """塗り: 色・半透明・グラデーション"""
        roll = self.r.random()
        if roll < 0.2:
            gid = self.uid("g")
            stops = "".join(
                f'<stop offset="{o}" stop-color="{self.color()}"'
                + (
                    f' stop-opacity="{self.num(0.3, 1)}"'
                    if self.r.random() < 0.2
                    else ""
                )
                + "/>"
                for o in sorted({0, self.num(0.2, 0.8), 1})
            )
            if self.r.random() < 0.6:
                x2, y2 = self.r.choice(
                    [("1", "0"), ("0", "1"), ("1", "1"), ("100%", "30%")]
                )
                tf = (
                    f' gradientTransform="rotate({self.r.randint(-60, 60)} 0.5 0.5)"'
                    if self.r.random() < 0.2
                    else ""
                )
                self.defs.append(
                    f'<linearGradient id="{gid}" x1="0" y1="0" x2="{x2}" y2="{y2}"{tf}>'
                    f"{stops}</linearGradient>"
                )
            else:
                self.defs.append(
                    f'<radialGradient id="{gid}" cx="{self.num(0.3, 0.7)}" '
                    f'cy="{self.num(0.3, 0.7)}" r="{self.num(0.4, 0.7)}">{stops}</radialGradient>'
                )
            return f'fill="url(#{gid})"'
        if roll < 0.35:
            return f'fill="{self.color()}" fill-opacity="{self.num(0.3, 0.9)}"'
        if roll < 0.45:
            return 'fill="none"'
        return f'fill="{self.color()}"'

    def stroke(self) -> str:
        if self.r.random() < 0.3:
            return ""
        out = (
            f' stroke="{self.color()}" stroke-width="{self.r.choice([1, 2, 3, 4, 6])}"'
        )
        if self.r.random() < 0.3:
            out += (
                f' stroke-dasharray="{self.r.choice(["6 4", "2 6", "10", "12 4 2 4"])}"'
            )
        if self.r.random() < 0.3:
            out += f' stroke-linecap="{self.r.choice(["round", "square", "butt"])}"'
        if self.r.random() < 0.3:
            out += f' stroke-linejoin="{self.r.choice(["round", "bevel", "miter"])}"'
        return out

    def transform(self, text: bool = False) -> str:
        """図形の変形。文字は傾けないので、平行移動と拡大だけ"""
        roll = self.r.random()
        if roll < 0.5:
            return ""
        if text or roll < 0.65:
            return f' transform="translate({self.num(-30, 30)} {self.num(-30, 30)})"'
        if roll < 0.8:
            cx, cy = self.num(100, self.w - 100), self.num(80, self.h - 80)
            return f' transform="rotate({self.r.randint(-80, 80)} {cx} {cy})"'
        if roll < 0.9:
            return f' transform="skewX({self.r.randint(-30, 30)})"'
        return f' transform="scale({self.num(0.6, 1.3)})"'

    def marker(self) -> str:
        mid = self.uid("m")
        shape = self.r.choice(
            [
                '<path d="M0,0 L10,5 L0,10 z"/>',
                '<polyline points="0,0 10,5 0,10" fill="none" stroke="context-stroke" '
                'stroke-width="2"/>',
                '<circle cx="5" cy="5" r="5"/>',
                '<path d="M0,5 L5,0 L10,5 L5,10 z"/>',
            ]
        )
        size = self.r.choice([3, 4, 5, 6])
        self.defs.append(
            f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" '
            f'markerWidth="{size}" markerHeight="{size}" orient="auto-start-reverse">'
            f"{shape}</marker>"
        )
        return mid

    def shape(self) -> str:
        kind = self.r.choice(
            ["rect", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path"]
        )
        x, y = self.num(20, self.w - 220), self.num(20, self.h - 160)
        w, h = self.num(60, 200), self.num(40, 140)
        tf = self.transform()
        if kind == "rect":
            rx = f' rx="{self.r.choice([4, 10, 20])}"' if self.r.random() < 0.5 else ""
            body = f'<rect x="{x}" y="{y}" width="{w}" height="{h}"{rx} {self.paint()}'
            return body + f"{self.stroke()}{tf}/>" + self.label(x + w / 2, y + h / 2, w)
        if kind == "circle":
            r = min(w, h) / 2
            body = f'<circle cx="{x + r}" cy="{y + r}" r="{r}" {self.paint()}'
            return body + f"{self.stroke()}{tf}/>" + self.label(x + r, y + r, r * 1.4)
        if kind == "ellipse":
            body = (
                f'<ellipse cx="{x + w / 2}" cy="{y + h / 2}" rx="{w / 2}" ry="{h / 2}"'
            )
            body += f" {self.paint()}{self.stroke()}{tf}/>"
            return body + self.label(x + w / 2, y + h / 2, w * 0.7)
        stroke = self.stroke() or f' stroke="{self.color()}" stroke-width="3"'
        ends = ""
        if kind in ("line", "polyline", "path") and self.r.random() < 0.6:
            ends = f' marker-end="url(#{self.marker()})"'
            if self.r.random() < 0.3:
                ends += f' marker-start="url(#{self.marker()})"'
        if kind == "line":
            return (
                f'<line x1="{x}" y1="{y}" x2="{x + w}" y2="{y + self.num(-h, h)}"'
                f"{stroke}{ends}{tf}/>"
            )
        pts = " ".join(
            f"{x + self.num(0, w)},{y + self.num(0, h)}"
            for _ in range(self.r.randint(3, 6))
        )
        if kind == "polyline":
            return f'<polyline points="{pts}" fill="none"{stroke}{ends}{tf}/>'
        if kind == "polygon":
            return f'<polygon points="{pts}" {self.paint()}{self.stroke()}{tf}/>'
        d = self.r.choice(
            [
                f"M{x},{y + h} C{x},{y} {x + w},{y} {x + w},{y + h}",
                f"M{x},{y} Q{x + w / 2},{y + h} {x + w},{y}",
                f"M{x},{y} a{w / 2},{h / 2} 0 0 1 {w},0",
                f"M{x},{y} h{w} v{h} h{-w} z",
                f"M{x},{y} L{x + w},{y} L{x + w / 2},{y + h} Z",
            ]
        )
        filled = d.rstrip().lower().endswith("z")
        fill = self.paint() if filled else 'fill="none"'
        return f'<path d="{d}" {fill}{stroke}{ends if not filled else ""}{tf}/>'

    def label(self, cx: float, cy: float, width: float) -> str:
        """図形の真ん中の文字 (ときどき)"""
        if self.r.random() < 0.4:
            return ""
        word = self.r.choice(WORDS)
        size = self.r.choice([14, 16, 18, 20, 24])
        if len(word) * size > width:
            return ""
        weight = ' font-weight="bold"' if self.r.random() < 0.3 else ""
        return (
            f'<text x="{cx:.1f}" y="{cy + size * 0.35:.1f}" font-size="{size}"'
            f' text-anchor="middle" fill="{self.color()}"{weight}>{word}</text>'
        )

    def free_text(self) -> str:
        x, y = self.num(20, self.w - 200), self.num(30, self.h - 20)
        size = self.r.choice([14, 18, 22, 28])
        anchor = self.r.choice(["start", "middle", "end"])
        if anchor == "middle":
            x = max(x, 120)
        elif anchor == "end":
            x = max(x, 220)
        parts = [self.r.choice(WORDS)]
        tspans = ""
        if self.r.random() < 0.4:
            tspans = (
                f'<tspan fill="{self.color()}" font-weight="bold"> '
                f"{self.r.choice(WORDS)}</tspan>"
            )
        if self.r.random() < 0.3:
            tspans += f'<tspan x="{x}" dy="1.3em" font-size="{size * 0.8:.0f}">補足の行</tspan>'
        extra = ""
        if self.r.random() < 0.2:
            extra += f' letter-spacing="{self.r.choice([1, 2, 4])}"'
        if self.r.random() < 0.15:
            extra += ' text-decoration="underline"'
        if self.r.random() < 0.15:
            extra += ' font-family="Consolas, monospace"'
        return (
            f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
            f'fill="{self.color()}"{extra}{self.transform(text=True)}>{parts[0]}{tspans}</text>'
        )

    def group(self, depth: int = 0) -> str:
        items = []
        for _ in range(self.r.randint(2, 5)):
            roll = self.r.random()
            if roll < 0.15 and depth < 2:
                items.append(self.group(depth + 1))
            elif roll < 0.25:
                items.append(self.free_text())
            else:
                items.append(self.shape())
        attrs = self.transform(text=True)  # 中に文字があるので、傾けない
        if self.r.random() < 0.3:
            attrs += f' opacity="{self.num(0.5, 1)}"'
        if self.r.random() < 0.2:
            cls = self.uid("c")
            self.css.append(
                f".{cls} rect {{ stroke: {self.color()}; stroke-width: 2px; }}"
            )
            attrs += f' class="{cls}"'
        return f"<g{attrs}>{''.join(items)}</g>"

    def extras(self) -> str:
        out = []
        if self.r.random() < 0.4:  # use でくり返す
            sid = self.uid("s")
            self.defs.append(
                f'<rect id="{sid}" width="60" height="30" rx="6" {self.paint()}'
                f"{self.stroke()}/>"
            )
            for _ in range(self.r.randint(2, 4)):
                out.append(
                    f'<use href="#{sid}" x="{self.num(0, self.w - 80)}" '
                    f'y="{self.num(0, self.h - 40)}"/>'
                )
        if self.r.random() < 0.25:  # 入れ子の svg
            out.append(
                f'<svg x="{self.num(0, self.w - 200)}" y="{self.num(0, self.h - 120)}" '
                'width="200" height="120" viewBox="0 0 100 60">'
                f'<rect width="100" height="60" {self.paint()}{self.stroke()}/>'
                f'<circle cx="50" cy="30" r="20" fill="{self.color()}"/></svg>'
            )
        if self.r.random() < 0.25:  # 影
            fid = self.uid("f")
            self.defs.append(
                f'<filter id="{fid}"><feDropShadow dx="{self.num(-4, 4)}" '
                f'dy="{self.num(2, 6)}" stdDeviation="{self.num(2, 6)}" '
                f'flood-opacity="{self.num(0.2, 0.5)}"/></filter>'
            )
            out.append(
                f'<rect x="{self.num(20, self.w - 200)}" y="{self.num(20, self.h - 120)}" '
                f'width="160" height="90" rx="10" fill="#ffffff" filter="url(#{fid})"/>'
            )
        return "".join(out)

    def svg(self) -> str:
        body = self.extras() + "".join(
            self.group() for _ in range(self.r.randint(2, 4))
        )
        style = f"<style>{' '.join(self.css)}</style>" if self.css else ""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}" font-family="Segoe UI, Meiryo, sans-serif">'
            f"{style}<defs>{''.join(self.defs)}</defs>{body}</svg>\n"
        )


def generate(seed: int) -> str:
    return Fuzz(seed).svg()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-n", type=int, default=30, help="作る数")
    parser.add_argument("--seed", type=int, default=1, help="最初の seed")
    parser.add_argument("-o", "--output", type=Path, default=KIT / ".build" / "fuzz")
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=True)
    for seed in range(args.seed, args.seed + args.n):
        (args.output / f"fuzz-{seed:04d}.svg").write_text(generate(seed), "utf-8")
    print(f"{args.n} 個作りました: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
