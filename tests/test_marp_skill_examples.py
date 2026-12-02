"""examples/skill-examples/ (SKILL.md の決まりに沿って作った資料と図の例) を確かめる

- どの資料も、編集できる PPTX にしたとき警告が出ず、図はすべて画像ではなく図形になる
- 図は SKILL.md の見た目の原則を守っている (文字は水平、大きさは 18 以上、枠の大きさ)
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

KIT = Path(__file__).resolve().parent.parent
SKILL = KIT / "skills" / "marp-slides"
EXAMPLES = KIT / "examples" / "skill-examples"
DECKS = sorted(p for p in EXAMPLES.glob("*.md") if p.name != "README.md")
FIGURES = sorted((EXAMPLES / "assets").glob("*.svg"))
SVG = "{http://www.w3.org/2000/svg}"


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


def test_there_are_many_examples():
    assert len(DECKS) >= 3
    assert len(FIGURES) >= 20
    used = {
        m
        for deck in DECKS
        for m in re.findall(r"assets/([\w-]+\.svg)", deck.read_text("utf-8"))
    }
    assert used == {p.name for p in FIGURES}  # どの図もどれかの資料で使う


@pytest.mark.parametrize("deck", DECKS, ids=[p.stem for p in DECKS])
def test_deck_becomes_editable_pptx_without_warnings(deck: Path, tmp_path: Path):
    shutil.copytree(EXAMPLES, tmp_path / "slides")
    assets = tmp_path / "slides" / "assets"
    for name in ("background.png", "logo.png"):  # slideinit がそろえるもの
        shutil.copy(SKILL / "assets" / name, assets / name)
    md = tmp_path / "slides" / deck.name
    out = md.with_suffix(".pptx")
    assert ep.convert(md, out) == []
    figures = len(re.findall(r"!\[\]\(assets/[\w-]+\.svg\)", deck.read_text("utf-8")))
    with zipfile.ZipFile(out) as zf:
        slides = [
            n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)
        ]
        xml = "".join(zf.read(n).decode("utf-8") for n in slides)
    assert "svgBlip" not in xml
    assert xml.count("<p:grpSp>") == figures


def parents(root: ElementTree.Element) -> dict:
    return {child: parent for parent in root.iter() for child in parent}


@pytest.mark.parametrize("path", FIGURES, ids=[p.stem for p in FIGURES])
def test_figure_follows_the_skill(path: Path):
    root = ElementTree.parse(path).getroot()
    # 大きさは置き場所 (image / image-right・image-left) に合わせ、viewBox と同じ
    size = (root.get("width"), root.get("height"))
    # 1100x440 は、image の図を枠いっぱいに拡大する前の大きさ (今も使える)
    assert size in (
        ("1200", "480"),
        ("1200", "520"),
        ("1200", "570"),
        ("1100", "440"),
        ("560", "480"),
    )
    assert root.get("viewBox") == f"0 0 {size[0]} {size[1]}"
    up = parents(root)
    for text in root.iter(f"{SVG}text"):
        # 文字は水平に書く (文字にも、文字を囲むグループにも、回す・斜めにする変形を付けない)
        node = text
        while node is not None:
            transform = node.get("transform", "")
            assert not re.search(r"rotate|skew", transform), (path.name, transform)
            m = re.search(r"matrix\(([^)]*)\)", transform)
            if m:
                a, b, c, d = (float(v) for v in re.split(r"[\s,]+", m.group(1))[:4])
                assert b == 0 and c == 0, (path.name, transform)
            node = up.get(node)
        # 文字の大きさは 18 以上 (自分か、囲むグループの font-size)
        node, font = text, None
        while node is not None and font is None:
            font = node.get("font-size")
            node = up.get(node)
        assert font is not None and float(font) >= 18, (path.name, text.text, font)
    # 図形にでき、枠からはみ出さない
    data = path.read_bytes()
    w, h = ep.svg_size(data)
    d = ep.svg_drawing(data, 0, 0, w, h)
    for item in d.items:
        assert -2 <= item.x and item.x + item.w <= w + 2, (path.name, item)
        assert -2 <= item.y and item.y + item.h <= h + 2, (path.name, item)
