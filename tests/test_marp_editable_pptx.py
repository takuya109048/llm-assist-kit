"""marp-slides スキルの、編集できる PPTX (skills/marp-slides/editable_pptx.py) のテスト

位置の期待値は、見本 (example.md) を Marp (marp-core) で HTML にし、Chromium で描画して
測った要素の上端 (px、スライドは 1280x720)。PPTX の段落の上端がこれと一致することを確かめる。
"""

from __future__ import annotations

import importlib.util
import re
import sys
import zipfile
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree

import pytest

SKILL = Path(__file__).resolve().parent.parent / "skills" / "marp-slides"
EXAMPLE = SKILL / "example.md"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "editable_pptx", SKILL / "editable_pptx.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ep = load()


def slides_of(text: str) -> list:
    return ep.parse_markdown(text)


def pages_of(path: Path = EXAMPLE) -> list:
    slides = ep.parse_markdown(path.read_text(encoding="utf-8"))
    layout = ep.Layout(path.parent, [])
    return [layout.slide(s, n, len(slides)) for n, s in enumerate(slides, start=1)]


def para_tops(page) -> dict[str, tuple[float, float]]:
    """上寄せのテキストボックスの、各段落の (左端, 上端)。キーは段落の先頭 8 文字"""
    tops: dict[str, tuple[float, float]] = {}
    for shape in page.shapes:
        if isinstance(shape, ep.TextBox) and shape.anchor == "t":
            y = shape.y + shape.inset_t
            for p in shape.paras:
                y += p.space_before
                key = ep.plain_text(p.runs).replace("\n", "")[:8].rstrip()
                tops.setdefault(key, (shape.x + p.mar_l, y))
                lines = ep.count_lines(p.runs, p.size, shape.w - p.mar_l)
                y += lines * p.line + p.space_after
    return tops


def shapes_named(page, name: str) -> list:
    return [s for s in page.shapes if getattr(s, "name", "") == name]


# ---- Markdown を読む ----


def test_front_matter_and_directives():
    slides = slides_of(
        "---\nmarp: true\ntheme: kit-slides\npaginate: true\n"
        'footer: "![logo](assets/logo.svg)"\n---\n\n'
        "<!-- _class: cover -->\n\n# 表紙\n\n---\n\n<!-- class: cols -->\n\n## A\n\n"
        "---\n\n<!-- _paginate: false -->\n\n## B\n\n---\n\n## C\n"
    )
    assert [s.cls for s in slides] == ["cover", "cols", "cols", "cols"]
    assert [s.paginate for s in slides] == [True, True, False, True]
    assert slides[0].footer == "![logo](assets/logo.svg)"


def test_speaker_notes_comments_are_not_text():
    [slide] = slides_of("## A\n\n<!-- 発表者のメモ -->\n\n本文\n")
    assert [type(b).__name__ for b in slide.blocks] == ["Heading", "Paragraph"]


def test_background_images_are_taken_out_of_the_text():
    [slide] = slides_of("![bg](assets/background.svg)\n\n# タイトル\n")
    assert [(b.src, b.alt) for b in slide.backgrounds] == [
        ("assets/background.svg", "bg")
    ]
    assert [type(b).__name__ for b in slide.blocks] == ["Heading"]


def test_code_fence_with_dashes_is_not_a_slide_break():
    slides = slides_of("## A\n\n```\n---\n```\n\n---\n\n## B\n")
    assert len(slides) == 2
    assert slides[0].blocks[1].text == "---"


def test_nested_lists():
    [slide] = slides_of(
        "- 1\n  - 1-1\n    - 1-1-1\n  - 1-2\n- 2\n\n3. 三\n4. 四\n   1. 四の一\n"
    )
    ul, ol = slide.blocks
    assert not ul.ordered and len(ul.items) == 2
    child = ul.items[0].children[0]
    assert [ep.plain_text(i.runs) for i in child.items] == ["1-1", "1-2"]
    assert ep.plain_text(child.items[0].children[0].items[0].runs) == "1-1-1"
    assert ol.ordered and ol.start == 3
    assert ep.plain_text(ol.items[1].children[0].items[0].runs) == "四の一"


