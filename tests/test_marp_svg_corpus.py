"""ほかのツール (matplotlib・Mermaid・Inkscape・Figma・draw.io・Illustrator) が書き出した SVG も、
画像ではなく PowerPoint の図形になることを確かめる"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

KIT = Path(__file__).resolve().parent.parent
SKILL = KIT / "skills" / "marp-slides"
CORPUS = sorted((Path(__file__).resolve().parent / "svg_corpus").glob("*.svg"))
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def load():
    spec = importlib.util.spec_from_file_location(
        "editable_pptx", SKILL / "editable_pptx.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ep = load()


def convert(path: Path):
    data = path.read_bytes()
    w, h = ep.svg_size(data)
    return ep.svg_drawing(data, 0, 0, w, h, path.stem, base=path.parent), w, h


def words(d) -> str:
    """図の中の文字 (図形の文字と、文字の箱)"""
    out = []
    for item in d.items:
        for para in getattr(item, "paras", []):
            out.append(ep.plain_text(para.runs))
    return " ".join(out)


def test_corpus_is_there():
    assert len(CORPUS) >= 20


@pytest.mark.parametrize("path", CORPUS, ids=[p.stem for p in CORPUS])
def test_tool_output_becomes_shapes(path: Path):
    d, w, h = convert(path)
    package = ep.build_package([ep.PageShapes("FFFFFF", [d])], "t")
    root = ElementTree.fromstring(package.parts["ppt/slides/slide1.xml"])
    assert not [e for e in root.iter() if "svgBlip" in e.tag]
    ids = [e.get("id") for e in root.iter(f"{P}cNvPr")]
    assert len(ids) == len(set(ids))
    for item in d.items:
        assert -40 <= item.x and item.x + item.w <= w + 40, item
        assert -40 <= item.y and item.y + item.h <= h + 40, item


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("mermaid-flow", ["申請", "金額は?", "部長承認", "10万以上"]),
        ("mermaid-flow-html", ["申請", "金額は?", "部長承認", "10万以上"]),
        ("mermaid-sequence", ["利用者", "GET /orders", "1 秒以内"]),
        ("mermaid-state-html", ["下書き", "申請中", "差し戻し"]),
        ("drawio-style", ["開始", "判定", "終了", "はい"]),
        ("mpl-bar", ["Bar chart", "Q1", "21"]),
    ],
)
def test_labels_are_kept_as_text(name: str, expected: list[str]):
    """HTML のラベル (foreignObject) や switch の代わりの文字も、編集できる文字になる"""
    d, _, _ = convert(next(p for p in CORPUS if p.stem == name))
    text = words(d)
    for word in expected:
        assert word in text
    assert "Text is not SVG" not in text  # draw.io の「表示できません」の注意は描かない


def test_matplotlib_axes_clip_keeps_the_plot():
    """軸の範囲の切り抜き (clip-path) の中の線は残り、はみ出す背景の四角は縮める"""
    d, _, _ = convert(next(p for p in CORPUS if p.stem == "mpl-line"))
    lines = [g for g in d.items if isinstance(g, ep.Geom) and g.kind == "path"]
    assert len(lines) > 10


def test_figma_drop_shadow_is_kept():
    d, _, _ = convert(next(p for p in CORPUS if p.stem == "figma-style"))
    shadows = [g.shadow for g in d.items if isinstance(g, ep.Geom) and g.shadow]
    assert shadows
    dx, dy, blur, color, alpha = shadows[0]
    assert (dx, dy, blur, color, alpha) == (0, 4, 8, "000000", 0.25)
    blue = [s for s in shadows if s[3] != "000000"]
    assert blue and blue[0][3] == "1F4E8C" and blue[0][4] == 0.4


def test_inkscape_arrowhead_size_comes_from_the_marker_shape():
    d, _, _ = convert(next(p for p in CORPUS if p.stem == "inkscape-style"))
    [arrow] = [g for g in d.items if isinstance(g, ep.Geom) and g.tail]
    assert (arrow.tail, arrow.tail_type) == ("lg", "arrow")


def test_mermaid_class_title_stays_bold():
    d, _, _ = convert(next(p for p in CORPUS if p.stem == "mermaid-class"))
    runs = [
        r
        for item in d.items
        for para in getattr(item, "paras", [])
        for r in para.runs
        if r.text == "Order"
    ]
    assert runs and all(r.bold for r in runs)
