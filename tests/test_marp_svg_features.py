"""SVG の図を PowerPoint の図形にするときの、いろいろな書き方 (変形・use・<style>・
グラデーション・影・画像・文字の向きなど) のテスト"""

from __future__ import annotations

import importlib.util
import math
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

KIT = Path(__file__).resolve().parent.parent
SKILL = KIT / "skills" / "marp-slides"
EXAMPLES = sorted((KIT / "examples" / "svg").glob("*.svg"))
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
# 1x1 の PNG
PNG = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
    "2mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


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


def svg(body: str, w: int = 1000, h: int = 400, extra: str = "") -> bytes:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{w}" height="{h}" viewBox="0 0 {w} {h}"{extra}>{body}</svg>'
    ).encode()


def draw(body: str, w: int = 1000, h: int = 400, **kw):
    return ep.svg_drawing(svg(body, w, h), 0, 0, w, h, **kw)


def geoms(d, kind: str | None = None) -> list:
    return [
        g
        for g in d.items
        if isinstance(g, ep.Geom) and (kind is None or g.kind == kind)
    ]


def texts(d) -> list:
    return [t for t in d.items if isinstance(t, ep.TextBox)]


def slide_xml(d) -> ElementTree.Element:
    """図を 1 枚のスライドにした XML (XML として正しいことも確かめる)"""
    package = ep.build_package([ep.PageShapes("FFFFFF", [d])], "t")
    xml = package.parts["ppt/slides/slide1.xml"].decode("utf-8")
    return ElementTree.fromstring(xml)


# ---- 見本 ----