def test_table_with_alignment():
    [slide] = slides_of("| a | b | c |\n| :-- | :-: | --: |\n| 1 | 2 |\n")
    [table] = slide.blocks
    assert table.aligns == ["l", "ctr", "r"]
    assert [[ep.plain_text(c) for c in row] for row in table.rows] == [["1", "2", ""]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("**太字** と *斜体*", [("太字", "b"), (" と ", ""), ("斜体", "i")]),
        (
            "`a*b*` と \\*星\\*",
            [("a*b*", "c"), (" と ", ""), ("*", ""), ("星", ""), ("*", "")],
        ),
        ("[リンク](https://example.com)", [("リンク", "l")]),
        ("1 行目\n2 行目", [("1 行目", ""), ("\n", ""), ("2 行目", "")]),
        ("A &amp; B<br>C", [("A & B", ""), ("\n", ""), ("C", "")]),
        ("snake_case_name", [("snake_case_name", "")]),
    ],
)
def test_inline(text: str, expected: list[tuple[str, str]]):
    def flags(r) -> str:
        return (
            ("b" if r.bold else "")
            + ("i" if r.italic else "")
            + ("c" if r.code else "")
            + ("l" if r.link else "")
        )

    assert [(r.text, flags(r)) for r in ep.parse_inline(text)] == expected


# ---- 文字の幅と折り返し ----


def test_count_lines_wraps_japanese_by_character_and_english_by_word():
    jp = [ep.Run("あ" * 10)]
    assert ep.count_lines(jp, 20, 200) == 1
    assert ep.count_lines(jp, 20, 199) == 2
    words = [ep.Run("hello world")]
    width = ep.max_content_width([ep.Run("world")], 20)  # "world" のほうが長い
    assert ep.count_lines(words, 20, width + 1) == 2
    assert ep.count_lines([ep.Run("a"), ep.Run("\n"), ep.Run("b")], 20, 500) == 2


def test_closing_punctuation_does_not_start_a_line():
    """「。」は前の文字といっしょに次の行に送る (行頭の禁則)"""
    runs = [ep.Run("ああああ。")]
    assert ep.count_lines(runs, 10, 40) == 2
    units = ep.text_units(runs, 10)
    assert [w for _, w in units] == [10, 10, 10, 20]


# ---- 位置 (Chromium で測った値と比べる) ----

# (スライド番号, 段落の先頭, 左端, 上端) ― Chromium で測った値
MEASURED = [
    # 1 カラムは、本文のかたまりを上下の真ん中に置く (あふれるときは上詰め)
    (2, "現状の課題（1", 108.0, 171.1),
    (2, "まとめ（ど真ん中", 108.0, 535.1),
    (3, "問い合わせ件数が", 108.0, 265.3),
    (3, "2024年度：月", 160.0, 304.3),
    (3, "回答までに平均", 108.0, 395.3),
    (4, "定型の質問は A", 56.0, 249.8),
    (4, "社内規程と過去の", 108.0, 296.3),
    (4, "難しい質問は担当", 56.0, 404.8),
    (4, "AI が回答でき", 108.0, 451.3),
    # cols は、2 つのカラムの上端をそろえ、全体を上下の真ん中に置く
    (5, "現行の対応", 56.0, 281.8),
    (5, "新方式", 672.0, 281.8),
    (5, "回答まで当日中を", 724.0, 419.3),
    # image-right / image-left のテキストも上下の真ん中
    (6, "社内ポータルから", 108.0, 305.0),
    (7, "一次回答", 676.8, 264.5),
    (7, "難しい質問は要点", 676.8, 420.5),
    # image は本文の余白が狭い (左右は線の端、上下は線から 8px)
    (9, "問い合わせ対応シ", 24.0, 76.0),
    (9, "社内ポータル・A", 24.0, 627.0),
    (10, "工数の削減分で、", 108.0, 459.0),
    (1, "情報システム部", 96.0, 388.0),
]


@pytest.mark.parametrize(("page", "text", "x", "y"), MEASURED)
def test_paragraph_positions_match_marp(page: int, text: str, x: float, y: float):
    tops = para_tops(pages_of()[page - 1])
    assert tops[text] == (pytest.approx(x, abs=0.5), pytest.approx(y, abs=0.5))


UNEVEN_COLS = """---
marp: true
theme: kit-slides
footer: "x"
---

<!-- _class: cols -->

## 高さの違う 2 カラム

### 左

- 要点 1
- 要点 2
- 要点 3
- 要点 4
- 要点 5

### 右

- 要点 A

---

## あふれる

""" + "".join(f"- {n}\n" for n in range(1, 14))


def test_cols_align_tops_and_center_the_taller_column():
    """低いカラムは高いカラムと上端をそろえ、高いカラムの高さで上下の真ん中に置く
    (Chromium: 小見出しはどちらも 236.3、要点 A は 282.8)"""
    page = ep.Layout(Path("."), []).slide(slides_of(UNEVEN_COLS)[0], 1, 2)
    tops = para_tops(page)
    assert tops["左"] == (56.0, pytest.approx(236.3, abs=0.5))
    assert tops["右"] == (672.0, pytest.approx(236.3, abs=0.5))
    assert tops["要点 A"] == (724.0, pytest.approx(282.8, abs=0.5))
    assert tops["要点 5"][1] == pytest.approx(464.8, abs=0.5)


def body_bottom(page) -> float:
    """本文 (上寄せのテキストボックス) の下端"""
    bottom = 0.0
    for shape in page.shapes:
        if isinstance(shape, ep.TextBox) and shape.anchor == "t":
            y = shape.y + shape.inset_t
            for p in shape.paras:
                lines = ep.count_lines(p.runs, p.size, shape.w - p.mar_l)
                y += p.space_before + lines * p.line + p.space_after
            bottom = max(bottom, y)
    return bottom


# 本文が入りきらないスライド。Chromium (marp-core + 足した zoom の CSS) で測った値と比べる
OVERFLOW = (
    """---
marp: true
theme: kit-slides
footer: "x"
---

## 1 カラムであふれる

"""
    + "".join(f"- 要点 {n}: 短めの文\n" for n in range(1, 15))
    + """
---

<!-- _class: cols -->

## 左だけあふれる

### 左

"""
    + "".join(f"- 左の要点 {n}\n" for n in range(1, 16))
    + """
### 右

- 右の要点 A
- 右の要点 B

---

<!-- _class: image-right -->

## 画像の横であふれる

### 説明

"""
    + "".join(f"- 要点 {n}: 短めの文\n" for n in range(1, 15))
    + """
![](assets/placeholder.svg)

---

## 入りきらない

"""
    + "".join(f"- {n}\n" for n in range(1, 41))
)


def overflow_pages() -> tuple[list, ep.Layout]:
    layout = ep.Layout(SKILL, [])
    slides = slides_of(OVERFLOW)
    return [layout.slide(s, n, len(slides)) for n, s in enumerate(slides, 1)], layout


def test_overflowing_body_shrinks_to_fit():
    """入りきらない本文は、入るまで文字を小さくする (CSS の zoom と同じ倍率。
    位置は Chromium で測った値: 要点 1 は (101.8, 94.9)、要点 14 は 615.3、下端は 649.6)"""
    pages, layout = overflow_pages()
    assert layout.fits[1] == {"body": 0.88}
    tops = para_tops(pages[0])
    assert tops["要点 1: 短め"] == (
        pytest.approx(101.8, abs=0.5),
        pytest.approx(94.9, abs=0.5),
    )
    assert tops["要点 14: 短"][1] == pytest.approx(615.3, abs=0.5)
    sizes = {
        round(p.size, 2)
        for s in pages[0].shapes
        if isinstance(s, ep.TextBox)
        for p in s.paras
    }
    assert sizes == {18, round(26 * 0.88, 2), 36}  # フッター・本文・タイトル
    assert body_bottom(pages[0]) <= ep.BODY_BOTTOM + 0.5


def test_only_the_overflowing_column_shrinks():
    """cols は入りきらないカラムだけを小さくし、上端は 2 つのカラムでそろえる
    (Chromium: 小見出しはどちらも 88.3、右の要点 A は 134.8、左の要点 15 は 621.3)"""
    pages, layout = overflow_pages()
    assert layout.fits[2] == {"left": 0.78}
    tops = para_tops(pages[1])
    assert tops["左"][1] == tops["右"][1] == pytest.approx(88.3, abs=0.5)
    assert tops["右の要点 A"] == (724.0, pytest.approx(134.8, abs=0.5))
    assert tops["左の要点 15"][1] == pytest.approx(621.3, abs=0.5)
    assert {
        p.size
        for s in pages[1].shapes
        if isinstance(s, ep.TextBox) and s.x > 600
        for p in s.paras
    } == {30, 26}  # 右はそのまま
    assert body_bottom(pages[1]) <= ep.BODY_BOTTOM + 0.5


def test_text_beside_image_shrinks_to_fit():
    pages, layout = overflow_pages()
    assert layout.fits[3] == {"body": 0.82}
    assert body_bottom(pages[2]) <= ep.BODY_BOTTOM + 0.5
    [image] = [s for s in pages[2].shapes if isinstance(s, ep.Picture)]
    assert image.w == pytest.approx(ep.IMAGE_W)  # 画像は小さくしない


def test_body_that_does_not_fit_at_half_size_is_packed_to_the_top():
    """50% にしても入らなければ、50% で上から詰め、警告を出す (Chromium: 90.6)"""
    pages, layout = overflow_pages()
    assert layout.fits[4] == {"body": ep.MIN_FIT}
    assert para_tops(pages[3])["1"][1] == pytest.approx(90.6, abs=0.5)
    assert any(w.startswith("スライド 4: 本文が多すぎて") for w in layout.warn)
    assert not any(w.startswith("スライド 1") for w in layout.warn)