@pytest.mark.parametrize("path", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_examples_become_editable_shapes(path: Path, tmp_path: Path):
    """examples/svg/ の見本は、どれも画像ではなく図形のグループになる"""
    data = path.read_bytes()
    w, h = ep.svg_size(data)
    d = ep.svg_drawing(data, 0, 0, w, h, path.stem, base=path.parent)
    assert d.items
    root = slide_xml(d)
    assert not [e for e in root.iter() if "svgBlip" in e.tag]
    ids = [e.get("id") for e in root.iter(f"{P}cNvPr")]
    assert len(ids) == len(set(ids))
    # 図形は図の枠からはみ出さない (影や太い線の分の余裕は見る)
    for item in d.items:
        assert -20 <= item.x and item.x + item.w <= w + 20
        assert -20 <= item.y and item.y + item.h <= h + 20


def test_there_are_many_examples():
    assert len(EXAMPLES) >= 12


# ---- 変形 ----


def test_rotated_box_keeps_its_center_and_its_text():
    d = draw(
        '<g transform="rotate(30 200 100)">'
        '<rect x="100" y="70" width="200" height="60" fill="#d32f2f"/>'
        '<text x="200" y="110" font-size="24" fill="#ffffff" '
        'text-anchor="middle">NEW</text></g>'
    )
    [box] = geoms(d)
    assert texts(d) == []  # 回した文字は、同じ角度の箱の文字になる
    assert box.rot == pytest.approx(30)
    assert (box.x + box.w / 2, box.y + box.h / 2) == pytest.approx((200, 100))
    assert (box.w, box.h) == pytest.approx((200, 60))
    assert ep.plain_text(box.paras[0].runs) == "NEW"
    [xfrm] = [e for e in slide_xml(d).iter(f"{A}xfrm") if e.get("rot")]
    assert xfrm.get("rot") == str(30 * 60000)


def test_quarter_turn_swaps_width_and_height():
    d = draw(
        '<rect x="0" y="0" width="100" height="40" '
        'transform="translate(200 100) rotate(90)"/>'
    )
    [box] = geoms(d)
    assert box.rot == 0
    assert (box.x, box.y, box.w, box.h) == pytest.approx((160, 100, 40, 100))


def test_rotations_that_cancel_out_stay_upright():
    d = draw(
        '<g transform="rotate(60 500 200)"><g transform="rotate(-60 500 50)">'
        '<rect x="450" y="30" width="100" height="40" rx="20"/></g></g>'
    )
    [box] = geoms(d)
    assert box.rot == 0 and box.kind == "roundRect"
    cx, cy = (
        500 + 150 * math.cos(math.radians(-30)),
        200 + 150 * math.sin(math.radians(-30)),
    )
    assert (box.x + 50, box.y + 20) == pytest.approx((cx, cy))


def test_skewed_box_and_ellipse_become_freeforms():
    d = draw(
        '<rect width="100" height="50" transform="translate(100 0) skewX(-30)"/>'
        '<ellipse cx="50" cy="50" rx="40" ry="20" transform="matrix(1 0.5 0 1 0 0)"/>'
    )
    rect, ellipse = geoms(d)
    assert rect.kind == ellipse.kind == "path"
    pts = [p for c, ps in rect.path for p in ps if c in ("M", "L")]
    # 左下の角 (100, 50) は、左へ 50·tan30° ずれる
    assert (rect.x + pts[3][0], rect.y + pts[3][1]) == pytest.approx(
        (100 - 50 * math.tan(math.radians(30)), 50)
    )
    assert any(c == "C" for c, _ in ellipse.path)


def test_rotated_line_and_text():
    d = draw(
        '<line x1="0" y1="0" x2="100" y2="0" stroke="black" '
        'transform="translate(100 100) rotate(90)"/>'
        '<text x="0" y="0" font-size="20" transform="translate(300,200) rotate(-90)">'
        "縦の名前</text>"
    )
    [line] = geoms(d, "line")
    assert (line.x, line.y, line.w, line.h) == pytest.approx((100, 100, 0, 100))
    [text] = texts(d)
    assert text.rot == pytest.approx(-90)
    # 回す前の文字の箱の左端の真ん中は、ベースライン (x=300) から文字の上の向き (左) へずれる
    cx, cy = text.x + text.w / 2, text.y + text.h / 2
    left_mid = ep.rotate_point((text.x, cy), (cx, cy), -90)
    assert left_mid[0] == pytest.approx(300 - (ep.SVG_TEXT_BASELINE - 0.6) * 20)


def test_nested_svg_and_percent_lengths():
    d = draw(
        '<svg x="100" y="50" width="200" height="100" viewBox="0 0 20 10">'
        '<rect width="10" height="5"/></svg>'
        '<rect x="50%" y="25%" width="10%" height="10%"/>'
    )
    a, b = geoms(d)
    assert (a.x, a.y, a.w, a.h) == pytest.approx((100, 50, 100, 50))
    assert (b.x, b.y, b.w, b.h) == pytest.approx((500, 100, 100, 40))


# ---- use と <style> ----


def test_use_repeats_shapes_and_symbols():
    d = draw(
        '<defs><rect id="card" width="80" height="40" rx="6" fill="#eee"/>'
        '<symbol id="s" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5"/></symbol></defs>'
        '<use href="#card" x="10" y="20"/><use xlink:href="#card" x="110" y="20" '
        'fill="red"/><use href="#s" x="300" y="0" width="40" height="40"/>'
    )
    first, second, circle = geoms(d)
    assert (first.x, first.y, first.kind) == (10, 20, "roundRect")
    assert second.x == 110 and second.fill == "EEEEEE"  # 自分の fill が勝つ
    assert circle.kind == "ellipse"
    assert (circle.x, circle.y, circle.w) == pytest.approx((300, 0, 40))


def test_style_sheet_rules():
    d = draw(
        "<style>rect { fill: #111111; } .box { fill: #222222; stroke: blue; }"
        " #main { fill: #333333; } g .inner { fill: #444444 }"
        " .a.b { stroke-width: 7 } text { font-size: 30px; fill: green }"
        " rect:hover { fill: red } @media print { rect { fill: red } }</style>"
        '<rect width="9" height="9"/>'
        '<rect class="box" x="20" width="9" height="9" fill="#999999"/>'
        '<rect class="box" id="main" x="40" width="9" height="9"/>'
        '<g><rect class="inner" x="60" width="9" height="9"/></g>'
        '<rect class="box" x="80" width="9" height="9" style="fill:#555555"/>'
        '<rect class="a b" x="100" width="9" height="9" stroke="black"/>'
        '<text x="200" y="100">文字</text>'
    )
    fills = [g.fill for g in geoms(d)]
    assert fills == ["111111", "222222", "333333", "444444", "555555", "111111"]
    assert geoms(d)[1].stroke == "0000FF"
    assert geoms(d)[5].stroke_w == 7
    [text] = texts(d)
    assert (text.paras[0].size, text.paras[0].color) == (30, "008000")


# ---- 色・塗り・線 ----


def test_colors_and_transparency():
    d = draw(
        '<rect width="9" height="9" fill="rgba(255, 0, 0, 0.5)"/>'
        '<rect width="9" height="9" fill="hsl(120, 100%, 25%)" opacity="0.5" '
        'fill-opacity="0.5"/>'
        '<rect width="9" height="9" fill="#00f8"/>'
        '<rect width="9" height="9" fill="cornflowerblue"/>'
    )
    a, b, c, e = geoms(d)
    assert (a.fill, a.fill_alpha) == ("FF0000", 0.5)
    assert (b.fill, b.fill_alpha) == ("008000", 0.25)
    assert (c.fill, round(c.fill_alpha, 2)) == ("0000FF", 0.53)
    assert e.fill == "6495ED"


def test_linear_gradient_fill():
    d = draw(
        '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#ff0000"/><stop offset="1" stop-color="#0000ff"/>'
        '</linearGradient><linearGradient id="h" href="#g" x2="1" y2="0"/></defs>'
        '<rect width="100" height="50" fill="url(#g)"/>'
        '<rect width="100" height="50" fill="url(#h)"/>'
    )
    down, right = geoms(d)
    assert down.fill_grad.kind == "linear" and down.fill_grad.angle == 90
    assert [s[:2] for s in down.fill_grad.stops] == [(0, "FF0000"), (1, "0000FF")]
    assert right.fill_grad.angle == 0  # href で止まりを引き継ぐ
    root = slide_xml(d)
    lins = [e.get("ang") for e in root.iter(f"{A}lin")]
    assert lins == [str(90 * 60000), "0"]


def test_gradient_that_covers_part_of_the_shape_is_padded():
    d = draw(
        '<defs><linearGradient id="g" x1="25%" x2="75%">'
        '<stop offset="0" stop-color="#000"/><stop offset="1" stop-color="#fff"/>'
        '</linearGradient></defs><rect width="100" height="50" fill="url(#g)"/>'
    )
    [box] = geoms(d)
    assert [(round(p, 2), c) for p, c, _ in box.fill_grad.stops] == [
        (0, "000000"),
        (0.25, "000000"),
        (0.75, "FFFFFF"),
        (1, "FFFFFF"),
    ]


def test_radial_gradient_and_single_color_gradient():
    d = draw(
        '<defs><radialGradient id="r"><stop offset="0" stop-color="white"/>'
        '<stop offset="1" stop-color="navy"/></radialGradient>'
        '<linearGradient id="one"><stop offset="0" stop-color="teal"/></linearGradient>'
        '</defs><circle cx="50" cy="50" r="50" fill="url(#r)"/>'
        '<rect width="9" height="9" fill="url(#one)"/>'
    )
    circle, rect = geoms(d)
    assert circle.fill_grad.kind == "radial"
    assert circle.fill_grad.stops[-1][1] == "000080"
    assert rect.fill_grad is None and rect.fill == "008080"
    root = slide_xml(d)
    assert [e.get("path") for e in root.iter(f"{A}path") if e.get("path")] == ["circle"]


def test_drop_shadow_filter():
    d = draw(
        '<defs><filter id="s"><feDropShadow dx="0" dy="4" stdDeviation="6" '
        'flood-color="#000" flood-opacity="0.2"/></filter>'
        '<filter id="t"><feGaussianBlur in="SourceAlpha" stdDeviation="3"/>'
        '<feOffset dx="3" dy="3"/><feComponentTransfer><feFuncA type="linear" '
        'slope="0.5"/></feComponentTransfer><feMerge><feMergeNode/>'
        '<feMergeNode in="SourceGraphic"/></feMerge></filter></defs>'
        '<g filter="url(#s)"><rect width="9" height="9" fill="white"/></g>'
        '<rect width="9" height="9" filter="url(#t)"/>'
    )
    a, b = geoms(d)
    assert a.shadow == (0, 4, 12, "000000", 0.2)
    assert b.shadow == (3, 3, 6, "000000", 0.5)
    shadows = list(slide_xml(d).iter(f"{A}outerShdw"))
    assert [s.get("dir") for s in shadows] == [str(90 * 60000), str(45 * 60000)]


def test_line_caps_joins_and_dashes():
    d = draw(
        '<polyline points="0,0 50,50 100,0" fill="none" stroke="black" '
        'stroke-width="4" stroke-linecap="round" stroke-linejoin="round" '
        'stroke-dasharray="0 8"/>'
        '<line x2="100" stroke="black" stroke-width="2" stroke-dasharray="6"/>'
    )
    dots, dashes = geoms(d)
    assert (dots.cap, dots.join) == ("rnd", "round")
    assert dots.dash_pattern == [0, 2]
    assert dashes.dash_pattern == [3, 3]  # 奇数個は 2 回くり返す
    root = slide_xml(d)
    assert [e.get("cap") for e in root.iter(f"{A}ln")] == ["rnd", "flat"]
    assert len(list(root.iter(f"{A}round"))) == 1
    assert [(e.get("d"), e.get("sp")) for e in root.iter(f"{A}ds")][-1] == (
        "300000",
        "300000",
    )


@pytest.mark.parametrize(
    ("marker", "kind"),
    [
        ('<path d="M0,0 L10,5 L0,10 z"/>', "triangle"),
        ('<polyline points="0,0 10,5 0,10" fill="none" stroke="black"/>', "arrow"),
        ('<circle cx="5" cy="5" r="5"/>', "oval"),
        ('<path d="M0,5 L5,0 L10,5 L5,10 z"/>', "diamond"),
        ('<path d="M0,0 L10,5 L0,10 L3,5 z"/>', "stealth"),
    ],
)
def test_marker_shapes(marker: str, kind: str):
    d = draw(
        f'<defs><marker id="m" markerWidth="4" markerHeight="4">{marker}</marker></defs>'
        '<line x2="100" stroke="black" stroke-width="2" marker-end="url(#m)"/>'
    )
    [line] = geoms(d)
    assert (line.tail, line.tail_type) == ("med", kind)


def test_marker_mid_dots_on_a_polyline():
    d = draw(
        '<defs><marker id="dot" markerWidth="3" markerHeight="3">'
        '<circle cx="5" cy="5" r="5"/></marker></defs>'
        '<polyline points="0,0 50,50 100,0 150,50" fill="none" stroke="#123456" '
        'stroke-width="2" marker-mid="url(#dot)"/>'
    )
    dots = geoms(d, "ellipse")
    assert [(g.x + 3, g.y + 3, g.fill) for g in dots] == [
        (50, 50, "123456"),
        (100, 0, "123456"),
    ]


def test_connector_glued_to_circle():
    d = draw(
        '<circle cx="100" cy="100" r="50"/><rect x="300" y="75" width="100" height="50"/>'
        '<line x1="150" y1="100" x2="300" y2="100" stroke="black"/>'
    )
    [line] = geoms(d, "line")
    assert line.glue_start[1] == 6  # 楕円の右の接続点
    assert line.glue_end[1] == 1  # 四角の左の接続点


# ---- 文字 ----


def test_text_decorations_spacing_and_fonts():
    d = draw(
        '<text x="10" y="50" font-size="20" letter-spacing="2" '
        'text-decoration="underline">下線<tspan text-decoration="line-through">'
        'けし</tspan><tspan font-family="Consolas, monospace">code</tspan>'
        '<tspan font-family="serif">明朝</tspan></text>'
    )
    [text] = texts(d)
    a, b, c, e = text.paras[0].runs
    assert a.underline and a.spacing == 2
    assert b.strike
    assert c.font == "Consolas"
    assert (e.font, e.ea_font) == ("Times New Roman", "Yu Mincho")
    root = slide_xml(d)
    rprs = list(root.iter(f"{A}rPr"))
    assert rprs[0].get("spc") == "150" and rprs[0].get("u") == "sng"
    assert [e.get("typeface") for e in rprs[2].iter(f"{A}latin")] == ["Consolas"]
    assert [e.get("typeface") for e in rprs[3].iter(f"{A}ea")] == ["Yu Mincho"]


def test_vertical_text():
    d = draw('<text x="500" y="20" font-size="20" writing-mode="tb">縦書き</text>')
    [text] = texts(d)
    assert text.vert
    assert (text.x + text.w / 2, text.y) == pytest.approx((500, 20))
    assert text.h >= 60
    [body] = slide_xml(d).iter(f"{A}bodyPr")
    assert body.get("vert") == "eaVert"


def test_text_in_circle_and_polygon():
    d = draw(
        '<circle cx="100" cy="100" r="60" fill="#eee"/>'
        '<text x="100" y="109" font-size="26" text-anchor="middle">計画</text>'
        '<polygon points="400,20 520,100 400,180 280,100" fill="#eee"/>'
        '<text x="400" y="108" font-size="24" text-anchor="middle">判断</text>'
    )
    circle, diamond = geoms(d)
    assert texts(d) == []
    assert ep.plain_text(circle.paras[0].runs) == "計画"
    assert ep.plain_text(diamond.paras[0].runs) == "判断"
    # 楕円の文字の枠 (PowerPoint が内側に取る) の分を引いた位置
    pre = 120 * (1 - 0.5**0.5) / 2
    assert circle.inset_t == pytest.approx(109 - ep.SVG_TEXT_BASELINE * 26 - 40 - pre)


def test_tspan_continues_on_the_same_line_and_on_new_lines():
    d = draw(
        '<text x="100" y="100" font-size="20"><tspan font-weight="bold">4月</tspan>'
        '<tspan x="100" dy="1.2em" font-size="16">企画</tspan></text>'
    )
    first, second = texts(d)
    assert ep.plain_text(first.paras[0].runs) == "4月" and first.paras[0].runs[0].bold
    assert ep.plain_text(second.paras[0].runs) == "企画"
    assert second.paras[0].size == 16
    assert second.x == pytest.approx(100)


# ---- 画像 ----


def test_embedded_and_linked_images(tmp_path: Path):
    import base64

    (tmp_path / "logo.png").write_bytes(base64.b64decode(PNG.split(",")[1]))
    d = draw(
        f'<image x="10" y="10" width="40" height="40" href="{PNG}" opacity="0.5"/>'
        '<image x="100" y="10" width="80" height="40" xlink:href="logo.png"/>',
        base=tmp_path,
    )
    a, b = [i for i in d.items if isinstance(i, ep.Picture)]
    assert (a.x, a.y, a.w, a.h, a.alpha) == (10, 10, 40, 40, 0.5)
    # 縦横比を保って真ん中に置く (preserveAspectRatio の既定)
    assert (b.x, b.y, b.w, b.h) == (120, 10, 40, 40)
    package = ep.build_package([ep.PageShapes("FFFFFF", [d])], "t")
    media = [n for n in package.parts if n.startswith("ppt/media/")]
    assert len(media) == 1  # 同じ中身の画像は 1 つ
    root = ElementTree.fromstring(package.parts["ppt/slides/slide1.xml"])
    [group] = root.iter(f"{P}grpSp")
    assert len(list(group.iter(f"{P}pic"))) == 2
    assert len(list(group.iter(f"{A}alphaModFix"))) == 1


def test_pptx_with_example_figures(tmp_path: Path):
    """見本の図を貼ったスライドを PPTX にすると、警告なしに図形になる"""
    md = tmp_path / "s.md"
    slides = []
    for path in EXAMPLES[:4]:
        (tmp_path / path.name).write_bytes(path.read_bytes())
        slides.append(f"<!-- _class: image -->\n\n## {path.stem}\n\n![]({path.name})\n")
    md.write_text("---\nmarp: true\n---\n\n" + "\n---\n\n".join(slides), "utf-8")
    assert ep.convert(md, tmp_path / "s.pptx") == []
    with zipfile.ZipFile(tmp_path / "s.pptx") as zf:
        for n in range(1, 5):
            xml = zf.read(f"ppt/slides/slide{n}.xml").decode()
            assert "svgBlip" not in xml and "<p:grpSp>" in xml


# ---- ランダムに組み合わせた SVG で見つけた崩れ ----


def test_shapes_crossing_the_frame_are_cut_like_the_browser():
    d = draw(
        '<rect x="900" y="300" width="200" height="200"/>'
        '<rect x="500" y="300" width="100" height="40" transform="rotate(30 550 320)"/>'
        '<rect x="2000" y="0" width="10" height="10"/>'
    )
    rect, rotated = geoms(d)  # 枠の外にすっかり出た図形は除く
    assert (rect.x, rect.y, rect.w, rect.h) == (900, 300, 100, 100)
    assert rotated.rot == pytest.approx(30)  # 枠の中の図形はそのまま


def test_label_is_not_moved_under_a_shape_drawn_between():
    """後ろの円の文字にすると、間に描いた四角の下に隠れるので、文字のままにする"""
    d = draw(
        '<ellipse cx="200" cy="200" rx="150" ry="80" fill="#eee"/>'
        '<rect x="150" y="150" width="120" height="100" fill="#123"/>'
        '<text x="210" y="205" font-size="20" text-anchor="middle">確認</text>'
    )
    ellipse, rect = geoms(d)
    assert ellipse.paras == [] and rect.paras  # 上の四角の文字になる


def test_text_in_a_skewed_group_stays_upright():
    d = draw(
        '<g transform="skewX(20)"><text x="100" y="100" font-size="20">名前</text></g>'
    )
    [text] = texts(d)
    assert text.rot == 0


def test_random_svgs_convert_without_errors():
    """tools/svg_fuzz.py の SVG は、どれも図形のグループになる (落ちない)"""
    spec = importlib.util.spec_from_file_location(
        "svg_fuzz", KIT / "tools" / "svg_fuzz.py"
    )
    assert spec and spec.loader
    fuzz = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fuzz)
    for seed in range(1, 301):
        data = fuzz.generate(seed).encode()
        d = ep.svg_drawing(data, 0, 0, 800, 450)
        slide_xml(d)
        # 回していない四角は、図の枠 (800x450) の中に切ってある (曲線の図形は切れない)
        for g in geoms(d, "rect"):
            if not g.rot:
                assert -0.5 <= g.x and g.x + g.w <= 800.5, (seed, g)
                assert -0.5 <= g.y and g.y + g.h <= 450.5, (seed, g)