def test_slides_that_fit_are_not_changed():
    page = ep.Layout(Path("."), []).slide(slides_of(UNEVEN_COLS)[0], 1, 2)
    assert {
        p.size for s in page.shapes if isinstance(s, ep.TextBox) for p in s.paras
    } == {
        26,
        30,
        36,
        18,
    }


def test_scale_shape_scales_tables_and_drawings_around_the_origin():
    cell = ep.Cell([ep.Para([ep.Run("a")], 22, 33)], None, 32, 8)
    other = ep.Cell([], None, 32, 8)
    table = ep.TableShape(100, 200, [50, 70], [40], [[cell, other]])
    ep.scale_shape(table, 100, 100, 0.5)
    assert (table.y, table.col_widths, table.row_heights) == (150, [25, 35], [20])
    assert (cell.pad_x, cell.pad_y, cell.paras[0].size) == (16, 4, 11)
    geom = ep.Geom("path", 300, 300, 100, 50, stroke_w=2, path=[("M", [(10, 20)])])
    drawing = ep.Drawing(300, 300, 100, 50, [geom])
    ep.scale_shape(drawing, 100, 100, 0.5)
    assert (drawing.x, drawing.w, geom.x, geom.y, geom.w) == (200, 50, 200, 200, 50)
    assert (geom.stroke_w, geom.path) == (1, [("M", [(5, 10)])])


def test_fit_markdown_adds_scoped_zoom_to_the_overflowing_slides(tmp_path: Path):
    source = tmp_path / "s.md"
    text = OVERFLOW.replace("## 入りきらない", "```\n---\n```\n\n## 入りきらない")
    source.write_text(text, encoding="utf-8")
    fitted, warnings = ep.fit_markdown(source)
    assert fitted is not None
    chunks = ep.split_slides(ep.split_front_matter(fitted)[1])
    assert len(chunks) == 4  # コードブロックの中の --- では分けない
    assert (
        chunks[0]
        .rstrip()
        .endswith(
            "<style scoped>section > :not(h2, header, footer, p:has(> img:only-child))"
            " { zoom: 0.88; }</style>"
        )
    )
    assert "h3 ~ h3, h3 ~ h3 ~ *) { zoom: 0.78; }" in chunks[1]
    assert "zoom: 0.82" in chunks[2]
    assert chunks[3].rstrip().endswith("{ zoom: 0.5; }</style>")
    assert fitted.startswith("---\nmarp: true")  # フロントマターはそのまま
    assert [w[:7] for w in warnings] == ["スライド 4:"]


def test_fit_markdown_returns_none_when_everything_fits(tmp_path: Path):
    source = tmp_path / "s.md"
    source.write_text(UNEVEN_COLS.split("---\n\n## あふれる")[0], encoding="utf-8")
    assert ep.fit_markdown(source) == (None, [])


def test_centered_top():
    assert ep.centered_top(0) == (ep.BODY_TOP + ep.BODY_BOTTOM) / 2
    assert ep.centered_top(10_000) == ep.BODY_TOP


def test_header_footer_and_lines_match_theme():
    page = pages_of()[1]
    [title] = shapes_named(page, "タイトル")
    assert (title.x, title.y, title.w, title.h, title.anchor) == (
        56,
        0,
        1168,
        68,
        "ctr",
    )
    assert title.paras[0].size == 36 and title.paras[0].bold
    assert title.paras[0].color == ep.TEXT  # 文字は黒 (青ではない)
    # 線は同じ太さ (2px) のグレーで、左右の端から 24px 離す
    rects = [s for s in page.shapes if isinstance(s, ep.Rect)]
    lines = [(s.x, s.y, s.w, s.h, s.color) for s in rects]
    assert lines == [(24, 66, 1232, 2, "B3B3B3"), (24, 668, 1232, 2, "B3B3B3")]
    [logo] = shapes_named(page, "ロゴ")
    # footer img: 高さ 34px、右端は 1280 - 56、フッター (高さ 52px) の上下の真ん中
    assert (logo.h, logo.x + logo.w, logo.y) == (34, 1224, 677)
    assert logo.w == pytest.approx(34 * 160 / 48)
    [number] = shapes_named(page, "ページ番号")
    assert [r.text for r in number.paras[0].runs] == ["2", " / 11"]
    assert number.paras[0].size == ep.PAGE_NUMBER_SIZE == 24
    assert number.paras[0].field_slidenum


def test_cover_layout():
    page = pages_of()[0]
    assert page.background == ep.WHITE
    bg, title, line, sub = page.shapes
    assert (bg.x, bg.y, bg.w, bg.h) == (0, 0, 1280, 720)
    assert (title.x, title.y, title.w, title.h, title.anchor) == (96, 0, 1088, 329, "b")
    assert (line.x, line.y, line.w, line.h) == (96, 357, 1088, 3)
    assert (sub.x, sub.y) == (96, 388)
    # 表紙の文字と線は黒
    assert (title.paras[0].color, line.color, sub.paras[0].color) == (ep.TEXT,) * 3
    runs = [r.text for r in sub.paras[0].runs]
    assert runs == ["情報システム部 業務改善課", "\n", "2026年11月25日"]


def test_side_images_match_marp():
    """image-right / image-left の画像 (Chromium: 幅 588.8、上端 149.2)"""
    right = [
        s for s in pages_of()[5].shapes if isinstance(s, ep.Picture) and s.name == "図"
    ]
    left = [
        s for s in pages_of()[6].shapes if isinstance(s, ep.Picture) and s.name == "図"
    ]
    assert [(round(s.x, 1), round(s.y, 1), round(s.w, 1)) for s in right] == [
        (635.2, 149.2, 588.8)
    ]
    assert [(round(s.x, 1), round(s.y, 1), round(s.w, 1)) for s in left] == [
        (56.0, 149.2, 588.8)
    ]


def test_table_layout_matches_marp():
    """table クラスの表 (Chromium: 上端 186.5、行の高さ 61、幅 1168)"""
    page = pages_of()[7]
    [table] = [s for s in page.shapes if isinstance(s, ep.TableShape)]
    assert table.y == pytest.approx(187.0)
    assert table.row_heights == [61.0] * 6
    assert sum(table.col_widths) == pytest.approx(1168)
    header = table.rows[0][0]
    assert header.fill == ep.ACCENT and header.paras[0].color == ep.WHITE
    assert header.paras[0].align == "ctr" and table.rows[1][0].paras[0].align == "l"
    assert [r[0].fill for r in table.rows[1:]] == [ep.WHITE, ep.ZEBRA] * 2 + [ep.WHITE]


def test_normal_table_fits_its_text():
    """ふつうの表は文字に合わせた幅 (列は文字が 1 行に収まる幅)"""
    page = pages_of()[9]
    [table] = [s for s in page.shapes if isinstance(s, ep.TableShape)]
    assert (table.x, table.y) == (56.5, 242.5)  # 上下の真ん中 (Chromium: 242)
    assert table.row_heights == [50.0] * 4  # 8 + 33 + 8 + 1
    assert 400 < sum(table.col_widths) < 460


def test_image_layout_places_the_svg_figure():
    """image クラスの図 (1200x480 の SVG) は、小見出しと説明の間 (1232x490.5) いっぱいに
    縦横比を保って拡大して置く (Chromium の object-fit: contain: x 26.9、y 125.5)"""
    page = pages_of()[8]
    [fig] = [s for s in page.shapes if s.name == "図"]
    assert isinstance(fig, ep.Drawing)  # PowerPoint の図形のグループになる
    box = (round(fig.x, 1), round(fig.y, 1), round(fig.w, 1), round(fig.h, 1))
    assert box == (26.9, 125.5, 1226.2, 490.5)


def test_image_layout_figure_only_fills_the_body(tmp_path: Path):
    """図だけの image スライドは、ヘッダーとフッターの線の間 (1232x584) いっぱいに拡大する
    (Chromium: x 25.3、y 76、1229.5x584)。写真などの画像は元の大きさより大きくしない"""
    (tmp_path / "assets").mkdir()
    flow = (ep.Path(ep.__file__).parent / "assets" / "example-flow.svg").read_text(
        encoding="utf-8"
    )
    (tmp_path / "assets" / "fig.svg").write_text(
        flow.replace(
            '"1200" height="480" viewBox="0 0 1200 480"',
            '"1200" height="570" viewBox="0 0 1200 570"',
        ),
        encoding="utf-8",
    )
    png = ep.Path(ep.__file__).parent / "assets" / "logo.png"
    (tmp_path / "assets" / "photo.png").write_bytes(png.read_bytes())
    md = tmp_path / "s.md"
    md.write_text(
        "---\nmarp: true\n---\n\n<!-- _class: image -->\n\n## 図だけ\n\n"
        "![](assets/fig.svg)\n\n---\n\n<!-- _class: image -->\n\n## 写真\n\n"
        "![](assets/photo.png)\n",
        encoding="utf-8",
    )
    fig_page, photo_page = pages_of(md)
    [fig] = [s for s in fig_page.shapes if s.name == "図"]
    box = (round(fig.x, 1), round(fig.y, 1), round(fig.w, 1), round(fig.h, 1))
    assert box == (25.3, 76.0, 1229.5, 584.0)
    [photo] = [s for s in photo_page.shapes if isinstance(s, ep.Picture)]
    assert (photo.w, photo.h) == ep.image_size(tmp_path / "assets" / "photo.png")


@pytest.mark.parametrize(
    ("text", "color"),
    [
        ('<span class="red">平均 2 日</span>', "D32F2F"),
        ('<span class="blue">平均 2 日</span>', "1F4E8C"),
        ("<span class='big green'>平均 2 日</span>", "2E7D32"),
        ('<span style="color: #f60">平均 2 日</span>', "FF6600"),
        ('<span style="color:rgb(10, 20, 30)">平均 2 日</span>', "0A141E"),
        ('<span style="font-weight: bold; color: purple">平均 2 日</span>', "800080"),
        ("<span>平均 2 日</span>", None),
    ],
)
def test_span_colors(text: str, color: str | None):
    """<span class="red"> や style="color: ..." で文字の色を変える"""
    [run] = ep.parse_inline(text)
    assert (run.text, run.color) == ("平均 2 日", color)


def test_span_color_in_pptx_and_nested_markdown():
    [slide] = slides_of(
        '## A\n\n- 回答まで<span class="red">**平均 2 日**</span>、*斜体*\n'
    )
    page = ep.Layout(Path("."), []).slide(slide, 1, 1)
    xml = ep.SlideWriter(ep.Package()).xml(page)
    run = re.search(r"<a:r><a:rPr ([^>]*)>(.*?)</a:rPr><a:t>平均 2 日</a:t>", xml)
    assert run
    assert 'b="1"' in run.group(1)
    assert '<a:srgbClr val="D32F2F"/>' in run.group(2)
    italic = re.search(r"<a:r><a:rPr ([^>]*)>(?:(?!<a:r>).)*?<a:t>斜体</a:t>", xml)
    assert italic and 'i="1"' in italic.group(1)  # *強調* は斜体のまま (色は付けない)


def test_span_colors_in_headings():
    """見出し (表紙のタイトル・ヘッダーのタイトル・小見出し) の中の <span> も色分けする"""
    md = (
        '<!-- _class: cover -->\n\n# 発表の<span class="blue">タイトル</span>\n\n---\n\n'
        '## 現状の<span class="red">課題</span>\n\n'
        '### 小見出しの<span class="green">効果</span>\n\n本文\n'
    )
    slides = slides_of(md)
    layout = ep.Layout(Path("."), [])
    [cover_title] = shapes_named(layout.slide(slides[0], 1, 2), "タイトル")
    page = layout.slide(slides[1], 2, 2)
    [title] = shapes_named(page, "タイトル")
    h3 = next(
        p
        for s in page.shapes
        if isinstance(s, ep.TextBox) and s.name == "テキスト"
        for p in s.paras
        if ep.plain_text(p.runs).startswith("小見出し")
    )
    for para, expected in (
        (cover_title.paras[0], [("発表の", None), ("タイトル", "1F4E8C")]),
        (title.paras[0], [("現状の", None), ("課題", "D32F2F")]),
        (h3, [("小見出しの", None), ("効果", "2E7D32")]),
    ):
        assert [(r.text, r.color) for r in para.runs] == expected
        assert para.bold and para.color == ep.TEXT  # 色の無い部分は黒の太字


def test_simple_html_tags():
    runs = ep.parse_inline("<b>太</b><u>下</u><i>斜</i><s>消</s><div>中</div>")
    assert [(r.text, r.bold, r.underline, r.italic, r.strike) for r in runs] == [
        ("太", True, False, False, False),
        ("下", False, True, False, False),
        ("斜", False, False, True, False),
        ("消", False, False, False, True),
        ("中", False, False, False, False),  # そのほかのタグは表示しない
    ]


def test_center_layout_is_one_box_centered_vertically():
    page = pages_of()[10]
    [body] = shapes_named(page, "本文")
    assert (body.x, body.y, body.w, body.h, body.anchor) == (56, 88, 1168, 564, "ctr")
    h3, p = body.paras
    assert (h3.size, h3.align, p.size, p.align) == (44, "ctr", 34, "ctr")
    assert p.space_before == pytest.approx(22 + 10.2)  # h3 の下 + p の上 (重ねない)


def test_center_list_is_centered_as_a_block():
    [slide] = slides_of("<!-- _class: center -->\n\n## A\n\n- 短い\n- もう少し長い\n")
    page = ep.Layout(Path("."), []).slide(slide, 1, 1)
    [body] = shapes_named(page, "本文")
    first, second = body.paras
    assert first.mar_l == second.mar_l
    width = 68 + 6 * 34 * ep.WIDTH_SLACK  # 記号の幅 + 「もう少し長い」
    assert first.mar_l == pytest.approx((1168 - width) / 2 + 68)
    assert body.inset_t == pytest.approx(0.2 * 34)  # ul の上の余白


# ---- PPTX ファイル ----


@pytest.fixture(scope="module")
def example_pptx(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("pptx") / "example.pptx"
    assert ep.convert(EXAMPLE, out) == []
    return out


def test_package_parts_are_valid_and_linked(example_pptx: Path):
    with zipfile.ZipFile(example_pptx) as zf:
        names = set(zf.namelist())
        assert zf.testzip() is None
        types = ElementTree.fromstring(zf.read("[Content_Types].xml"))
        overrides = {e.get("PartName", "")[1:] for e in types if e.get("PartName")}
        defaults = {e.get("Extension") for e in types if e.get("Extension")}
        for name in names:
            if name.endswith(".xml") or name.endswith(".rels"):
                ElementTree.fromstring(zf.read(name))  # XML として正しい
            if name.endswith(".xml") and name != "[Content_Types].xml":
                assert name in overrides, name
            else:
                assert (
                    name.rsplit(".", 1)[-1] in defaults or name == "[Content_Types].xml"
                )
        for name in names:
            if not name.endswith(".rels"):
                continue
            base = name.replace("_rels/", "").removesuffix(".rels")
            folder = base.rsplit("/", 1)[0] if "/" in base else ""
            for rel in ElementTree.fromstring(zf.read(name)):
                if rel.get("TargetMode") == "External":
                    continue
                target = rel.get("Target", "")
                path = (Path(folder) / target).as_posix() if folder else target
                parts: list[str] = []
                for part in path.split("/"):
                    if part == "..":
                        parts.pop()
                    elif part not in ("", "."):
                        parts.append(part)
                assert "/".join(parts) in names, (name, target)


def test_slides_have_editable_text_tables_and_lists(example_pptx: Path):
    with zipfile.ZipFile(example_pptx) as zf:
        slides = sorted(
            n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)
        )
        assert len(slides) == 11
        xml = {n: zf.read(n).decode("utf-8") for n in slides}
        presentation = zf.read("ppt/presentation.xml").decode("utf-8")
    assert '<p:sldSz cx="12192000" cy="6858000"/>' in presentation  # 1280x720px
    # 見出しの中の色分け: 「課題」だけ赤
    assert re.search(
        r"<a:t>現状の</a:t>.*?<a:srgbClr val=\"D32F2F\"/>.*?<a:t>課題</a:t>",
        xml["ppt/slides/slide3.xml"],
    )
    assert '<a:buChar char="•"/>' in xml["ppt/slides/slide3.xml"]
    assert '<a:buAutoNum type="arabicPeriod"/>' in xml["ppt/slides/slide2.xml"]
    assert "<a:tbl>" in xml["ppt/slides/slide8.xml"]
    assert "<a:t>一部部署で試験運用</a:t>" in xml["ppt/slides/slide8.xml"]
    assert 'type="slidenum"' in xml["ppt/slides/slide2.xml"]
    # 半角英数は Segoe UI、日本語はメイリオ。行の高さは固定 (26px × 1.5 = 29.25pt)
    assert (
        '<a:latin typeface="Segoe UI"/><a:ea typeface="Meiryo"/>'
        in xml["ppt/slides/slide3.xml"]
    )
    assert '<a:lnSpc><a:spcPts val="2925"/></a:lnSpc>' in xml["ppt/slides/slide3.xml"]
    # 自動で文字を縮めない
    assert all("<a:normAutofit" not in x for x in xml.values())


def test_images_are_embedded(example_pptx: Path):
    """PNG (背景・ロゴ) はそのまま、SVG (仮の画像) は代わりの PNG を付けて入れる。
    SVG の図 (example-flow.svg) は図形になるので、画像としては入らない"""
    with zipfile.ZipFile(example_pptx) as zf:
        names = zf.namelist()
        cover = zf.read("ppt/slides/slide1.xml").decode("utf-8")
        cover_rels = zf.read("ppt/slides/_rels/slide1.xml.rels").decode("utf-8")
        background = zf.read("ppt/media/image1.png")
        side = zf.read("ppt/slides/slide6.xml").decode("utf-8")
    assert background == (SKILL / "assets" / "background.png").read_bytes()
    assert "../media/image1.png" in cover_rels and "svgBlip" not in cover
    assert "svgBlip" in side
    assert "ppt/media/fallback.png" in names
    # 同じ画像は 1 回だけ入れる (ロゴは全ページで同じもの)
    media = sorted(n for n in names if n.startswith("ppt/media/"))
    assert media == [
        "ppt/media/fallback.png",
        "ppt/media/image1.png",
        "ppt/media/image2.png",
        "ppt/media/image3.svg",
    ]


def test_png_fallback_is_a_valid_png():
    data = ep.png_1x1()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert ep.image_size_from_bytes(data, ".png") == (1.0, 1.0)


def test_missing_image_is_a_warning(tmp_path: Path):
    md = tmp_path / "s.md"
    md.write_text(
        "---\nmarp: true\n---\n\n<!-- _class: image -->\n\n## A\n\n![](none.png)\n",
        encoding="utf-8",
    )
    warnings = ep.convert(md, tmp_path / "s.pptx")
    assert warnings == ["画像がありません (省きました): none.png"]
    assert (tmp_path / "s.pptx").is_file()


def test_special_characters_are_escaped(tmp_path: Path):
    md = tmp_path / "s.md"
    md.write_text('## A & B <c> "d"\n\n- 1 < 2 & 3\n', encoding="utf-8")
    ep.convert(md, tmp_path / "s.pptx")
    with zipfile.ZipFile(tmp_path / "s.pptx") as zf:
        xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
    ElementTree.fromstring(xml)
    # 知らない HTML のタグは、Marp (--html) と同じく表示しない
    assert "<a:t>A &amp; B </a:t>" in xml and "<a:t> &quot;d&quot;</a:t>" in xml
    assert "&lt;c&gt;" not in xml
    assert "<a:t>1 &lt; 2 &amp; 3</a:t>" in xml


@pytest.mark.parametrize(
    ("name", "data", "size"),
    [
        (
            "a.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" width="160" height="48"/>',
            (160, 48),
        ),
        (
            "b.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 30"/>',
            (40, 30),
        ),
        (
            "c.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" width="80" viewBox="0 0 40 30"/>',
            (80, 60),
        ),
        ("d.gif", b"GIF89a\x10\x00\x20\x00" + b"\x00" * 10, (16, 32)),
    ],
)
def test_image_size(tmp_path: Path, name: str, data: bytes, size: tuple[int, int]):
    path = tmp_path / name
    path.write_bytes(data)
    assert ep.image_size(path) == size


def test_theme_values_match_theme_css():
    """editable_pptx.py の寸法と色は theme.css と同じ (theme.css を変えたら合わせる)"""
    css = (SKILL / "theme.css").read_text(encoding="utf-8")
    assert f"--kit-accent: #{ep.ACCENT.lower()};" in css
    assert f"--kit-header-h: {ep.HEADER_H}px;" in css
    assert f"--kit-footer-h: {ep.FOOTER_H}px;" in css
    assert f"--kit-side: {ep.SIDE}px;" in css
    assert f"--kit-line: #{ep.LINE.lower()};" in css
    assert f"--kit-line-w: {ep.LINE_W}px;" in css
    assert f"--kit-line-inset: {ep.LINE_INSET}px;" in css
    assert f"--kit-body-gap-top: {ep.BODY_GAP_TOP}px;" in css
    assert f"--kit-body-gap-bottom: {ep.BODY_GAP_BOTTOM}px;" in css
    assert "(var(--kit-header-h) + var(--kit-body-gap-top)) var(--kit-side)" in css
    assert "font-size: 26px;\n  line-height: 1.5;" in css
    assert "column-gap: 64px;" in css
    assert "--kit-image-w: 46%;" in css
    assert "padding: 0 96px;" in css
    assert f"height: {ep.LOGO_H}px;" in css
    assert f"font-size: {ep.PAGE_NUMBER_SIZE}px;\n  color: var(--kit-muted);" in css
    # 文字は黒が基本 (青は線・表の見出しの背景・表紙の背景だけ)
    assert not re.search(r"(?<![-\w])color: var\(--kit-accent\)", css)


def test_headings_are_black():
    """見出し (ヘッダーのタイトル・小見出し・center の小見出し) の文字は黒"""
    pages = pages_of()
    for page in pages[1:]:
        for shape in page.shapes:
            if isinstance(shape, ep.TextBox):
                for p in shape.paras:
                    assert p.color in (ep.TEXT, ep.MUTED), (shape.name, p.color)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Marp (markdown-it) で確かめた結果と同じにする
        (
            '回答まで**<span class="red">平均</span>**かかる',
            [("回答まで**", False), ("平均", False), ("**かかる", False)],
        ),
        (
            '回答まで<span class="red">**平均**</span>かかる',
            [("回答まで", False), ("平均", True), ("かかる", False)],
        ),
        ("「**重要**」です", [("「", False), ("重要", True), ("」です", False)]),
        ("**重要。**です", [("**重要。**です", False)]),
        ("a * b * c", [("a * b * c", False)]),
        ("これは**太字**です", [("これは", False), ("太字", True), ("です", False)]),
    ],
)
def test_emphasis_follows_markdown_flanking_rules(text: str, expected: list):
    """** や * は、前後の文字によっては太字・斜体にならない (Marp と同じ)"""
    runs = ep.parse_inline(text)
    assert [(r.text, r.bold) for r in runs] == expected


def test_skill_puts_bold_inside_span():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert '<span class="red">**言葉**</span>' in text
    assert "外側に書くと" in text
