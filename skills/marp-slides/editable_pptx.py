"""Marp のスライド (kit-slides テーマ) を、PowerPoint で編集できる PPTX にする

使い方:
    python editable_pptx.py slides.md               # slides.pptx を作る
    python editable_pptx.py slides.md -o out.pptx

ふつうは build.py の --pptx から使う。標準ライブラリだけで動き、Marp CLI・
ブラウザ・LibreOffice は使わない。

- 対象は SKILL.md の書き方に沿った Markdown (表紙、ヘッダー/フッター、本文のレイアウト
  cols / image-right / image-left / table / image / center、見出し・段落・箇条書き・
  番号付きリスト・表・画像・太字・斜体・コード・リンク)
- 文字は PowerPoint の段落と箇条書き、表は PowerPoint の表、画像・線・ロゴは個別の
  図形になるので、そのまま PowerPoint で編集できる
- 位置と大きさは theme.css (と Marp の default テーマ) の寸法を、そのまま
  1px = 1/96 インチで写す。行の高さは「固定値」で指定し、箱の内側の余白は 0 にする。
  折り返しの位置だけは文字の幅を見積もって計算するので、ブラウザと 1 文字程度ずれることがある
- 本文の SVG の図 (SKILL.md の書き方のもの) は、PowerPoint の図形・矢印・テキスト・画像のグループに
  置き換える。置き換えられない SVG と仮の画像は SVG のまま埋め込む (PowerPoint 2016 以降で表示
  できる)。PNG / JPEG / GIF も使える
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import math
import re
import struct
import sys
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from xml.etree import ElementTree

# ---- テーマの寸法 (theme.css と Marp の default テーマ。単位は px、スライドは 1280x720) ----

SLIDE_W = 1280
SLIDE_H = 720
EMU_PER_PX = 9525  # 1px = 1/96 インチ = 9525 EMU
HEADER_H = 68  # --kit-header-h
FOOTER_H = 52  # --kit-footer-h
LINE_W = 2  # --kit-line-w (ヘッダー・フッターの線の太さ)
LINE_INSET = 24  # --kit-line-inset (線の左右の端からの距離)
BODY_GAP_TOP = 20  # --kit-body-gap-top
BODY_GAP_BOTTOM = 16  # --kit-body-gap-bottom
SIDE = 56  # --kit-side
BODY_TOP = HEADER_H + BODY_GAP_TOP
BODY_BOTTOM = SLIDE_H - (FOOTER_H + BODY_GAP_BOTTOM)
BODY_LEFT = SIDE
BODY_W = SLIDE_W - 2 * SIDE
# section.image の本文: 上下は線との間を狭くし (--kit-image-gap)、左右は線の端まで広げる
IMAGE_GAP_Y = 8  # --kit-image-gap
IMAGE_BODY_LEFT = LINE_INSET
IMAGE_BODY_W = SLIDE_W - 2 * LINE_INSET
IMAGE_BODY_TOP = HEADER_H + IMAGE_GAP_Y
IMAGE_BODY_BOTTOM = SLIDE_H - (FOOTER_H + IMAGE_GAP_Y)
COLS_GAP = 64  # section.cols の column-gap
IMAGE_W = SLIDE_W * 0.46  # section.image-right / image-left の --kit-image-w
IMAGE_GAP = 32  # 画像とテキストの間
# 本文が上下に入りきらないときは、入るまで文字 (と図や表) を小さくする。
# 元の大きさに対する割合の下限と刻み。それでも入らなければ下限の大きさで上から詰める
MIN_FIT = 0.5
FIT_STEP = 0.01
# 倍率を決めるときは、幅を少し狭く見積もる (実際のフォントで折り返しが 1 行増えても入るように)
FIT_WIDTH = 0.97
COVER_SIDE = 96  # section.cover の左右の余白
COVER_TITLE_H = SLIDE_H / 2  # 表紙のタイトル (h1) の高さ (下端が中央の線)
COVER_TITLE_PAD = 28
COVER_LINE = 3
LOGO_H = 34  # footer img の高さ
PAGE_NUMBER_SIZE = 24  # ページ番号 (section::after) の文字の大きさ

ACCENT = "1F4E8C"  # --kit-accent
LINE = "B3B3B3"  # --kit-line (ヘッダー・フッターの線)
TEXT = "222222"  # --kit-text
MUTED = "666666"  # --kit-muted
WHITE = "FFFFFF"
QUOTE_COLOR = "59636E"
BORDER = "D1D9E0"  # 表の罫線、引用の線、コードの枠
ZEBRA = "F6F8FA"  # 表の偶数行、コードの背景
CODE_TEXT = "1F2328"
INLINE_CODE_BG = "EEEFF1"  # rgba(129, 139, 152, 0.12) を白の上に重ねた色

LATIN_FONT = "Segoe UI"  # 半角英数 (theme.css の --kit-font)
EA_FONT = "Meiryo"  # 全角 (日本語)
MONO_FONT = "Consolas"
BULLET_FONT = "Arial"

ACCEPTED_IMAGES = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
}

# ---- Markdown の中身 ----


@dataclass
class Run:
    """同じ書式の文字のまとまり。text が "\\n" のものは改行"""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strike: bool = False
    link: str | None = None
    color: str | None = None  # 文字の色 (<span class="red"> など)。None なら段落の色
    underline: bool = False
    font: str | None = None  # 英数の字体 (SVG の図の font-family)。None なら既定
    ea_font: str | None = None  # 日本語の字体。None なら既定
    spacing: float = 0.0  # 字間 (px、SVG の図の letter-spacing)


@dataclass
class Heading:
    level: int
    runs: list[Run]


@dataclass
class Paragraph:
    runs: list[Run]


@dataclass
class Image:
    src: str
    alt: str = ""


@dataclass
class ListItem:
    runs: list[Run]
    children: list[ListBlock] = field(default_factory=list)


@dataclass
class ListBlock:
    ordered: bool
    start: int = 1
    items: list[ListItem] = field(default_factory=list)


@dataclass
class Table:
    header: list[list[Run]]
    rows: list[list[list[Run]]]
    aligns: list[str | None]


@dataclass
class Quote:
    runs: list[Run]


@dataclass
class Code:
    text: str


Block = Heading | Paragraph | Image | ListBlock | Table | Quote | Code


@dataclass
class Slide:
    blocks: list[Block]
    cls: str = ""
    paginate: bool = False
    footer: str = ""
    backgrounds: list[Image] = field(default_factory=list)


# ---- Markdown を読む ----

FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])(\s+|$)(.*)$")
QUOTE_RE = re.compile(r"^\s{0,3}>\s?(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)
DIRECTIVE_RE = re.compile(r"^\s*(_?)([A-Za-z]+)\s*:\s*(.*?)\s*$")
IMAGE_ONLY_RE = re.compile(
    r"^\s*!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)\s*$"
)
BG_IMAGE_RE = re.compile(
    r"!\[(bg(?:\s[^\]]*)?)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)"
)
LOCAL_DIRECTIVES = {"class", "paginate", "footer", "header"}


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    """先頭の YAML (--- で囲んだ部分) を、キーと値の辞書と残りの本文に分ける"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for end in range(1, len(lines)):
        if lines[end].strip() in ("---", "..."):
            meta = {}
            for line in lines[1:end]:
                m = DIRECTIVE_RE.match(line)
                if m and not m.group(1):
                    meta[m.group(2)] = unquote(m.group(3))
            return meta, "\n".join(lines[end + 1 :])
    return {}, text


def unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def slide_ranges(lines: list[str], start: int = 0) -> list[tuple[int, int]]:
    """lines[start:] を --- だけの行でスライドに分け、各スライドの行の範囲を返す
    (コードブロックの中の --- は区切りにしない)"""
    ranges: list[tuple[int, int]] = []
    first = start
    fence = ""
    for i in range(start, len(lines)):
        line = lines[i]
        m = FENCE_RE.match(line)
        if m:
            if not fence:
                fence = m.group(1)[0] * 3
            elif line.strip().startswith(fence):
                fence = ""
        if not fence and line.strip() == "---":
            ranges.append((first, i))
            first = i + 1
    ranges.append((first, len(lines)))
    # 本文の先頭が --- のとき (フロントマターの直後) にできる空のスライドは除く
    if len(ranges) > 1 and not "".join(lines[ranges[0][0] : ranges[0][1]]).strip():
        ranges = ranges[1:]
    return ranges


def split_slides(body: str) -> list[str]:
    """--- だけの行でスライドに分ける (コードブロックの中は除く)"""
    lines = body.splitlines()
    return ["\n".join(lines[a:b]) for a, b in slide_ranges(lines)]


def front_matter_end(lines: list[str]) -> int:
    """フロントマターの次の行の番号 (フロントマターが無ければ 0)"""
    if not lines or lines[0].strip() != "---":
        return 0
    for end in range(1, len(lines)):
        if lines[end].strip() in ("---", "..."):
            return end + 1
    return 0


def parse_directives(comment: str) -> dict[str, tuple[str, bool]] | None:
    """HTML コメントがディレクティブなら {名前: (値, そのスライドだけか)}、違えば None"""
    found: dict[str, tuple[str, bool]] = {}
    for line in comment.strip().splitlines():
        if not line.strip():
            continue
        m = DIRECTIVE_RE.match(line)
        if not m:
            return None
        found[m.group(2)] = (unquote(m.group(3)), bool(m.group(1)))
    return found or None


def to_bool(value: str) -> bool:
    return value.strip().lower() in ("true", "yes", "on", "1")


def parse_markdown(text: str) -> list[Slide]:
    """Marp の Markdown をスライドの一覧にする"""
    meta, body = split_front_matter(text.replace("\r\n", "\n"))
    state = {key: meta[key] for key in LOCAL_DIRECTIVES if key in meta}
    slides = []
    for chunk in split_slides(body):
        local: dict[str, str] = {}
        for m in COMMENT_RE.finditer(chunk):
            for key, (value, only_here) in (parse_directives(m.group(1)) or {}).items():
                if key not in LOCAL_DIRECTIVES:
                    continue
                if only_here:
                    local[key] = value
                else:
                    state[key] = value
        chunk = COMMENT_RE.sub("", chunk)
        settings = {**state, **local}
        backgrounds: list[Image] = []

        def take_bg(m: re.Match[str]) -> str:
            backgrounds.append(Image(m.group(2), m.group(1)))
            return ""

        chunk = BG_IMAGE_RE.sub(take_bg, chunk)
        slides.append(
            Slide(
                blocks=parse_blocks(chunk.split("\n")),
                cls=settings.get("class", "").strip(),
                paginate=to_bool(settings.get("paginate", "false")),
                footer=settings.get("footer", ""),
                backgrounds=backgrounds,
            )
        )
    return slides


def is_block_start(line: str) -> bool:
    return bool(
        HEADING_RE.match(line)
        or FENCE_RE.match(line)
        or QUOTE_RE.match(line)
        or LIST_RE.match(line)
    )


def parse_blocks(lines: list[str]) -> list[Block]:
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if m := FENCE_RE.match(line):
            fence = m.group(1)
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                code.append(lines[i])
                i += 1
            blocks.append(Code("\n".join(code)))
            i += 1
            continue
        if m := HEADING_RE.match(line):
            blocks.append(Heading(len(m.group(1)), parse_inline(m.group(2))))
            i += 1
            continue
        if "|" in line and i + 1 < len(lines) and TABLE_SEP_RE.match(lines[i + 1]):
            i = parse_table(lines, i, blocks)
            continue
        if QUOTE_RE.match(line):
            quoted = []
            while i < len(lines) and lines[i].strip():
                m = QUOTE_RE.match(lines[i])
                quoted.append(m.group(1) if m else lines[i])
                i += 1
            blocks.append(Quote(parse_inline("\n".join(q for q in quoted))))
            continue
        if LIST_RE.match(line):
            i = parse_list(lines, i, blocks)
            continue
        para = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not is_block_start(lines[i]):
            para.append(lines[i].strip())
            i += 1
        text = "\n".join(para)
        if m := IMAGE_ONLY_RE.match(text):
            blocks.append(Image(m.group(2), m.group(1)))
        elif text.strip():
            blocks.append(Paragraph(parse_inline(text)))
    return blocks


def split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.strip().replace("\\|", "|") for c in cells]


def parse_table(lines: list[str], i: int, blocks: list[Block]) -> int:
    header = split_row(lines[i])
    aligns: list[str | None] = []
    for cell in split_row(lines[i + 1]):
        left, right = cell.startswith(":"), cell.endswith(":")
        aligns.append(
            "ctr" if left and right else "r" if right else "l" if left else None
        )
    i += 2
    rows = []
    while i < len(lines) and lines[i].strip() and "|" in lines[i]:
        rows.append(split_row(lines[i]))
        i += 1
    n = len(header)
    aligns = (aligns + [None] * n)[:n]
    blocks.append(
        Table(
            [parse_inline(c) for c in header],
            [[parse_inline(c) for c in (row + [""] * n)[:n]] for row in rows],
            aligns,
        )
    )
    return i


def parse_list(lines: list[str], i: int, blocks: list[Block]) -> int:
    """箇条書き・番号付きリスト (入れ子あり) を読む"""
    # stack: (リスト, 記号の桁, 中身の桁)
    stack: list[tuple[ListBlock, int, int]] = []
    root: ListBlock | None = None
    texts: dict[int, list[str]] = {}  # id(item) -> 行
    items: list[ListItem] = []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            # 空行の次も (字下げした) リストの続きなら続ける
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and (
                LIST_RE.match(lines[j]) or lines[j].startswith((" " * 2, "\t"))
            ):
                if LIST_RE.match(lines[j]) and not lines[j][0].isspace():
                    m = LIST_RE.match(lines[j])
                    assert m
                    if root and (m.group(2)[0].isdigit()) != root.ordered:
                        break
                i = j
                continue
            break
        m = LIST_RE.match(line)
        if m:
            indent = len(m.group(1).expandtabs(4))
            marker = m.group(2)
            ordered = marker[0].isdigit()
            content_col = indent + len(marker) + max(1, len(m.group(3)))
            while stack and indent < stack[-1][1]:
                stack.pop()
            if stack and indent >= stack[-1][2] and stack[-1][0].items:
                parent = stack[-1][0].items[-1]
                child = ListBlock(ordered, int(marker[:-1]) if ordered else 1)
                parent.children.append(child)
                stack.append((child, indent, content_col))
            elif not stack:
                if root is not None:
                    break
                root = ListBlock(ordered, int(marker[:-1]) if ordered else 1)
                stack.append((root, indent, content_col))
            elif stack[-1][0].ordered != ordered and len(stack) == 1:
                break  # 種類の違うリストは別のリスト
            item = ListItem([])
            stack[-1][0].items.append(item)
            items.append(item)
            texts[id(item)] = [m.group(4).strip()]
        else:
            if not items or is_block_start(line) and not line[0].isspace():
                break
            texts[id(items[-1])].append(line.strip())
        i += 1
    for item in items:
        item.runs = parse_inline("\n".join(t for t in texts[id(item)] if t))
    if root:
        blocks.append(root)
    return i


INLINE_RE = re.compile(
    r"(?P<esc>\\(?P<escch>[!-/:-@\[-`{-~]))"
    r"|(?P<code>(?P<ticks>`+)(?P<codetext>.+?)(?P=ticks))"
    r"|(?P<img>!\[(?P<imgalt>[^\]]*)\]\([^)]*\))"
    r"|(?P<link>\[(?P<linktext>[^\]]+)\]\(\s*<?(?P<href>[^)\s>]*)>?(?:\s+\"[^\"]*\")?\s*\))"
    r"|(?P<autolink><(?P<auto>https?://[^>\s]+)>)"
    r"|(?P<bold>\*\*(?P<boldtext>.+?)\*\*|__(?P<boldtext2>.+?)__)"
    r"|(?P<strike>~~(?P<striketext>.+?)~~)"
    r"|(?P<em>\*(?P<emtext>[^*\s](?:.*?[^*\s])?)\*"
    r"|(?<![0-9A-Za-z])_(?P<emtext2>[^_\s](?:.*?[^_\s])?)_(?![0-9A-Za-z]))"
    r"|(?P<span><span(?P<spanattrs>(?:\s[^>]*)?)>(?P<spantext>.*?)</span\s*>)"
    r"|(?P<htag><(?P<htagname>b|strong|i|em|u|s|del)>(?P<htagtext>.*?)</(?P=htagname)\s*>)"
    r"|(?P<br><br\s*/?>)"
    r"|(?P<tag></?[A-Za-z][^>]*>)"
    r"|(?P<nl>[ \t]*\n[ \t]*)",
    re.S,
)


# 文字の色分け (<span class="red">) の色。theme.css の --kit-red などと同じ
SPAN_COLORS = {
    "red": "D32F2F",
    "blue": "1F4E8C",
    "green": "2E7D32",
    "orange": "E65100",
    "gray": "757575",
    "grey": "757575",
}
# style="color: ..." で使える色の名前 (よく使うものだけ)
NAMED_COLORS = {
    **SPAN_COLORS,
    "black": "000000",
    "white": "FFFFFF",
    "purple": "800080",
    "yellow": "FFFF00",
    "navy": "000080",
    "darkred": "8B0000",
}
CLASS_ATTR_RE = re.compile(r"""\bclass\s*=\s*["']([^"']*)["']""", re.I)
STYLE_COLOR_RE = re.compile(r"""(?:^|[;"'\s])color\s*:\s*([^;"']+)""", re.I)


def parse_color(value: str) -> str | None:
    """CSS の色 (#rgb・#rrggbb・rgb(r, g, b)・名前) を RRGGBB にする"""
    value = value.strip().lower()
    if m := re.fullmatch(r"#([0-9a-f]{3})", value):
        return "".join(c * 2 for c in m.group(1)).upper()
    if m := re.fullmatch(r"#([0-9a-f]{6})", value):
        return m.group(1).upper()
    if m := re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)[^)]*\)", value):
        return "".join(f"{min(int(v), 255):02X}" for v in m.groups())
    return NAMED_COLORS.get(value)


def span_color(attrs: str) -> str | None:
    """<span> の属性から文字の色を取り出す (style の color が class より優先)"""
    if m := STYLE_COLOR_RE.search(attrs):
        color = parse_color(m.group(1))
        if color:
            return color
    if m := CLASS_ATTR_RE.search(attrs):
        for name in m.group(1).split():
            if name.lower() in SPAN_COLORS:
                return SPAN_COLORS[name.lower()]
    return None


def delimiter_of(g: dict[str, str | None]) -> str | None:
    """強調・太字・取り消し線の記号 (* ** ~~)。_ は前後が英数字かを正規表現で見ている"""
    if g["bold"] and g["boldtext"] is not None:
        return "**"
    if g["strike"]:
        return "~~"
    if g["em"] and g["emtext"] is not None:
        return "*"
    return None


def is_punct(ch: str) -> bool:
    """CommonMark (markdown-it) の「句読点・記号」(ASCII の記号と Unicode の P・S)"""
    return (
        ch.isascii()
        and not ch.isalnum()
        and not ch.isspace()
        or (unicodedata.category(ch)[0] in "PS")
    )


def delimiters_flank(text: str, start: int, end: int, n: int) -> bool:
    """開く記号 (start から n 文字) と閉じる記号 (end の手前 n 文字) が、CommonMark の
    left-flanking / right-flanking の決まりを満たすか (満たさないと強調にならない)"""
    before = text[start - 1] if start > 0 else " "
    after_open = text[start + n] if start + n < len(text) else " "
    before_close = text[end - n - 1] if end - n - 1 >= 0 else " "
    after = text[end] if end < len(text) else " "
    left = not after_open.isspace() and (
        not is_punct(after_open) or before.isspace() or is_punct(before)
    )
    right = not before_close.isspace() and (
        not is_punct(before_close) or after.isspace() or is_punct(after)
    )
    return left and right


def parse_inline(text: str, base: Run | None = None) -> list[Run]:
    """行の中の書式 (太字・斜体・コード・リンク・色・改行) を Run の並びにする"""
    base = base or Run("")
    runs: list[Run] = []

    def add(s: str, code: bool = False, link: str | None = None) -> None:
        if s:
            runs.append(
                replace(base, text=s, code=base.code or code, link=link or base.link)
            )

    def nested(s: str, sub: Run) -> None:
        runs.extend(parse_inline(s, sub))

    pos = 0
    search_from = 0
    while m := INLINE_RE.search(text, search_from):
        g = m.groupdict()
        delim = delimiter_of(g)
        if delim and not delimiters_flank(text, m.start(), m.end(), len(delim)):
            # Marp (markdown-it) と同じく、前後の文字によっては * ** ~~ を強調に
            # しない (例: 日本語の直後の **<span>...</span>**)。開く記号を文字のまま
            # 残し、その次から探し直す (記号の連なりは 1 つとして扱う)
            search_from = m.start() + len(delim)
            while search_from < len(text) and text[search_from] == delim[0]:
                search_from += 1
            continue
        add(unescape(text[pos : m.start()]))
        pos = search_from = m.end()
        if g["esc"]:
            add(g["escch"])
        elif g["code"]:
            add(g["codetext"].strip() or g["codetext"], code=True)
        elif g["img"]:
            add(g["imgalt"])
        elif g["link"]:
            nested(g["linktext"], replace(base, link=g["href"]))
        elif g["autolink"]:
            add(g["auto"], link=g["auto"])
        elif g["bold"]:
            nested(g["boldtext"] or g["boldtext2"] or "", replace(base, bold=True))
        elif g["strike"]:
            nested(g["striketext"], replace(base, strike=True))
        elif g["em"]:
            nested(g["emtext"] or g["emtext2"] or "", replace(base, italic=True))
        elif g["span"]:
            color = span_color(g["spanattrs"] or "") or base.color
            nested(g["spantext"], replace(base, color=color))
        elif g["htag"]:
            tag = g["htagname"].lower()
            sub = {
                "b": replace(base, bold=True),
                "strong": replace(base, bold=True),
                "i": replace(base, italic=True),
                "em": replace(base, italic=True),
                "u": replace(base, underline=True),
            }.get(tag, replace(base, strike=True))
            nested(g["htagtext"], sub)
        elif g["br"] or g["nl"]:
            runs.append(Run("\n"))
        # そのほかの HTML タグ (g["tag"]) は表示しない (Marp も HTML として扱う)
    add(unescape(text[pos:]))
    return runs


def plain_text(runs: list[Run]) -> str:
    return "".join(r.text for r in runs)


# ---- 文字の幅の見積もり (折り返しと表の列幅に使う) ----

# Segoe UI の半角文字の幅 (1em に対する割合)
LATIN_WIDTHS: dict[str, float] = {" ": 0.274}
for _chars, _width in [
    ("0123456789", 0.559),
    ("il|!.,:;'", 0.245),
    ("jI", 0.27),
    ("frt()[]{}", 0.34),
    ('`"', 0.38),
    ("szJ-/\\*", 0.42),
    ("ckvxyLT?_", 0.48),
    ("abdeghnopquFEZ", 0.54),
    ("SPKRXYBC^~", 0.58),
    ("VAG$#+<>=", 0.64),
    ("DHNOQU", 0.74),
    ("w&%", 0.76),
    ("mM", 0.86),
    ("W@", 0.95),
]:
    for _ch in _chars:
        LATIN_WIDTHS[_ch] = _width

# 行頭に来ない文字 (前の文字とつなげる) と、行末に来ない文字 (次の文字とつなげる)
NO_LINE_START = set(
    "、。，．・：；？！ー）」』】〕〉》｝］’”ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ々〜…‥,.:;!?)]}%"
)
NO_LINE_END = set("（「『【〔〈《｛［‘“([{")


# 文字の幅は見積もりなので、幅を文字に合わせるとき (表の列・center の箇条書き) は少し広げる。
# 狭すぎると PowerPoint で 1 文字だけ次の行に送られてしまうため
WIDTH_SLACK = 1.06


def char_em(ch: str) -> float:
    if ch in LATIN_WIDTHS:
        return LATIN_WIDTHS[ch]
    if ch.isascii():
        return 0.5
    kind = unicodedata.east_asian_width(ch)
    if kind in ("W", "F"):
        return 1.0
    if kind == "H":
        return 0.5
    return 0.6


def is_wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def run_char_width(ch: str, run: Run, size: float) -> float:
    if run.code:
        return 0.55 * size * 0.85
    if run.font == MONO_FONT and not is_wide(ch):
        return 0.55 * size
    width = char_em(ch) * size
    if run.bold and not is_wide(ch):
        width *= 1.06
    return width


def text_units(runs: list[Run], size: float) -> list[tuple[str, float]]:
    """折り返しの単位 ("br" / "space" / "word", 幅) の並びにする

    日本語は 1 文字ずつ (行頭・行末の禁則はつなげる)、英数字は単語ごと。
    """
    units: list[list] = []  # [kind, width, 最後の文字]
    for run in runs:
        if run.text == "\n":
            units.append(["br", 0.0, ""])
            continue
        if run.code:
            units.append(["word", 0.4 * size * 0.85 * 2, ""])  # 左右の余白
        for ch in run.text:
            w = run_char_width(ch, run, size)
            last = units[-1] if units else None
            if ch == " " or ch == "\t":
                units.append(["space", w, " "])
            elif ch in NO_LINE_START and last and last[0] == "word":
                last[1] += w
                last[2] = ch
            elif last and last[0] == "word" and last[2] in NO_LINE_END:
                last[1] += w
                last[2] = ch
            elif is_wide(ch):
                units.append(["word", w, ch])
            elif last and last[0] == "word" and last[2] and not is_wide(last[2]):
                last[1] += w
                last[2] = ch
            else:
                units.append(["word", w, ch])
    return [(u[0], u[1]) for u in units]


def count_lines(runs: list[Run], size: float, width: float) -> int:
    """幅 width に収めたときの行数"""
    lines, x = 1, 0.0
    pending_space = 0.0
    for kind, w in text_units(runs, size):
        if kind == "br":
            lines, x, pending_space = lines + 1, 0.0, 0.0
        elif kind == "space":
            pending_space += w
        else:
            if x > 0 and x + pending_space + w > width + 0.5:
                lines += 1
                x = 0.0
            else:
                x += pending_space
            pending_space = 0.0
            while w > width and x == 0 and width > 0:
                lines += 1
                w -= width
            x += w
    return lines


def max_content_width(runs: list[Run], size: float) -> float:
    widths, x = [0.0], 0.0
    for kind, w in text_units(runs, size):
        if kind == "br":
            widths.append(x)
            x = 0.0
        else:
            x += w
    widths.append(x)
    return max(widths)


def min_content_width(runs: list[Run], size: float) -> float:
    return max((w for kind, w in text_units(runs, size) if kind == "word"), default=0.0)


# ---- PowerPoint の図形 (位置と大きさは px) ----


@dataclass
class Para:
    runs: list[Run]
    size: float  # 文字の大きさ (px)
    line: float  # 行の高さ (px)
    color: str = TEXT
    bold: bool = False
    italic: bool = False
    align: str = "l"
    space_before: float = 0.0
    space_after: float = 0.0
    mar_l: float = 0.0
    indent: float = 0.0
    bullet: str | None = None  # 記号 ("•" など)
    bullet_font: str = BULLET_FONT
    autonum: str | None = None  # 番号の種類 ("arabicPeriod" など)
    start: int = 1
    field_slidenum: bool = False  # 先頭の run をスライド番号にする
    level: int = 0  # 箇条書きの深さ (番号を入れ子の後ろでも続けるのに使う)


@dataclass
class TextBox:
    x: float
    y: float
    w: float
    h: float
    paras: list[Para]
    anchor: str = "t"
    inset_t: float = 0.0
    inset_b: float = 0.0
    inset_l: float = 0.0
    inset_r: float = 0.0
    fill: str | None = None
    border: str | None = None
    name: str = "テキスト"
    wrap: bool = True  # False なら折り返さない (SVG の図の文字)
    rot: float = 0.0  # 回転 (度、時計回り。SVG の図の文字)
    vert: bool = False  # 縦書き (SVG の図の文字)


@dataclass
class Picture:
    x: float
    y: float
    w: float
    h: float
    path: Path
    alt: str = ""
    crop: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # 左上右下 (割合)
    name: str = "図"
    data: bytes | None = None  # 中身 (SVG の図の中の画像)。None なら path を読む
    rot: float = 0.0  # 回転 (度、時計回り)
    alpha: float = 1.0  # 不透明度


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float
    color: str
    name: str = "線"


@dataclass
class Cell:
    paras: list[Para]
    fill: str | None
    pad_x: float
    pad_y: float


@dataclass
class TableShape:
    x: float
    y: float
    col_widths: list[float]
    row_heights: list[float]
    rows: list[list[Cell]]
    name: str = "表"


@dataclass
class Geom:
    """SVG の図の 1 つの図形 (四角・円・線・自由な形)。位置はスライドの px

    kind は "rect" / "roundRect" / "ellipse" / "line" (直線のコネクタ) / "path" (フリーフォーム)。
    path の点は (x, y) からの相対位置で、命令は "M" "L" "C" "Q" "Z"。
    """

    kind: str
    x: float
    y: float
    w: float
    h: float
    fill: str | None = None
    stroke: str | None = None
    stroke_w: float = 1.0
    dash: bool = False
    dash_pattern: list[float] = field(
        default_factory=list
    )  # 線と間の長さ (線の太さの倍)
    cap: str = "flat"  # 線の端 ("flat" / "rnd" / "sq")
    join: str = "miter"  # 線の角 ("miter" / "round" / "bevel")
    fill_alpha: float = 1.0
    stroke_alpha: float = 1.0
    radius: float = 0.0  # roundRect の角の丸み (px)
    path: list[tuple[str, list[tuple[float, float]]]] = field(default_factory=list)
    flip_h: bool = False  # line: 右から左へ引く線
    flip_v: bool = False  # line: 下から上へ引く線
    head: str | None = None  # 始点の矢印の大きさ ("sm" / "med" / "lg")
    tail: str | None = None  # 終点の矢印の大きさ
    head_type: str = "triangle"  # 始点の矢印の形 ("triangle" / "arrow" / "oval" など)
    tail_type: str = "triangle"
    rot: float = 0.0  # 回転 (度、時計回り)
    fill_grad: Gradient | None = None  # 塗りのグラデーション (あれば fill より優先)
    shadow: tuple[float, float, float, str, float] | None = (
        None  # 影 (ずれ x, y, ぼかし, 色, 不透明度)
    )
    glue_start: tuple[Geom, int] | None = None  # 線の始点をつなぐ図形と接続点の番号
    glue_end: tuple[Geom, int] | None = None
    paras: list[Para] = field(default_factory=list)  # 図形の中の文字
    align: str = "ctr"
    inset_l: float = 0.0
    inset_r: float = 0.0
    inset_t: float = 0.0
    wrap: bool = True
    name: str = "図形"


@dataclass
class Drawing:
    """SVG の図を PowerPoint の図形に置き換えたもの (1 つのグループ)"""

    x: float
    y: float
    w: float
    h: float
    items: list[Geom | TextBox | Picture]
    alt: str = ""
    name: str = "図"


Shape = TextBox | Picture | Rect | TableShape | Drawing


@dataclass
class PageShapes:
    background: str
    shapes: list[Shape]


# ---- 文字のスタイル ----


@dataclass
class Context:
    """本文の文字の基準 (ふつうは 26px / 行の高さ 1.5、center は 34px / 1.6)"""

    size: float = 26.0
    line: float = 1.5
    color: str = TEXT
    center: bool = False  # 中央ぞろえ (center / table / image クラス)
    flex: bool = False  # 余白を重ねない (display: flex の中)
    layout: str = ""  # center / table / image など


NORMAL = Context()


def heading_style(level: int, ctx: Context) -> tuple[float, str, float, float]:
    """見出しの (文字の大きさ, 色, 上の余白, 下の余白)"""
    if level == 3 or level == 2:
        if ctx.layout == "center":
            return 44.0, TEXT, 0.0, 22.0
        if ctx.layout in ("table", "image"):
            return 30.0, TEXT, 0.0, 12.0
        return 30.0, TEXT, 24.0, 9.0
    size = {1: 1.6, 4: 1.05, 5: 1.0, 6: 0.9}[level] * ctx.size
    color = ctx.color  # 見出しも本文と同じ黒 (theme.css)
    return size, color, 24.0, 16.0


def block_margins(block: Block, ctx: Context) -> tuple[float, float]:
    if isinstance(block, Heading):
        _, _, top, bottom = heading_style(block.level, ctx)
        return top, bottom
    if isinstance(block, ListBlock):
        return 0.2 * ctx.size, 0.2 * ctx.size
    if isinstance(block, Paragraph):
        if ctx.layout == "center":
            return 0.3 * ctx.size, 0.3 * ctx.size
        if ctx.layout == "image":
            return 0.5 * 22, 0.0  # 画像の下の説明
        return 0.0, 16.0
    return 0.0, 16.0  # 表・引用・コード・画像


def para_style(block: Block, ctx: Context) -> tuple[float, float, str]:
    """段落の (文字の大きさ, 行の高さ, 色)"""
    if isinstance(block, Paragraph) and ctx.layout == "image":
        return 22.0, 33.0, MUTED
    return ctx.size, ctx.size * ctx.line, ctx.color


BULLETS = [("•", BULLET_FONT), ("o", "Courier New"), ("§", "Wingdings")]
NUMBERS = ["arabicPeriod", "romanLcPeriod", "alphaLcPeriod"]


def list_paras(
    lst: ListBlock,
    ctx: Context,
    width: float,
    left: float = 0.0,
    depth: int = 0,
    ol_depth: int = 0,
    first: bool = True,
) -> tuple[list[Para], float]:
    """リストを段落にする。(段落, 高さ) を返す

    left はリストの左端 (テキストボックスの左端から)。記号は CSS の outside の位置に
    合わせて、本文の左端 (left + 2em) から少し左に置く。
    """
    size, line = ctx.size, ctx.size * ctx.line
    indent_w = 2 * size
    paras: list[Para] = []
    height = 0.0
    for n, item in enumerate(lst.items):
        gap = 0.0 if (n == 0) else 0.25 * size
        mar_l = left + indent_w
        avail = max(width - mar_l, size)
        para = Para(
            item.runs,
            size,
            line,
            ctx.color,
            align="l",
            space_before=gap,
            mar_l=mar_l,
            level=min(depth, 8),
        )
        if lst.ordered:
            para.autonum = NUMBERS[min(ol_depth, len(NUMBERS) - 1)]
            para.start = lst.start
            para.indent = -1.08 * size
        else:
            para.bullet, para.bullet_font = BULLETS[min(depth, len(BULLETS) - 1)]
            para.indent = -0.9 * size
        paras.append(para)
        height += gap + count_lines(item.runs, size, avail) * line
        for child in item.children:
            sub, h = list_paras(
                child,
                ctx,
                width,
                mar_l,
                depth + 1,
                ol_depth + (1 if child.ordered else 0),
            )
            paras.extend(sub)
            height += h
    return paras, height


def list_width(lst: ListBlock, ctx: Context, left: float = 0.0) -> float:
    """リストの最大の幅 (center で真ん中に置くのに使う)"""
    width = 0.0
    for item in lst.items:
        text_w = max_content_width(item.runs, ctx.size) * WIDTH_SLACK
        width = max(width, left + 2 * ctx.size + text_w)
        for child in item.children:
            width = max(width, list_width(child, ctx, left + 2 * ctx.size))
    return width


def text_paras(block: Block, ctx: Context, width: float) -> tuple[list[Para], float]:
    """文字のブロック (見出し・段落・リスト) を段落にする。(段落, 高さ) を返す"""
    align = "ctr" if ctx.center else "l"
    if isinstance(block, Heading):
        size, color, _, _ = heading_style(block.level, ctx)
        line = size * 1.25
        # h1 は下に余白 (padding-bottom: 0.3em) があるので、段落の後の間隔にする
        after = 0.3 * size if block.level == 1 else 0.0
        para = Para(
            block.runs, size, line, color, bold=True, align=align, space_after=after
        )
        return [para], count_lines(block.runs, size, width) * line + after
    if isinstance(block, ListBlock):
        left = 0.0
        if ctx.center:
            lw = min(list_width(block, ctx), width)
            left = max((width - lw) / 2, 0.0)
        return list_paras(block, ctx, width, left, ol_depth=0)
    if isinstance(block, (Paragraph, Quote)):
        size, line, color = para_style(block, ctx)
        para = Para(block.runs, size, line, color, align=align)
        return [para], count_lines(block.runs, size, width) * line
    raise TypeError(block)


def is_text(block: Block) -> bool:
    return isinstance(block, (Heading, Paragraph, ListBlock))


# ---- 画像 ----


def image_size(path: Path) -> tuple[float, float]:
    """画像の大きさ (px)。分からなければ 4:3"""
    try:
        data = path.read_bytes()
    except OSError:
        return 800.0, 600.0
    return image_size_from_bytes(data, path.suffix.lower())


def image_size_from_bytes(data: bytes, suffix: str) -> tuple[float, float]:
    try:
        if suffix == ".svg":
            return svg_size(data)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            return float(w), float(h)
        if data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return float(w), float(h)
        if data[:2] == b"\xff\xd8":
            return jpeg_size(data)
    except (struct.error, ValueError, ElementTree.ParseError):
        pass
    return 800.0, 600.0


def css_length(value: str | None) -> float | None:
    if not value:
        return None
    m = re.match(r"^\s*([0-9.]+)\s*(px|pt|in|cm|mm)?\s*$", value)
    if not m:
        return None
    scale = {"pt": 96 / 72, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4}.get(
        m.group(2) or "px", 1.0
    )
    return float(m.group(1)) * scale


def svg_size(data: bytes) -> tuple[float, float]:
    root = ElementTree.fromstring(data)
    w = css_length(root.get("width"))
    h = css_length(root.get("height"))
    box = root.get("viewBox")
    if box:
        parts = [float(v) for v in re.split(r"[\s,]+", box.strip())]
        if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
            if w and not h:
                h = w * parts[3] / parts[2]
            elif h and not w:
                w = h * parts[2] / parts[3]
            elif not w and not h:
                w, h = parts[2], parts[3]
    return (w or 300.0), (h or 150.0)


def jpeg_size(data: bytes) -> tuple[float, float]:
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        length = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return float(w), float(h)
        i += 2 + length
    raise ValueError("JPEG の大きさが分かりません")


def contain(
    x: float, y: float, w: float, h: float, iw: float, ih: float, upscale: bool = False
) -> tuple[float, float, float, float]:
    """(x, y, w, h) の中に縦横比を保って収め、真ん中に置いた位置 (object-fit: contain)"""
    scale = min(w / iw, h / ih)
    if not upscale:
        scale = min(scale, 1.0)
    nw, nh = iw * scale, ih * scale
    return x + (w - nw) / 2, y + (h - nh) / 2, nw, nh


def cover_crop(
    iw: float, ih: float, w: float, h: float
) -> tuple[float, float, float, float]:
    """(w, h) をすき間なく埋めるように切り取る割合 (background-size: cover)"""
    if iw / ih > w / h:
        cut = (1 - (w / h) / (iw / ih)) / 2
        return cut, 0.0, cut, 0.0
    cut = (1 - (iw / ih) / (w / h)) / 2
    return 0.0, cut, 0.0, cut


# ---- SVG の図を PowerPoint の図形にする ----
#
# 本文の SVG の図は、画像ではなく PowerPoint の図形・矢印・文字・画像の 1 つのグループにして、
# そのまま編集できるようにする。箱の中の文字は箱の図形の文字に、矢印 (marker-end / marker-start、
# または線の先の三角形) は線の矢じりにし、箱の辺の真ん中に届く直線は箱につなぐ
# (箱を動かすと線がついてくる)。
#
# 読めるもの: rect・circle・ellipse・line・polyline・polygon・path・text (tspan)・image・g・a・
# switch・入れ子の svg・use (symbol)。transform はすべて (回転・斜め・反転も)。<style> の
# 簡単なセレクター (タグ・class・id・子孫)、線形・放射グラデーション、影の filter、
# 線の端・角・点線の形、矢じりの形 (三角・開いた矢じり・丸・ひし形)、文字の回転・縦書き・
# 下線・取り消し線・字間・等幅の字体。
# 置き換えられないもの (foreignObject・textPath・mask・模様の塗り・影以外の filter など) が
# あれば、図全体を画像のまま入れる。

SVG_NS_URI = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
SVG_TEXT_LINE = 1.2  # 図の文字の行の高さ (文字の大きさに対する割合)
# 行の上端からベースラインまで (文字の大きさに対する割合)。メイリオ (ascent 1.0577、
# descent 0.4423) を行の高さ 1.2 の真ん中に置いたときの値
SVG_TEXT_BASELINE = SVG_TEXT_LINE / 2 + (1.0577 - 0.4423) / 2
SVG_GLUE_DISTANCE = 8.0  # 線の端と箱の辺の真ん中がこれより近ければつなぐ (px)
SVG_INHERITED = (
    "fill",
    "stroke",
    "stroke-width",
    "stroke-dasharray",
    "stroke-linecap",
    "stroke-linejoin",
    "fill-opacity",
    "stroke-opacity",
    "font-size",
    "font-weight",
    "font-style",
    "font-family",
    "text-anchor",
    "dominant-baseline",
    "letter-spacing",
    "text-decoration",
    "writing-mode",
    "marker-start",
    "marker-mid",
    "marker-end",
    "color",
    "visibility",
)
# 図に描かれない要素 (中身は use や url(#...) から使う)
SVG_SKIP = {
    "title",
    "desc",
    "metadata",
    "defs",
    "marker",
    "symbol",
    "style",
    "script",
    "linearGradient",
    "radialGradient",
    "pattern",
    "filter",
    "clipPath",
    "mask",
    "",
}
# SVG (CSS) の色の名前。<span> の色 (SPAN_COLORS) とは別に、ブラウザと同じ値にする
SVG_COLORS: dict[str, str] = {
    name: code
    for name, _, code in (
        item.partition(":")
        for item in (
            "aliceblue:F0F8FF antiquewhite:FAEBD7 aqua:00FFFF aquamarine:7FFFD4 "
            "azure:F0FFFF beige:F5F5DC bisque:FFE4C4 black:000000 blanchedalmond:FFEBCD "
            "blue:0000FF blueviolet:8A2BE2 brown:A52A2A burlywood:DEB887 cadetblue:5F9EA0 "
            "chartreuse:7FFF00 chocolate:D2691E coral:FF7F50 cornflowerblue:6495ED "
            "cornsilk:FFF8DC crimson:DC143C cyan:00FFFF darkblue:00008B darkcyan:008B8B "
            "darkgoldenrod:B8860B darkgray:A9A9A9 darkgreen:006400 darkgrey:A9A9A9 "
            "darkkhaki:BDB76B darkmagenta:8B008B darkolivegreen:556B2F darkorange:FF8C00 "
            "darkorchid:9932CC darkred:8B0000 darksalmon:E9967A darkseagreen:8FBC8F "
            "darkslateblue:483D8B darkslategray:2F4F4F darkslategrey:2F4F4F "
            "darkturquoise:00CED1 darkviolet:9400D3 deeppink:FF1493 deepskyblue:00BFFF "
            "dimgray:696969 dimgrey:696969 dodgerblue:1E90FF firebrick:B22222 "
            "floralwhite:FFFAF0 forestgreen:228B22 fuchsia:FF00FF gainsboro:DCDCDC "
            "ghostwhite:F8F8FF gold:FFD700 goldenrod:DAA520 gray:808080 green:008000 "
            "greenyellow:ADFF2F grey:808080 honeydew:F0FFF0 hotpink:FF69B4 "
            "indianred:CD5C5C indigo:4B0082 ivory:FFFFF0 khaki:F0E68C lavender:E6E6FA "
            "lavenderblush:FFF0F5 lawngreen:7CFC00 lemonchiffon:FFFACD lightblue:ADD8E6 "
            "lightcoral:F08080 lightcyan:E0FFFF lightgoldenrodyellow:FAFAD2 "
            "lightgray:D3D3D3 lightgreen:90EE90 lightgrey:D3D3D3 lightpink:FFB6C1 "
            "lightsalmon:FFA07A lightseagreen:20B2AA lightskyblue:87CEFA "
            "lightslategray:778899 lightslategrey:778899 lightsteelblue:B0C4DE "
            "lightyellow:FFFFE0 lime:00FF00 limegreen:32CD32 linen:FAF0E6 magenta:FF00FF "
            "maroon:800000 mediumaquamarine:66CDAA mediumblue:0000CD mediumorchid:BA55D3 "
            "mediumpurple:9370DB mediumseagreen:3CB371 mediumslateblue:7B68EE "
            "mediumspringgreen:00FA9A mediumturquoise:48D1CC mediumvioletred:C71585 "
            "midnightblue:191970 mintcream:F5FFFA mistyrose:FFE4E1 moccasin:FFE4B5 "
            "navajowhite:FFDEAD navy:000080 oldlace:FDF5E6 olive:808000 olivedrab:6B8E23 "
            "orange:FFA500 orangered:FF4500 orchid:DA70D6 palegoldenrod:EEE8AA "
            "palegreen:98FB98 paleturquoise:AFEEEE palevioletred:DB7093 papayawhip:FFEFD5 "
            "peachpuff:FFDAB9 peru:CD853F pink:FFC0CB plum:DDA0DD powderblue:B0E0E6 "
            "purple:800080 rebeccapurple:663399 red:FF0000 rosybrown:BC8F8F "
            "royalblue:4169E1 saddlebrown:8B4513 salmon:FA8072 sandybrown:F4A460 "
            "seagreen:2E8B57 seashell:FFF5EE sienna:A0522D silver:C0C0C0 skyblue:87CEEB "
            "slateblue:6A5ACD slategray:708090 slategrey:708090 snow:FFFAFA "
            "springgreen:00FF7F steelblue:4682B4 tan:D2B48C teal:008080 thistle:D8BFD8 "
            "tomato:FF6347 turquoise:40E0D0 violet:EE82EE wheat:F5DEB3 white:FFFFFF "
            "whitesmoke:F5F5F5 yellow:FFFF00 yellowgreen:9ACD32"
        ).split()
    )
}
SVG_NUMBER_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
SVG_PATH_TOKEN_RE = re.compile(
    r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)"
)
SVG_URL_RE = re.compile(r"""^\s*url\(\s*['"]?#([^'")\s]+)['"]?\s*\)\s*(.*)$""")
# 等幅・明朝の字体の名前 (font-family の先頭がこれなら、その字体にする)
MONO_FAMILIES = (
    "monospace",
    "consolas",
    "courier",
    "courier new",
    "menlo",
    "monaco",
    "source code pro",
    "cascadia code",
    "cascadia mono",
    "ms gothic",
    "ｍｓ ゴシック",
)
SERIF_FAMILIES = (
    "serif",
    "times",
    "times new roman",
    "georgia",
    "yu mincho",
    "游明朝",
    "ms mincho",
    "ｍｓ 明朝",
    "hiragino mincho",
)
SERIF_FONT = "Times New Roman"
SERIF_EA_FONT = "Yu Mincho"

Point = tuple[float, float]
# (a, b, c, d, e, f): (x, y) -> (a*x + c*y + e, b*x + d*y + f) (SVG の matrix と同じ)
Transform = tuple[float, float, float, float, float, float]
IDENTITY: Transform = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


class SvgError(Exception):
    """PowerPoint の図形にできない SVG (理由を持つ)"""


@dataclass
class SvgText:
    """図の 1 行の文字 (位置はスライドの px)

    (x, y) は行の基準点 (横書きはベースライン上の text-anchor の位置、縦書きは行の真ん中の
    線の上の始まり)。rot は基準点を中心にした回転 (度、時計回り)。
    local は、SVG の座標での基準点 (tspan の続きの位置を決めるのに使う)。
    """

    x: float
    y: float
    anchor: str  # "start" / "middle" / "end"
    size: float
    color: str
    runs: list[Run]
    rot: float = 0.0
    vertical: bool = False
    local: Point = (0.0, 0.0)
    tf: Transform = IDENTITY

    @property
    def width(self) -> float:
        """文字の並ぶ向きの長さ"""
        spacing = sum(r.spacing * len(r.text) for r in self.runs)
        if self.vertical:
            length = sum(
                self.size if is_wide(ch) else char_em(ch) * self.size
                for r in self.runs
                for ch in r.text
            )
            return (length + spacing) * WIDTH_SLACK
        return (max_content_width(self.runs, self.size) + spacing) * WIDTH_SLACK

    def box(self) -> tuple[float, float, float, float]:
        """回す前の文字の箱 (x, y, w, h)。回すときは箱の真ん中を中心に rot 度回す"""
        offset = {"middle": 0.5, "end": 1.0}.get(self.anchor, 0.0)
        if self.vertical:
            w, h = self.size * SVG_TEXT_LINE, self.width
            return self.x - w / 2, self.y - h * offset, w, h
        w, h = self.width, self.size * SVG_TEXT_LINE
        # 回す前の箱の真ん中 (基準点からの位置) を、基準点のまわりに回す
        dx, dy = -w * offset + w / 2, -SVG_TEXT_BASELINE * self.size + h / 2
        cx, cy = rotate_point((self.x + dx, self.y + dy), (self.x, self.y), self.rot)
        return cx - w / 2, cy - h / 2, w, h

    @property
    def left(self) -> float:
        return self.box()[0]

    @property
    def top(self) -> float:
        return self.box()[1]

    def para(self, align: str) -> Para:
        return Para(
            self.runs, self.size, self.size * SVG_TEXT_LINE, self.color, align=align
        )


@dataclass
class SvgMarker:
    """矢じりなど、線の端の印"""

    kind: str  # PowerPoint の線の端の形 ("triangle" / "arrow" / "stealth" / "diamond" / "oval")
    width: float  # markerWidth
    stroke_units: bool  # 大きさの単位が線の太さか (markerUnits="strokeWidth")


def svg_tag(el: ElementTree.Element) -> str:
    """要素の名前。SVG 以外の名前空間の要素 (Inkscape の情報など) は "" にする"""
    if not isinstance(el.tag, str):
        return ""
    if el.tag.startswith("{"):
        ns, name = el.tag[1:].split("}", 1)
        return name if ns == SVG_NS_URI else ""
    return el.tag


def svg_numbers(value: str | None) -> list[float]:
    return [float(v) for v in SVG_NUMBER_RE.findall(value or "")]


def svg_length(
    value: str | None, default: float = 0.0, em: float = 16.0, ref: float = 100.0
) -> float:
    """長さを px にする。% は ref (基準の長さ) に対する割合"""
    if value is None or not value.strip():
        return default
    value = value.strip()
    if value.endswith("%"):
        return float(value[:-1]) / 100 * ref
    if value.endswith("em"):
        return float(value[:-2]) * em
    if value.endswith("ex"):
        return float(value[:-2]) * em / 2
    if m := re.fullmatch(r"([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)\s*(\w*)", value):
        unit = m.group(2)
        scale = {"": 1.0, "px": 1.0, "pt": 96 / 72, "pc": 16.0, "in": 96.0}.get(unit)
        scale = scale or {"cm": 96 / 2.54, "mm": 96 / 25.4, "q": 96 / 101.6}.get(unit)
        if scale is not None:
            return float(m.group(1)) * scale
    raise SvgError(f"長さ {value}")


def svg_attrs(el: ElementTree.Element) -> dict[str, str]:
    """要素の属性 (style="fill: ..." の中も属性として読む)"""
    attrs = {k.rsplit("}", 1)[-1]: v for k, v in el.attrib.items()}
    attrs.update(css_declarations(attrs.pop("style", "")))
    return attrs


def css_declarations(text: str) -> dict[str, str]:
    out = {}
    for item in text.split(";"):
        if ":" in item:
            key, value = item.split(":", 1)
            value = re.sub(r"\s*!important\s*$", "", value.strip())
            out[key.strip().lower()] = value
    return out


def mat_mul(m: Transform, n: Transform) -> Transform:
    """m の後に n ではなく、n を当ててから m を当てる変形 (m・n)"""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + c * b2,
        b * a2 + d * b2,
        a * c2 + c * d2,
        b * c2 + d * d2,
        a * e2 + c * f2 + e,
        b * e2 + d * f2 + f,
    )


def svg_transform(value: str | None) -> Transform:
    """transform を行列にする (左に書いたものが外側)"""
    tf = IDENTITY
    if not value:
        return tf
    items = re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", value)
    if not items and value.strip() and value.strip() != "none":
        raise SvgError(f"変形 {value}")
    for name, args in items:
        nums = svg_numbers(args)
        if not nums:
            raise SvgError(f"変形 {name}")
        if name == "translate":
            m = (1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) > 1 else 0.0)
        elif name == "scale":
            m = (nums[0], 0.0, 0.0, nums[1] if len(nums) > 1 else nums[0], 0.0, 0.0)
        elif name == "matrix" and len(nums) == 6:
            m = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        elif name == "rotate":
            r = math.radians(nums[0])
            cos, sin = math.cos(r), math.sin(r)
            cx, cy = (nums[1], nums[2]) if len(nums) >= 3 else (0.0, 0.0)
            m = (
                cos,
                sin,
                -sin,
                cos,
                cx - cos * cx + sin * cy,
                cy - sin * cx - cos * cy,
            )
        elif name == "skewX":
            m = (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0)
        elif name == "skewY":
            m = (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            raise SvgError(f"変形 {name}")
        tf = mat_mul(tf, m)
    return tf


def compose(outer: Transform, inner: Transform) -> Transform:
    return mat_mul(outer, inner)


def apply(tf: Transform, p: Point) -> Point:
    a, b, c, d, e, f = tf
    return a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f


def tf_scale(tf: Transform) -> float:
    """変形で長さが何倍になるか (縦横で違うときは面積の比の平方根)"""
    return math.sqrt(abs(tf[0] * tf[3] - tf[1] * tf[2])) or 1.0


def tf_rotation(tf: Transform) -> tuple[float, float, float] | None:
    """斜めにしない変形なら (横の倍率, 縦の倍率, 回転の角度 (度))。斜めなら None

    反転は角度に含める (縦横の両方の反転は 180 度の回転と同じ)。片方だけの反転は
    縦の倍率を負にする (四角や円の形は変わらない)。
    """
    a, b, c, d, _, _ = tf
    sx, sy = math.hypot(a, b), math.hypot(c, d)
    if sx == 0 or sy == 0:
        return None
    if abs(a * c + b * d) > 1e-6 * sx * sy:
        return None
    angle = math.degrees(math.atan2(b, a))
    det = a * d - b * c
    return sx, sy if det > 0 else -sy, angle


def text_angle(tf: Transform) -> float:
    """文字を置く角度 (度)。斜めの変形や裏返しは文字には当てず、横の軸の向きだけを使う
    (PowerPoint の文字は斜めにも裏返しにもできないので、まっすぐな文字にする)"""
    a, b, c, d, _, _ = tf
    angle = math.degrees(math.atan2(b, a))
    if a * d - b * c < 0 and abs(b) < 1e-9 and a < 0:
        angle = 0.0  # 左右だけの裏返しは、裏返さない文字にする
    return angle


def rotate_point(p: Point, center: Point, deg: float) -> Point:
    if not deg:
        return p
    r = math.radians(deg)
    cos, sin = math.cos(r), math.sin(r)
    dx, dy = p[0] - center[0], p[1] - center[1]
    return center[0] + cos * dx - sin * dy, center[1] + sin * dx + cos * dy


def normalize_angle(deg: float) -> float:
    """-180 < 角度 <= 180 にし、ほぼ 0 なら 0 にする"""
    deg = (deg + 180) % 360 - 180
    if deg <= -180:
        deg += 360
    return 0.0 if abs(deg) < 0.01 else deg


def svg_rgba(value: str, current: str | None = None) -> tuple[str, float] | None:
    """CSS の色を (RRGGBB, 不透明度) にする。none は None。読めなければ SvgError"""
    value = value.strip().lower()
    if value in ("none", "transparent"):
        return None
    if value == "currentcolor":
        return svg_rgba(current or "black")
    if m := re.fullmatch(r"#([0-9a-f]{3,4})", value):
        digits = "".join(ch * 2 for ch in m.group(1))
        alpha = int(digits[6:8], 16) / 255 if len(digits) == 8 else 1.0
        return digits[:6].upper(), alpha
    if m := re.fullmatch(r"#([0-9a-f]{6})([0-9a-f]{2})?", value):
        alpha = int(m.group(2), 16) / 255 if m.group(2) else 1.0
        return m.group(1).upper(), alpha
    if m := re.fullmatch(r"(rgba?|hsla?)\((.*)\)", value):
        parts = [p for p in re.split(r"[\s,/]+", m.group(2).strip()) if p]
        if len(parts) not in (3, 4):
            raise SvgError(f"色 {value}")

        def number(text: str, full: float) -> float:
            return float(text[:-1]) / 100 * full if text.endswith("%") else float(text)

        alpha = number(parts[3], 1.0) if len(parts) == 4 else 1.0
        if m.group(1).startswith("rgb"):
            rgb = [min(max(number(p, 255), 0), 255) for p in parts[:3]]
        else:
            h = float(parts[0].removesuffix("deg")) % 360 / 360
            s, light = number(parts[1], 1.0), number(parts[2], 1.0)

            def hue(t: float) -> float:
                q = light * (1 + s) if light < 0.5 else light + s - light * s
                p = 2 * light - q
                t %= 1
                if t < 1 / 6:
                    return p + (q - p) * 6 * t
                if t < 1 / 2:
                    return q
                if t < 2 / 3:
                    return p + (q - p) * (2 / 3 - t) * 6
                return p

            rgb = [hue(h + 1 / 3) * 255, hue(h) * 255, hue(h - 1 / 3) * 255]
        return "".join(f"{round(v):02X}" for v in rgb), min(max(alpha, 0.0), 1.0)
    if value in SVG_COLORS:
        return SVG_COLORS[value], 1.0
    raise SvgError(f"色 {value}")


def svg_color(value: str, current: str | None = None) -> str | None:
    rgba = svg_rgba(value, current)
    return rgba[0] if rgba else None


def arc_to_cubics(
    p0: Point, rx: float, ry: float, angle: float, large: bool, sweep: bool, p1: Point
) -> list[list[Point]]:
    """円弧 (path の A) を 3 次ベジェ曲線に分ける (SVG 仕様の F.6 の方法)"""
    if p0 == p1:
        return []
    if rx == 0 or ry == 0:
        return [[p0, p1, p1]]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(angle % 360)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1 = cos * dx + sin * dy
    y1 = -sin * dx + cos * dy
    lam = (x1 / rx) ** 2 + (y1 / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    coef = math.sqrt(max(num, 0) / den) if den else 0.0
    if large == sweep:
        coef = -coef
    cx1, cy1 = coef * rx * y1 / ry, -coef * ry * x1 / rx
    cx = cos * cx1 - sin * cy1 + (p0[0] + p1[0]) / 2
    cy = sin * cx1 + cos * cy1 + (p0[1] + p1[1]) / 2

    def ang(ux: float, uy: float, vx: float, vy: float) -> float:
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    t1 = ang(1, 0, (x1 - cx1) / rx, (y1 - cy1) / ry)
    dt = ang((x1 - cx1) / rx, (y1 - cy1) / ry, (-x1 - cx1) / rx, (-y1 - cy1) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(1, math.ceil(abs(dt) / (math.pi / 2) - 1e-9))
    step = dt / n
    k = 4 / 3 * math.tan(step / 4)

    def point(t: float, d: float = 0.0) -> Point:
        if d:
            ex, ey = -rx * math.sin(t), ry * math.cos(t)
        else:
            ex, ey = rx * math.cos(t), ry * math.sin(t)
        return cos * ex - sin * ey + (0 if d else cx), sin * ex + cos * ey + (
            0 if d else cy
        )

    curves = []
    for i in range(n):
        a, b = t1 + i * step, t1 + (i + 1) * step
        pa, pb = point(a), point(b)
        da, db = point(a, 1), point(b, 1)
        c1 = (pa[0] + k * da[0], pa[1] + k * da[1])
        c2 = (pb[0] - k * db[0], pb[1] - k * db[1])
        curves.append([c1, c2, pb])
    curves[-1][2] = p1
    return curves


def parse_path(d: str) -> list[tuple[str, list[Point]]]:
    """path の d を、絶対座標の "M" "L" "C" "Q" "Z" の並びにする"""
    tokens = SVG_PATH_TOKEN_RE.findall(d)
    out: list[tuple[str, list[Point]]] = []
    i = 0
    cmd = ""
    cur: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    last_ctrl: Point | None = None
    last_kind = ""

    def nums(n: int, flags: tuple[int, ...] = ()) -> list[float]:
        nonlocal i
        values = []
        for k in range(n):
            if i >= len(tokens) or not tokens[i][1]:
                raise SvgError("path の書き方")
            text = tokens[i][1]
            # 円弧の 2 つの旗 (0 / 1) は、区切らずに続けて書ける ("a5 5 0 0110 10")
            if k in flags and len(text) > 1 and text[0] in "01":
                tokens[i] = ("", text[1:])
                text = text[0]
            else:
                i += 1
            values.append(float(text))
        return values

    while i < len(tokens):
        if tokens[i][0]:
            cmd = tokens[i][0]
            i += 1
        elif not cmd:
            raise SvgError("path の書き方")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = cur if rel else (0.0, 0.0)
        if c == "Z":
            out.append(("Z", []))
            cur = start
            last_ctrl, last_kind = None, "Z"
            continue
        if c == "M":
            x, y = nums(2)
            cur = start = (ox + x, oy + y)
            out.append(("M", [cur]))
            cmd = "l" if rel else "L"  # M の後に続く数は L
            last_ctrl, last_kind = None, "M"
        elif c in ("L", "H", "V"):
            if c == "L":
                x, y = nums(2)
                cur = (ox + x, oy + y)
            elif c == "H":
                (x,) = nums(1)
                cur = (ox + x if rel else x, cur[1])
            else:
                (y,) = nums(1)
                cur = (cur[0], oy + y if rel else y)
            out.append(("L", [cur]))
            last_ctrl, last_kind = None, "L"
        elif c in ("C", "S"):
            if c == "C":
                x1, y1, x2, y2, x, y = nums(6)
                c1 = (ox + x1, oy + y1)
            else:
                x2, y2, x, y = nums(4)
                c1 = (
                    (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
                    if last_ctrl and last_kind == "C"
                    else cur
                )
            c2 = (ox + x2, oy + y2)
            cur = (ox + x, oy + y)
            out.append(("C", [c1, c2, cur]))
            last_ctrl, last_kind = c2, "C"
        elif c in ("Q", "T"):
            if c == "Q":
                x1, y1, x, y = nums(4)
                q = (ox + x1, oy + y1)
            else:
                x, y = nums(2)
                q = (
                    (2 * cur[0] - last_ctrl[0], 2 * cur[1] - last_ctrl[1])
                    if last_ctrl and last_kind == "Q"
                    else cur
                )
            cur = (ox + x, oy + y)
            out.append(("Q", [q, cur]))
            last_ctrl, last_kind = q, "Q"
        elif c == "A":
            rx, ry, angle, large, sweep, x, y = nums(7, flags=(3, 4))
            end = (ox + x, oy + y)
            for curve in arc_to_cubics(
                cur, rx, ry, angle, bool(large), bool(sweep), end
            ):
                out.append(("C", curve))
            cur = end
            last_ctrl, last_kind = None, "A"
        else:
            raise SvgError(f"path の {cmd}")
    return out


def transform_path(
    cmds: list[tuple[str, list[Point]]], tf: Transform
) -> list[tuple[str, list[Point]]]:
    return [(c, [apply(tf, p) for p in ps]) for c, ps in cmds]


def rect_path(
    x: float, y: float, w: float, h: float, rx: float, ry: float
) -> list[tuple[str, list[Point]]]:
    if rx <= 0 or ry <= 0:
        d = f"M{x},{y} H{x + w} V{y + h} H{x} Z"
    else:
        d = (
            f"M{x + rx},{y} H{x + w - rx} A{rx},{ry} 0 0 1 {x + w},{y + ry} "
            f"V{y + h - ry} A{rx},{ry} 0 0 1 {x + w - rx},{y + h} H{x + rx} "
            f"A{rx},{ry} 0 0 1 {x},{y + h - ry} V{y + ry} A{rx},{ry} 0 0 1 {x + rx},{y} Z"
        )
    return parse_path(d)


def ellipse_path(
    cx: float, cy: float, rx: float, ry: float
) -> list[tuple[str, list[Point]]]:
    return parse_path(
        f"M{cx + rx},{cy} A{rx},{ry} 0 0 1 {cx},{cy + ry} A{rx},{ry} 0 0 1 {cx - rx},{cy} "
        f"A{rx},{ry} 0 0 1 {cx},{cy - ry} A{rx},{ry} 0 0 1 {cx + rx},{cy} Z"
    )


def arrow_size(ratio: float) -> str:
    """矢じりの大きさ (線の太さの何倍か) を PowerPoint の大きさにする"""
    if ratio < 2.5:
        return "sm"
    if ratio <= 4:
        return "med"
    return "lg"


def gradient_stops_at(
    stops: list[tuple[float, str, float]], pos: float
) -> tuple[str, float]:
    """pos (0〜1) の色を、前後の止まりの色から補う"""
    if pos <= stops[0][0]:
        return stops[0][1], stops[0][2]
    for (p0, c0, a0), (p1, c1, a1) in zip(stops, stops[1:]):
        if p0 <= pos <= p1:
            t = (pos - p0) / (p1 - p0) if p1 > p0 else 1.0
            rgb = [
                round(int(c0[i : i + 2], 16) * (1 - t) + int(c1[i : i + 2], 16) * t)
                for i in (0, 2, 4)
            ]
            return "".join(f"{v:02X}" for v in rgb), a0 * (1 - t) + a1 * t
    return stops[-1][1], stops[-1][2]


def remap_stops(
    stops: list[tuple[float, str, float]], start: float, end: float
) -> list[tuple[float, str, float]]:
    """SVG の止まり (0〜1) を、PowerPoint の 0〜1 の start〜end に置き、0〜1 からはみ出す
    所は切り、足りない所は端の色で埋める"""
    moved = [(start + p * (end - start), c, a) for p, c, a in stops]
    if end < start:
        moved.reverse()
    out = []
    lo, hi = moved[0][0], moved[-1][0]
    if lo > 0:
        out.append((0.0, moved[0][1], moved[0][2]))
    elif lo < 0:
        out.append((0.0, *gradient_stops_at(moved, 0.0)))
    out += [s for s in moved if 0 <= s[0] <= 1]
    if hi < 1:
        out.append((1.0, moved[-1][1], moved[-1][2]))
    elif hi > 1:
        out.append((1.0, *gradient_stops_at(moved, 1.0)))
    return out


@dataclass
class Gradient:
    """図形の塗りのグラデーション (PowerPoint の形にしたもの)

    linear: angle (度、時計回り、図形の縦横の比に合わせて伸ばす) の向きに、図形の端から端まで。
    radial: 図形の (cx, cy) (割合) を真ん中にした円。止まりの位置は 0〜1。
    """

    kind: str
    stops: list[tuple[float, str, float]]  # (位置, RRGGBB, 不透明度)
    angle: float = 0.0
    center: Point = (0.5, 0.5)

    def first(self) -> tuple[str, float]:
        return self.stops[0][1], self.stops[0][2]


class SvgCss:
    """<style> の規則 (タグ・class・id・* と、子孫 (空白) と子 (>) の組み合わせだけ)"""

    COMPOUND_RE = re.compile(r"^(\*|[A-Za-z][\w-]*)?((?:[.#][\w-]+)*)$")

    def __init__(self, text: str) -> None:
        self.rules: list[tuple[tuple[int, int, int], int, list, dict[str, str]]] = []
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        text = text.replace("<![CDATA[", "").replace("]]>", "")
        order = 0
        for selectors, body in self.blocks(text):
            decls = css_declarations(body)
            for selector in selectors.split(","):
                parsed = self.parse_selector(selector.strip())
                if parsed is None:
                    continue
                spec = (
                    sum(len(p[2]) for p, _ in parsed),
                    sum(len(p[1]) for p, _ in parsed),
                    sum(1 for p, _ in parsed if p[0] not in (None, "*")),
                )
                self.rules.append((spec, order, parsed, decls))
                order += 1
        self.rules.sort(key=lambda r: (r[0], r[1]))

    @staticmethod
    def blocks(text: str) -> list[tuple[str, str]]:
        """ "セレクター { 宣言 }" の一覧。@media などの @ の規則は飛ばす"""
        out = []
        i = 0
        while i < len(text):
            open_i = text.find("{", i)
            if open_i < 0:
                break
            head = text[i:open_i].strip()
            depth, j = 1, open_i + 1
            while j < len(text) and depth:
                depth += {"{": 1, "}": -1}.get(text[j], 0)
                j += 1
            head = head.split(";")[-1].strip()  # @import ...; の後
            if not head.startswith("@"):
                out.append((head, text[open_i + 1 : j - 1]))
            i = j
        return out

    def parse_selector(self, selector: str) -> list | None:
        """[((タグ, class の一覧, id の一覧), 前とのつなぎ (" " / ">")), ...]"""
        parts = []
        combinator = " "
        for token in re.findall(r">|[^\s>]+", selector):
            if token == ">":
                combinator = ">"
                continue
            m = self.COMPOUND_RE.match(token)
            if not m or not token:
                return None  # :hover や [属性] などは使わない
            simple = re.findall(r"([.#])([\w-]+)", m.group(2))
            classes = [v for k, v in simple if k == "."]
            ids = [v for k, v in simple if k == "#"]
            parts.append(((m.group(1), classes, ids), combinator))
            combinator = " "
        return parts or None

    @staticmethod
    def matches_one(part: tuple, el: ElementTree.Element) -> bool:
        tag, classes, ids = part
        if tag not in (None, "*") and svg_tag(el) != tag:
            return False
        own = (el.get("class") or "").split()
        if any(c not in own for c in classes):
            return False
        return all(el.get("id") == i for i in ids)

    def matches(self, parsed: list, el: ElementTree.Element, parents: dict) -> bool:
        (last, _), rest = parsed[-1], parsed[:-1]
        if not self.matches_one(last, el):
            return False
        node = el
        combinator = parsed[-1][1]
        for part, next_comb in reversed(rest):
            node = parents.get(node)
            if combinator == ">":
                if node is None or not self.matches_one(part, node):
                    return False
            else:
                while node is not None and not self.matches_one(part, node):
                    node = parents.get(node)
                if node is None:
                    return False
            combinator = next_comb
        return True

    def declarations(self, el: ElementTree.Element, parents: dict) -> dict[str, str]:
        out: dict[str, str] = {}
        for _, _, parsed, decls in self.rules:
            if self.matches(parsed, el, parents):
                out.update(decls)
        return out


class SvgConverter:
    """SVG を、スライドの (x, y, w, h) に置いた図形の一覧にする"""

    def __init__(
        self,
        root: ElementTree.Element,
        box: tuple[float, float, float, float],
        base: Path | None = None,
    ):
        if svg_tag(root) != "svg":
            raise SvgError("<svg> ではない")
        x, y, w, h = box
        vb = svg_numbers(root.get("viewBox"))
        if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
            minx, miny, vw, vh = vb
        else:
            minx, miny = 0.0, 0.0
            vw, vh = svg_size(ElementTree.tostring(root))
        self.root = root
        self.base_dir = base
        self.base: Transform = self.viewport(
            (minx, miny, vw, vh), (x, y, w, h), root.get("preserveAspectRatio")
        )
        self.canvas = (x, y, w, h)
        self.view = (vw, vh)  # % の長さの基準
        self.parents = {child: parent for parent in root.iter() for child in parent}
        self.ids = {el.get("id"): el for el in root.iter() if el.get("id")}
        self.css = SvgCss(
            "\n".join(
                "".join(el.itertext()) for el in root.iter() if svg_tag(el) == "style"
            )
        )
        self.markers: dict[str, SvgMarker] = {}
        self.items: list[Geom | SvgText | Picture] = []
        self.texts: dict[int, list[SvgText]] = {}  # 図形 (id) -> 中の文字
        self.depth = 0  # use の入れ子の深さ (自分を参照する use で止まらないように)

    @staticmethod
    def viewport(
        vb: tuple[float, float, float, float],
        box: tuple[float, float, float, float],
        par: str | None,
    ) -> Transform:
        """viewBox を (x, y, w, h) に置く変形 (preserveAspectRatio に合わせる)"""
        minx, miny, vw, vh = vb
        x, y, w, h = box
        words = (par or "xMidYMid meet").strip().split() or ["xMidYMid"]
        sx, sy = w / vw, h / vh
        if words[0] == "none":
            return (sx, 0.0, 0.0, sy, x - minx * sx, y - miny * sy)
        s = max(sx, sy) if len(words) > 1 and words[1] == "slice" else min(sx, sy)
        align = words[0].lower()
        fx = 0.0 if "xmin" in align else 1.0 if "xmax" in align else 0.5
        fy = 0.0 if "ymin" in align else 1.0 if "ymax" in align else 0.5
        ox = x + (w - vw * s) * fx - minx * s
        oy = y + (h - vh * s) * fy - miny * s
        return (s, 0.0, 0.0, s, ox, oy)

    # -- 読む --

    def convert(self) -> list[Geom | TextBox | Picture]:
        for el in self.root.iter():
            if svg_tag(el) == "marker" and el.get("id"):
                self.markers[el.get("id", "")] = self.read_marker(el)
        self.walk(self.root, {}, self.base)
        # 図の枠の外は、ブラウザでは見えない (切り取られる)。すっかり外に出た図形は除き、
        # はみ出す四角と多角形は枠の中に切る (曲線の図形は切れないので、そのまま)
        cx, cy, cw, ch = self.canvas
        frame = (cx, cy, cx + cw, cy + ch)
        for item in list(self.items):
            x0, y0, x1, y1 = self.item_bounds(item)
            if x1 < cx or y1 < cy or x0 > cx + cw or y0 > cy + ch:
                self.items.remove(item)
            elif isinstance(item, Geom) and (
                x0 < cx - 0.5
                or y0 < cy - 0.5
                or x1 > cx + cw + 0.5
                or y1 > cy + ch + 0.5
            ):
                self.crop_to(item, frame)
        self.merge_arrowheads()
        self.place_texts()
        result: list[Geom | TextBox | Picture] = []
        for item in self.items:
            if isinstance(item, SvgText):
                result.append(self.free_text(item))
            elif isinstance(item, Picture):
                result.append(item)
            else:
                self.finish(item)
                result.append(item)
        for item in result:
            if isinstance(item, Geom) and item.kind == "line":
                self.glue(item, result)
        return result

    def read_marker(self, el: ElementTree.Element) -> SvgMarker:
        width = svg_length(el.get("markerWidth"), 3.0)
        height = svg_length(el.get("markerHeight"), 3.0)
        stroke_units = el.get("markerUnits") != "userSpaceOnUse"
        kind = "triangle"
        shapes = [c for c in el.iter() if svg_tag(c) not in ("marker", "g", "")]
        if shapes:
            shape = shapes[0]
            tag = svg_tag(shape)
            attrs = svg_attrs(shape)
            size = self.marker_extent(shape, tag, attrs)
            vb = svg_numbers(el.get("viewBox"))
            if size and len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
                size *= min(
                    width / vb[2], height / vb[3]
                )  # viewBox から markerWidth に縮める
            # 見える大きさは中の形の大きさ。ふつうは markerWidth の枠で切られるが、
            # overflow: visible (Inkscape の矢じりなど) は枠からはみ出して見える
            overflow = svg_attrs(el).get("overflow", "hidden").strip()
            if size and (overflow == "visible" or size < width):
                width = size
            if tag in ("circle", "ellipse"):
                kind = "oval"
            elif tag in ("polygon", "polyline", "path", "rect"):
                if tag == "rect":
                    kind = "diamond"
                    return SvgMarker(kind, width, stroke_units)
                if tag == "path":
                    cmds = parse_path(attrs.get("d", ""))
                    pts = [ps[-1] for c, ps in cmds if c in ("M", "L")]
                    closed = any(c == "Z" for c, _ in cmds)
                else:
                    values = svg_numbers(attrs.get("points"))
                    pts = list(zip(values[0::2], values[1::2]))
                    closed = tag == "polygon"
                if len(pts) > 1 and pts[0] == pts[-1]:
                    pts, closed = pts[:-1], True
                filled = attrs.get("fill", "black").strip() != "none"
                if not (closed or filled):
                    kind = "arrow"  # 開いた矢じり (くの字)
                elif not filled:
                    kind = "arrow"
                elif len(pts) == 4:
                    kind = "stealth" if self.concave(pts) else "diamond"
        return SvgMarker(kind, width, stroke_units)

    @staticmethod
    def marker_extent(
        shape: ElementTree.Element, tag: str, attrs: dict[str, str]
    ) -> float:
        """矢じりの形の大きさ (縦横の長いほう、形の座標で)。分からなければ 0"""
        try:
            if tag == "path":
                cmds = transform_path(
                    parse_path(attrs.get("d", "")),
                    svg_transform(attrs.get("transform")),
                )
                pts = [p for _, ps in cmds for p in ps]
            elif tag in ("polygon", "polyline"):
                values = svg_numbers(attrs.get("points"))
                pts = list(zip(values[0::2], values[1::2]))
            elif tag == "circle":
                return 2 * svg_length(attrs.get("r"))
            elif tag == "ellipse":
                return 2 * max(svg_length(attrs.get("rx")), svg_length(attrs.get("ry")))
            elif tag == "rect":
                return max(
                    svg_length(attrs.get("width")), svg_length(attrs.get("height"))
                )
            else:
                return 0.0
        except SvgError:
            return 0.0
        if not pts:
            return 0.0
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return max(max(xs) - min(xs), max(ys) - min(ys))

    @staticmethod
    def concave(pts: list[Point]) -> bool:
        signs = set()
        for i in range(len(pts)):
            (x0, y0), (x1, y1), (x2, y2) = pts[i - 2], pts[i - 1], pts[i]
            cross = (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)
            if abs(cross) > 1e-9:
                signs.add(cross > 0)
        return len(signs) > 1

    def own_attrs(self, el: ElementTree.Element) -> dict[str, str]:
        """要素の属性 (属性 < <style> の規則 < style 属性 の順に強い)"""
        attrs = {k.rsplit("}", 1)[-1]: v for k, v in el.attrib.items()}
        inline = css_declarations(attrs.pop("style", ""))
        attrs.update(self.css.declarations(el, self.parents))
        attrs.update(inline)
        # 空の値 (font-weight="" など) は書いていないのと同じ (親の値を引き継ぐ)
        return {k: v for k, v in attrs.items() if v.strip()}

    def walk(
        self, el: ElementTree.Element, inherited: dict[str, str], tf: Transform
    ) -> None:
        tag = svg_tag(el)
        if tag in SVG_SKIP:
            return
        attrs = dict(inherited)
        own = self.own_attrs(el)
        opacity = float(attrs.get("_opacity", "1")) * float(own.pop("opacity", "1"))
        attrs.update(own)
        attrs["_opacity"] = str(opacity)
        if own.get("display", "").strip() == "none":
            return
        if attrs.get("visibility") in ("hidden", "collapse") and tag not in ("g", "a"):
            return
        for key in ("mask",):
            if own.get(key, "none").strip() != "none":
                raise SvgError(key)
        attrs["_filter"] = own.get("filter", inherited.get("_filter", "none"))
        if el is not self.root:
            tf = compose(tf, svg_transform(own.get("transform")))
        clip = self.clip_rect(own, tf)
        start = len(self.items)
        if tag == "svg" and el is not self.root:
            tf = self.nested_viewport(el, attrs, tf)
        self.draw(el, tag, attrs, tf)
        if clip is not None:
            self.apply_clip(clip, start)

    def draw(
        self,
        el: ElementTree.Element,
        tag: str,
        attrs: dict[str, str],
        tf: Transform,
    ) -> None:
        if tag in ("svg", "g", "a", "switch"):
            inherit = {
                k: v
                for k, v in attrs.items()
                if k in SVG_INHERITED or k in ("_opacity", "_filter")
            }
            for child in el:
                child_tag = svg_tag(child)
                if child_tag == "" or child_tag in SVG_SKIP:
                    continue
                if tag == "switch" and child_tag == "foreignObject":
                    continue  # HTML の代わりに書いた SVG の要素 (draw.io など) を使う
                self.walk(child, inherit, tf)
                if tag == "switch":
                    break  # switch は最初の 1 つだけ
        elif tag == "use":
            self.use(el, attrs, tf)
        elif tag in ("rect", "circle", "ellipse"):
            self.box(tag, attrs, tf)
        elif tag in ("line", "polyline", "polygon", "path"):
            self.lines(tag, attrs, tf)
        elif tag == "text":
            self.text(el, attrs, tf)
        elif tag == "image":
            self.image(attrs, tf)
        elif tag == "foreignObject":
            self.foreign_object(el, attrs, tf)
        else:
            raise SvgError(f"<{tag}>")

    def clip_rect(
        self, own: dict[str, str], tf: Transform
    ) -> tuple[float, float, float, float] | None:
        """切り抜き (clip-path) の四角 (スライドの x0, y0, x1, y1)。四角 1 つの切り抜きだけ読める"""
        value = own.get("clip-path", "none").strip()
        if value == "none":
            return None
        m = SVG_URL_RE.match(value)
        clip = self.ids.get(m.group(1)) if m else None
        if clip is None:
            return None  # 参照先が無い切り抜きは何もしない
        shapes = [c for c in clip if svg_tag(c) and svg_tag(c) not in SVG_SKIP]
        units = clip.get("clipPathUnits", "userSpaceOnUse")
        if (
            len(shapes) != 1
            or svg_tag(shapes[0]) != "rect"
            or units != "userSpaceOnUse"
        ):
            raise SvgError("切り抜き (clip-path)")
        a = self.own_attrs(shapes[0])
        vw, vh = self.view
        x0, y0 = svg_length(a.get("x"), ref=vw), svg_length(a.get("y"), ref=vh)
        x1 = x0 + svg_length(a.get("width"), ref=vw)
        y1 = y0 + svg_length(a.get("height"), ref=vh)
        ctf = compose(
            compose(tf, svg_transform(clip.get("transform"))),
            svg_transform(a.get("transform")),
        )
        if abs(ctf[1]) > 1e-9 or abs(ctf[2]) > 1e-9:
            raise SvgError("回した切り抜き (clip-path)")
        (px0, py0), (px1, py1) = apply(ctf, (x0, y0)), apply(ctf, (x1, y1))
        return min(px0, px1), min(py0, py1), max(px0, px1), max(py0, py1)

    def item_bounds(
        self, item: Geom | SvgText | Picture
    ) -> tuple[float, float, float, float]:
        """図形の見える範囲 (x0, y0, x1, y1)。回した図形は回したあとの範囲"""
        if isinstance(item, SvgText):
            x, y, w, h = item.box()
            rot = item.rot
        elif isinstance(item, Geom):
            x, y, w, h = self.bbox(item)
            rot = item.rot
        else:
            x, y, w, h, rot = item.x, item.y, item.w, item.h, item.rot
        corners = [
            rotate_point(p, (x + w / 2, y + h / 2), rot)
            for p in ((x, y), (x + w, y), (x, y + h), (x + w, y + h))
        ]
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
        return min(xs), min(ys), max(xs), max(ys)

    @staticmethod
    def crop_to(g: Geom, frame: tuple[float, float, float, float]) -> bool:
        """図形を四角 frame の中に切る。切れたら True (曲線などの図形は切れない)"""
        fx0, fy0, fx1, fy1 = frame
        if g.kind == "rect" and not g.rot:
            nx0, ny0 = max(g.x, fx0), max(g.y, fy0)
            nx1, ny1 = min(g.x + g.w, fx1), min(g.y + g.h, fy1)
            g.x, g.y, g.w, g.h = nx0, ny0, max(nx1 - nx0, 0.0), max(ny1 - ny0, 0.0)
            return True
        if g.kind == "rect":
            center = (g.x + g.w / 2, g.y + g.h / 2)
            pts = [
                rotate_point(p, center, g.rot)
                for p in (
                    (g.x, g.y),
                    (g.x + g.w, g.y),
                    (g.x + g.w, g.y + g.h),
                    (g.x, g.y + g.h),
                )
            ]
        elif (
            g.kind == "path"
            and [c for c, _ in g.path].count("M") == 1
            and g.path[-1][0] == "Z"
            and all(c in ("M", "L", "Z") for c, _ in g.path)
        ):
            pts = [ps[0] for c, ps in g.path if c in ("M", "L")]
        else:
            return False
        for edge in range(4):  # Sutherland-Hodgman で、四角の 4 辺で順に切る

            def inside(p: Point) -> bool:
                return (p[0] >= fx0, p[1] >= fy0, p[0] <= fx1, p[1] <= fy1)[edge]

            def cross(a: Point, b: Point) -> Point:
                if edge in (0, 2):
                    x = fx0 if edge == 0 else fx1
                    t = (x - a[0]) / (b[0] - a[0])
                else:
                    y = fy0 if edge == 1 else fy1
                    t = (y - a[1]) / (b[1] - a[1])
                return a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])

            out: list[Point] = []
            for i, cur in enumerate(pts):
                prev = pts[i - 1]
                if inside(cur):
                    if not inside(prev):
                        out.append(cross(prev, cur))
                    out.append(cur)
                elif inside(prev):
                    out.append(cross(prev, cur))
            pts = out
            if not pts:
                break
        if len(pts) < 3:
            pts = [(fx0, fy0)] * 3  # 何も残らない
        if g.fill_grad and g.fill_grad.kind == "linear":
            g.fill_grad.angle += g.rot
        g.kind, g.rot, g.name = "path", 0.0, "図形"
        g.path = [("M", [pts[0]])] + [("L", [p]) for p in pts[1:]] + [("Z", [])]
        return True

    def apply_clip(self, clip: tuple[float, float, float, float], start: int) -> None:
        """切り抜きの外の図形を除き、はみ出す四角は切り抜きの中に縮める。
        ほかの図形がはみ出すときは、PowerPoint で同じに見せられないので SvgError"""
        cx0, cy0, cx1, cy1 = clip
        for item in list(self.items[start:]):
            x0, y0, x1, y1 = self.item_bounds(item)
            slack = 1.5 + (
                item.stroke_w / 2 if isinstance(item, Geom) and item.stroke else 0
            )
            if (
                x0 >= cx0 - slack
                and y0 >= cy0 - slack
                and x1 <= cx1 + slack
                and y1 <= cy1 + slack
            ):
                continue  # 切り抜きの中
            if x1 <= cx0 or y1 <= cy0 or x0 >= cx1 or y0 >= cy1:
                self.items.remove(item)  # すべて切り抜きの外 (見えない)
                continue
            if isinstance(item, Geom) and self.crop_to(item, clip):
                continue
            raise SvgError("切り抜き (clip-path) からはみ出す図形")

    def nested_viewport(
        self, el: ElementTree.Element, attrs: dict[str, str], tf: Transform
    ) -> Transform:
        vw, vh = self.view
        x, y = svg_length(attrs.get("x"), ref=vw), svg_length(attrs.get("y"), ref=vh)
        w = svg_length(attrs.get("width"), vw, ref=vw)
        h = svg_length(attrs.get("height"), vh, ref=vh)
        vb = svg_numbers(el.get("viewBox"))
        if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
            inner = self.viewport(
                (vb[0], vb[1], vb[2], vb[3]),
                (x, y, w, h),
                el.get("preserveAspectRatio"),
            )
            return compose(tf, inner)
        return compose(tf, (1.0, 0.0, 0.0, 1.0, x, y))

    def use(
        self, el: ElementTree.Element, attrs: dict[str, str], tf: Transform
    ) -> None:
        href = attrs.get("href", "")
        target = self.ids.get(href[1:]) if href.startswith("#") else None
        if target is None:
            raise SvgError(f"use の参照先 {href}")
        if self.depth > 20:
            raise SvgError("use の入れ子")
        vw, vh = self.view
        x, y = svg_length(attrs.get("x"), ref=vw), svg_length(attrs.get("y"), ref=vh)
        tf = compose(tf, (1.0, 0.0, 0.0, 1.0, x, y))
        inherit = {
            k: v
            for k, v in attrs.items()
            if k in SVG_INHERITED or k in ("_opacity", "_filter")
        }
        self.depth += 1
        try:
            if svg_tag(target) in ("symbol", "svg"):
                w = (
                    svg_length(attrs.get("width"), vw, ref=vw)
                    if attrs.get("width")
                    else svg_length(target.get("width"), vw, ref=vw)
                )
                h = (
                    svg_length(attrs.get("height"), vh, ref=vh)
                    if attrs.get("height")
                    else svg_length(target.get("height"), vh, ref=vh)
                )
                vb = svg_numbers(target.get("viewBox"))
                if len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
                    tf = compose(
                        tf,
                        self.viewport(
                            (vb[0], vb[1], vb[2], vb[3]),
                            (0, 0, w, h),
                            target.get("preserveAspectRatio"),
                        ),
                    )
                own = self.own_attrs(target)
                opacity = float(inherit.get("_opacity", "1")) * float(
                    own.pop("opacity", "1")
                )
                inherit.update({k: v for k, v in own.items() if k in SVG_INHERITED})
                inherit["_opacity"] = str(opacity)
                for child in target:
                    if svg_tag(child) and svg_tag(child) not in SVG_SKIP:
                        self.walk(child, inherit, tf)
            else:
                self.walk_target(target, inherit, tf)
        finally:
            self.depth -= 1

    def walk_target(
        self, target: ElementTree.Element, inherit: dict[str, str], tf: Transform
    ) -> None:
        """use の参照先を描く (defs の中にあっても描く)"""
        tag = svg_tag(target)
        if tag in ("linearGradient", "radialGradient", "marker", "", "defs"):
            raise SvgError(f"use の参照先 <{tag}>")
        self.walk(target, inherit, tf)

    # -- 塗り・線 --

    def paint(
        self, value: str, attrs: dict[str, str], bbox: tuple[float, float, float, float]
    ) -> tuple[str | None, float, Gradient | None]:
        """fill / stroke の値を (色, 不透明度, グラデーション) にする"""
        value = value.strip()
        if m := SVG_URL_RE.match(value):
            target = self.ids.get(m.group(1))
            if target is not None and svg_tag(target) in (
                "linearGradient",
                "radialGradient",
            ):
                grad = self.gradient(target, bbox)
                if len(grad.stops) == 1 or all(
                    s[1:] == grad.stops[0][1:] for s in grad.stops
                ):
                    color, alpha = grad.first()
                    return color, alpha, None
                return grad.stops[0][1], 1.0, grad
            if m.group(2).strip():  # url(#...) の後の代わりの色
                return self.paint(m.group(2), attrs, bbox)
            if target is None:
                return None, 1.0, None  # 参照先が無い塗りは描かれない
            raise SvgError("模様の塗り")
        rgba = svg_rgba(value, attrs.get("color"))
        if rgba is None:
            return None, 1.0, None
        return rgba[0], rgba[1], None

    def gradient_attr(self, el: ElementTree.Element, name: str) -> str | None:
        """グラデーションの属性 (href で参照する先から引き継ぐ)"""
        seen = 0
        node: ElementTree.Element | None = el
        while node is not None and seen < 10:
            attrs = svg_attrs(node)
            if name in attrs:
                return attrs[name]
            href = attrs.get("href", "")
            node = self.ids.get(href[1:]) if href.startswith("#") else None
            seen += 1
        return None

    def gradient_stops(self, el: ElementTree.Element) -> list[tuple[float, str, float]]:
        node: ElementTree.Element | None = el
        for _ in range(10):
            if node is None:
                break
            stops = [c for c in node if svg_tag(c) == "stop"]
            if stops:
                out: list[tuple[float, str, float]] = []
                for stop in stops:
                    a = self.own_attrs(stop)
                    off = a.get("offset", "0").strip()
                    pos = float(off[:-1]) / 100 if off.endswith("%") else float(off)
                    pos = min(max(pos, out[-1][0] if out else 0.0), 1.0)
                    rgba = svg_rgba(a.get("stop-color", "black"), a.get("color"))
                    color, alpha = rgba if rgba else ("000000", 0.0)
                    alpha *= float(a.get("stop-opacity", "1"))
                    out.append((pos, color, alpha))
                return out
            href = node.get("href") or node.get(f"{{{XLINK_NS}}}href") or ""
            node = self.ids.get(href[1:]) if href.startswith("#") else None
        raise SvgError("グラデーションの色が無い")

    def gradient(
        self, el: ElementTree.Element, bbox: tuple[float, float, float, float]
    ) -> Gradient:
        """グラデーションを、図形 (SVG の座標で bbox) の塗りにする"""
        stops = self.gradient_stops(el)
        units = self.gradient_attr(el, "gradientUnits") or "objectBoundingBox"
        gtf = svg_transform(self.gradient_attr(el, "gradientTransform"))
        bx, by, bw, bh = bbox
        bw, bh = bw or 1.0, bh or 1.0
        user = units == "userSpaceOnUse"

        def coord(name: str, default: str, ref: float) -> float:
            value = self.gradient_attr(el, name) or default
            if user:
                return svg_length(value, ref=ref)
            value = value.strip()
            return float(value[:-1]) / 100 if value.endswith("%") else float(value)

        def unit(p: Point) -> Point:
            """図形の枠の中の割合 (0〜1) にする"""
            p = apply(gtf, p)
            if user:
                return (p[0] - bx) / bw, (p[1] - by) / bh
            return p

        vw, vh = self.view
        if svg_tag(el) == "linearGradient":
            p1 = unit((coord("x1", "0%", vw), coord("y1", "0%", vh)))
            p2 = unit((coord("x2", "100%", vw), coord("y2", "0%", vh)))
            dx, dy = p2[0] - p1[0], p2[1] - p1[1]
            if dx == 0 and dy == 0:
                return Gradient("linear", [stops[-1]])
            theta = math.atan2(dy, dx)
            cos, sin = math.cos(theta), math.sin(theta)
            half = (abs(cos) + abs(sin)) / 2

            def proj(p: Point) -> float:
                return ((p[0] - 0.5) * cos + (p[1] - 0.5) * sin + half) / (2 * half)

            return Gradient(
                "linear",
                remap_stops(stops, proj(p1), proj(p2)),
                angle=math.degrees(theta) % 360,
            )
        diag = math.hypot(vw, vh) / math.sqrt(2)
        cx, cy = unit((coord("cx", "50%", vw), coord("cy", "50%", vh)))
        r = coord("r", "50%", diag)
        if user:
            r /= math.sqrt(bw * bh)
        r *= math.sqrt(abs(gtf[0] * gtf[3] - gtf[1] * gtf[2]))
        # PowerPoint の円のグラデーションは、真ん中から図形の枠のいちばん遠い角までが 0〜1
        far = max(math.hypot(px - cx, py - cy) for px in (0, 1) for py in (0, 1))
        return Gradient("radial", remap_stops(stops, 0.0, r / far), center=(cx, cy))

    def shadow(self, attrs: dict[str, str], tf: Transform) -> tuple | None:
        """filter の影を (横のずれ, 縦のずれ, ぼかし, 色, 不透明度) にする (スライドの px)"""
        value = attrs.get("_filter", "none").strip()
        if value == "none":
            return None
        m = SVG_URL_RE.match(value)
        el = self.ids.get(m.group(1)) if m else None
        if el is None or svg_tag(el) != "filter":
            raise SvgError(f"filter {value}")
        dx = dy = blur = 0.0
        color, alpha = "000000", 1.0
        found = False
        allowed = {
            "feDropShadow",
            "feGaussianBlur",
            "feOffset",
            "feFlood",
            "feComposite",
            "feMerge",
            "feMergeNode",
            "feBlend",
            "feColorMatrix",
            "feComponentTransfer",
            "feFuncA",
            "feFuncR",
            "feFuncG",
            "feFuncB",
        }
        for node in el.iter():
            tag = svg_tag(node)
            if node is el or not tag:
                continue
            if tag not in allowed:
                raise SvgError(f"filter の <{tag}>")
            a = svg_attrs(node)
            if tag == "feDropShadow":
                found = True
                dx, dy = float(a.get("dx", "2")), float(a.get("dy", "2"))
                blur = (svg_numbers(a.get("stdDeviation")) or [2.0])[0]
                rgba = svg_rgba(a.get("flood-color", "black"))
                color = rgba[0] if rgba else "000000"
                alpha = float(a.get("flood-opacity", "1")) * (rgba[1] if rgba else 0)
            elif tag == "feGaussianBlur":
                blur = (svg_numbers(a.get("stdDeviation")) or [0.0])[0]
            elif tag == "feOffset":
                found = True
                dx, dy = float(a.get("dx", "0")), float(a.get("dy", "0"))
            elif tag == "feFlood":
                rgba = svg_rgba(a.get("flood-color", "black"))
                opacity = float(a.get("flood-opacity", "1")) * (rgba[1] if rgba else 0)
                if (
                    opacity > 0
                ):  # 透明な塗り (Figma の BackgroundImageFix) は影の色ではない
                    color = rgba[0] if rgba else "000000"
                    alpha = opacity
            elif tag == "feFuncA" and a.get("type") == "linear":
                alpha *= float(a.get("slope", "1"))
            elif tag == "feColorMatrix" and a.get("type", "matrix") == "matrix":
                values = svg_numbers(a.get("values"))
                # 不透明度を 1 より大きくする行列 (Figma の hardAlpha) は影の濃さではない
                if len(values) == 20 and values[18] <= 1:
                    alpha = values[18]
                    if any(values[i] for i in (4, 9, 14)):  # 色を決める行列
                        color = "".join(
                            f"{round(min(max(values[i], 0), 1) * 255):02X}"
                            for i in (4, 9, 14)
                        )
        if not found:
            raise SvgError("影ではない filter")
        s = tf_scale(tf)
        # SVG は座標の向きでずれるので、変形を当てたずれにする
        sdx, sdy = apply((tf[0], tf[1], tf[2], tf[3], 0.0, 0.0), (dx, dy))
        return sdx, sdy, blur * 2 * s, color, min(max(alpha, 0.0), 1.0)

    def style(
        self,
        attrs: dict[str, str],
        tf: Transform,
        fill_default: str,
        bbox: tuple[float, float, float, float],
    ) -> Geom:
        opacity = float(attrs.get("_opacity", "1"))
        fill, fill_a, fill_grad = self.paint(
            attrs.get("fill", fill_default), attrs, bbox
        )
        stroke, stroke_a, stroke_grad = self.paint(
            attrs.get("stroke", "none"), attrs, bbox
        )
        if stroke_grad:
            stroke, stroke_a = stroke_grad.first()
        sw = svg_length(
            attrs.get("stroke-width"), 1.0, ref=math.hypot(*self.view) / 1.414
        )
        dash_values = svg_numbers(attrs.get("stroke-dasharray", "none"))
        if len(dash_values) % 2:
            dash_values *= 2
        dash = any(dash_values) and all(v >= 0 for v in dash_values)
        cap = {"round": "rnd", "square": "sq"}.get(
            attrs.get("stroke-linecap", "butt").strip(), "flat"
        )
        join = attrs.get("stroke-linejoin", "miter").strip()
        return Geom(
            "rect",
            0,
            0,
            0,
            0,
            fill=fill,
            stroke=stroke if sw > 0 else None,
            stroke_w=sw * tf_scale(tf),
            dash=dash,
            dash_pattern=[v / sw for v in dash_values] if dash and sw else [],
            cap=cap,
            join=join if join in ("round", "bevel") else "miter",
            fill_alpha=opacity * fill_a * float(attrs.get("fill-opacity", "1")),
            stroke_alpha=opacity * stroke_a * float(attrs.get("stroke-opacity", "1")),
            fill_grad=fill_grad,
            shadow=self.shadow(attrs, tf),
        )

    # -- 図形 --

    def box(self, tag: str, attrs: dict[str, str], tf: Transform) -> None:
        vw, vh = self.view
        diag = math.hypot(vw, vh) / math.sqrt(2)
        if tag == "rect":
            x, y = (
                svg_length(attrs.get("x"), ref=vw),
                svg_length(attrs.get("y"), ref=vh),
            )
            w = svg_length(attrs.get("width"), ref=vw)
            h = svg_length(attrs.get("height"), ref=vh)
            rx_attr, ry_attr = attrs.get("rx"), attrs.get("ry")
            rx = svg_length(rx_attr or ry_attr, ref=vw) if (rx_attr or ry_attr) else 0.0
            ry = svg_length(ry_attr or rx_attr, ref=vh) if (rx_attr or ry_attr) else 0.0
            rx, ry = min(max(rx, 0.0), w / 2), min(max(ry, 0.0), h / 2)
        else:
            cx = svg_length(attrs.get("cx"), ref=vw)
            cy = svg_length(attrs.get("cy"), ref=vh)
            if tag == "circle":
                rx = ry = svg_length(attrs.get("r"), ref=diag)
            else:
                rx = svg_length(attrs.get("rx"), ref=vw)
                ry = svg_length(attrs.get("ry"), ref=vh)
                if attrs.get("rx") is None or attrs.get("ry") is None:
                    rx = ry = rx or ry
            x, y, w, h = cx - rx, cy - ry, 2 * rx, 2 * ry
        if w <= 0 or h <= 0:
            return
        g = self.style(attrs, tf, "black", (x, y, w, h))
        decomposed = tf_rotation(tf)
        round_rect = tag == "rect" and abs(rx - ry) <= 0.5 and rx > 0
        if decomposed is None or (tag == "rect" and rx > 0 and not round_rect):
            # 斜めにする変形・縦横で違う角の丸みは、自由な形 (フリーフォーム) にする
            if tag == "rect":
                cmds = rect_path(x, y, w, h, rx, ry)
            else:
                cmds = ellipse_path(x + w / 2, y + h / 2, w / 2, h / 2)
            g.kind = "path"
            g.name = "図形"
            g.path = transform_path(cmds, tf)
            self.rotate_gradient(g, tf)
            self.items.append(g)
            return
        sx, sy, angle = decomposed
        sy = abs(sy)
        angle = normalize_angle(angle)
        center = apply(tf, (x + w / 2, y + h / 2))
        sw, sh = w * sx, h * sy
        if abs(abs(angle) - 90) < 0.01:  # 90 度回した図形は、縦横を入れ替えて回さない
            if g.fill_grad:
                g.fill_grad.angle += angle
            sw, sh, angle = sh, sw, 0.0
        elif abs(abs(angle) - 180) < 0.01:
            angle = 0.0
            if g.fill_grad:
                g.fill_grad.angle += 180
        g.kind = "rect" if tag == "rect" else "ellipse"
        g.name = "四角形" if tag == "rect" else "円"
        if round_rect:
            g.kind = "roundRect"
            g.radius = min(rx * (sx + sy) / 2, sw / 2, sh / 2)
        g.x, g.y, g.w, g.h = center[0] - sw / 2, center[1] - sh / 2, sw, sh
        g.rot = angle
        self.items.append(g)

    @staticmethod
    def rotate_gradient(g: Geom, tf: Transform) -> None:
        """自由な形にした図形のグラデーションの向きを、変形の回転に合わせる"""
        if g.fill_grad and g.fill_grad.kind == "linear":
            g.fill_grad.angle += math.degrees(math.atan2(tf[1], tf[0]))

    def lines(self, tag: str, attrs: dict[str, str], tf: Transform) -> None:
        vw, vh = self.view
        if tag == "line":
            pts = [
                (
                    svg_length(attrs.get("x1"), ref=vw),
                    svg_length(attrs.get("y1"), ref=vh),
                ),
                (
                    svg_length(attrs.get("x2"), ref=vw),
                    svg_length(attrs.get("y2"), ref=vh),
                ),
            ]
            cmds = [("M", [pts[0]]), ("L", [pts[1]])]
        elif tag in ("polyline", "polygon"):
            values = svg_numbers(attrs.get("points"))
            pts = list(zip(values[0::2], values[1::2]))
            if len(pts) < 2:
                return
            cmds = [("M", [pts[0]])] + [("L", [p]) for p in pts[1:]]
            if tag == "polygon":
                cmds.append(("Z", []))
        else:
            cmds = parse_path(attrs.get("d", ""))
            if not cmds:
                return
        all_pts = [p for _, ps in cmds for p in ps]
        xs, ys = [p[0] for p in all_pts], [p[1] for p in all_pts]
        bbox = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        closed = any(c == "Z" for c, _ in cmds)
        g = self.style(attrs, tf, "none" if tag == "line" else "black", bbox)
        g.kind = "line" if tag == "line" else "path"
        g.name = "線" if tag in ("line", "polyline") or not closed else "図形"
        g.path = transform_path(cmds, tf)
        self.rotate_gradient(g, tf)
        if tag == "line":
            g.fill = None
            g.fill_grad = None
        sw_svg = svg_length(attrs.get("stroke-width"), 1.0)
        for key, end in (("marker-start", "head"), ("marker-end", "tail")):
            m = SVG_URL_RE.match(attrs.get(key, ""))
            if m and m.group(1) in self.markers and g.stroke:
                marker = self.markers[m.group(1)]
                ratio = (
                    marker.width
                    if marker.stroke_units
                    else marker.width / max(sw_svg, 0.1)
                )
                setattr(g, end, arrow_size(ratio))
                setattr(g, end + "_type", marker.kind)
        self.items.append(g)
        m = SVG_URL_RE.match(attrs.get("marker-mid", ""))
        if m and m.group(1) in self.markers:
            self.mid_markers(g, self.markers[m.group(1)], sw_svg * tf_scale(tf))

    def mid_markers(self, g: Geom, marker: SvgMarker, stroke_w: float) -> None:
        """marker-mid (線の途中の頂点の印) は、丸の印だけを小さな円にして置く"""
        if marker.kind != "oval":
            raise SvgError("marker-mid の形")
        size = marker.width * (stroke_w if marker.stroke_units else 1.0)
        for _, pts in g.path[1:-1]:
            if not pts:
                continue
            px, py = pts[-1]
            dot = Geom(
                "ellipse",
                px - size / 2,
                py - size / 2,
                size,
                size,
                fill=g.stroke,
                fill_alpha=g.stroke_alpha,
                name="円",
            )
            self.items.append(dot)

    def image(self, attrs: dict[str, str], tf: Transform) -> None:
        vw, vh = self.view
        x, y = svg_length(attrs.get("x"), ref=vw), svg_length(attrs.get("y"), ref=vh)
        href = attrs.get("href", "").strip()
        data, suffix = self.image_data(href)
        iw, ih = image_size_from_bytes(data, suffix)
        w = svg_length(attrs.get("width"), iw, ref=vw)
        h = svg_length(attrs.get("height"), ih, ref=vh)
        if w <= 0 or h <= 0:
            return
        par = (attrs.get("preserveAspectRatio") or "xMidYMid meet").split()
        crop = (0.0, 0.0, 0.0, 0.0)
        if par[0] != "none":
            if len(par) > 1 and par[1] == "slice":
                crop = cover_crop(iw, ih, w, h)
            else:
                x, y, w, h = contain(x, y, w, h, iw, ih, upscale=True)
        decomposed = tf_rotation(tf)
        if decomposed is None:
            raise SvgError("斜めにした画像")
        sx, sy, angle = decomposed
        center = apply(tf, (x + w / 2, y + h / 2))
        sw, sh = w * sx, h * abs(sy)
        pic = Picture(
            center[0] - sw / 2,
            center[1] - sh / 2,
            sw,
            sh,
            Path(f"image{suffix}"),
            crop=crop,
            name="画像",
            data=data,
            rot=normalize_angle(angle),
            alpha=float(attrs.get("_opacity", "1")),
        )
        self.items.append(pic)

    def image_data(self, href: str) -> tuple[bytes, str]:
        """image の href の中身と拡張子 (data: URL か、SVG のファイルからの相対パス)"""
        if m := re.match(r"data:image/(png|jpeg|jpg|gif);base64,(.*)$", href, re.S):
            suffix = "." + m.group(1).replace("jpeg", "jpg")
            try:
                return base64.b64decode(re.sub(r"\s+", "", m.group(2))), suffix
            except ValueError as e:
                raise SvgError("画像の data: URL") from e
        if not href or re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I):
            raise SvgError(f"画像 {href[:40]}")
        path = Path(unescape(href))
        if not path.is_absolute() and self.base_dir is not None:
            path = self.base_dir / path
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif"):
            raise SvgError(f"画像 {href}")
        if not path.is_file():
            raise SvgError(f"画像がありません {href}")
        return path.read_bytes(), path.suffix.lower()

    def foreign_object(
        self, el: ElementTree.Element, attrs: dict[str, str], tf: Transform
    ) -> None:
        """foreignObject の HTML の文字 (Mermaid・draw.io のラベルなど) を、枠の真ん中に置いた
        文字にする。文字だけの HTML (div・span・p・b・br など) に限る"""
        inline = {
            "div",
            "span",
            "p",
            "b",
            "strong",
            "i",
            "em",
            "u",
            "br",
            "font",
            "label",
        }
        lines: list[list[Run]] = [[]]
        size = svg_length(attrs.get("font-size"), 16.0, ref=16.0)
        color = attrs.get("color") or attrs.get("fill") or "black"

        def visit(
            node: ElementTree.Element, bold: bool, italic: bool, col: str
        ) -> None:
            nonlocal size
            tag = node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""
            if node is not el and tag not in inline:
                raise SvgError(f"foreignObject の <{tag}>")
            css = css_declarations(node.get("style", ""))
            if "font-size" in css:
                try:
                    size = svg_length(css["font-size"], size, size)
                except SvgError:
                    pass
            weight = css.get("font-weight", "")
            bold = (
                bold
                or tag in ("b", "strong")
                or weight in ("bold", "bolder")
                or (weight.isdigit() and int(weight) >= 600)
            )
            italic = italic or tag in ("i", "em") or css.get("font-style") == "italic"
            col = css.get("color") or node.get("color") or col
            if tag == "br":
                lines.append([])
            elif tag in ("div", "p") and lines[-1] and node is not el:
                lines.append([])
            if node.text and tag != "br":
                lines[-1].append(Run(node.text, bold=bold, italic=italic, color=col))
            for child in node:
                visit(child, bold, italic, col)
                if child.tail:
                    lines[-1].append(
                        Run(child.tail, bold=bold, italic=italic, color=col)
                    )

        visit(el, False, False, color)
        texts = []
        for runs in lines:
            for run in runs:
                run.text = re.sub(r"\s+", " ", run.text)
            text = "".join(r.text for r in runs).strip()
            if text:
                texts.append(runs)
        if not texts:
            return
        vw, vh = self.view
        x, y = svg_length(attrs.get("x"), ref=vw), svg_length(attrs.get("y"), ref=vh)
        w = svg_length(attrs.get("width"), 0.0, ref=vw)
        h = svg_length(attrs.get("height"), 0.0, ref=vh)
        line_h = size * SVG_TEXT_LINE
        top = y + h / 2 - line_h * len(texts) / 2
        for i, runs in enumerate(texts):
            base = dict(attrs)
            base["text-anchor"] = "middle"
            baseline = top + i * line_h + SVG_TEXT_BASELINE * size
            line = self.make_line(base, x + w / 2, baseline, size, tf)
            for run in runs:
                rgba = svg_rgba(run.color or "black", attrs.get("color"))
                run.color = rgba[0] if rgba else None
                if run.color == line.color:
                    run.color = None
            runs[0].text = runs[0].text.lstrip()
            runs[-1].text = runs[-1].text.rstrip()
            line.runs = [r for r in runs if r.text]
            self.items.append(line)

    def make_line(
        self, a: dict[str, str], x: float, y: float, size: float, tf: Transform
    ) -> SvgText:
        """SVG の座標 (x, y) を基準点 (ベースライン) にした、文字の 1 行 (中身は空)"""
        angle = text_angle(tf)
        px, py = apply(tf, (x, y))
        color = self.text_color(a.get("fill", "black"), a) or TEXT
        return SvgText(
            px,
            py,
            a.get("text-anchor", "start").strip(),
            size * tf_scale(tf),
            color,
            [],
            rot=normalize_angle(angle),
            local=(x, y),
            tf=tf,
        )

    # -- 文字 --

    @staticmethod
    def fonts(family: str) -> tuple[str | None, str | None]:
        """font-family の先頭の名前から、(英数の字体, 日本語の字体) を決める (既定なら None)"""
        first = family.split(",")[0].strip().strip("'\"").lower()
        if first in MONO_FAMILIES:
            return MONO_FONT, None
        if first in SERIF_FAMILIES:
            return SERIF_FONT, SERIF_EA_FONT
        return None, None

    def text(
        self, el: ElementTree.Element, attrs: dict[str, str], tf: Transform
    ) -> None:
        lines: list[SvgText] = []
        vw, vh = self.view

        def size_of(a: dict[str, str]) -> float:
            return svg_length(a.get("font-size"), 16.0, ref=16.0)

        def vertical_of(a: dict[str, str]) -> bool:
            mode = a.get("writing-mode", "").strip()
            return mode in ("tb", "tb-rl", "vertical-rl", "vertical-lr")

        def new_line(a: dict[str, str], x: float, y: float) -> SvgText:
            size = size_of(a)
            vertical = vertical_of(a)
            baseline = (
                a.get("dominant-baseline") or a.get("alignment-baseline") or ""
            ).strip()
            shift = {
                "middle": 0.35,
                "central": 0.35,
                "hanging": 0.8,
                "text-before-edge": 0.8,
                "text-top": 0.8,
            }.get(baseline, 0.0)
            angle = text_angle(tf)
            if vertical:
                angle = 0.0  # 縦書きは回さない
            # dominant-baseline の分は、文字の向きに沿って動かす
            px, py = apply(tf, (x, y + shift * size))
            fill = a.get("fill", "black")
            color = self.text_color(fill, a) or TEXT
            line = SvgText(
                px,
                py,
                a.get("text-anchor", "start").strip(),
                size * tf_scale(tf),
                color,
                [],
                rot=normalize_angle(angle),
                vertical=vertical,
                local=(x, y),
                tf=tf,
            )
            lines.append(line)
            return line

        def add(s: str | None, a: dict[str, str]) -> None:
            if not s:
                return
            s = re.sub(r"\s+", " ", s)
            weight = a.get("font-weight", "normal").strip()
            bold = weight in ("bold", "bolder") or (
                weight.isdigit() and int(weight) >= 600
            )
            color = self.text_color(a.get("fill", "black"), a)
            decoration = a.get("text-decoration", "")
            latin, ea = self.fonts(a.get("font-family", ""))
            spacing = a.get("letter-spacing", "normal").strip()
            line = lines[-1]
            line.runs.append(
                Run(
                    s,
                    bold=bold,
                    italic=a.get("font-style", "").strip() in ("italic", "oblique"),
                    color=None if color == line.color else color,
                    underline="underline" in decoration,
                    strike="line-through" in decoration,
                    font=latin,
                    ea_font=ea,
                    spacing=(
                        svg_length(spacing, 0.0, size_of(a)) * tf_scale(tf)
                        if spacing != "normal"
                        else 0.0
                    ),
                )
            )

        def visit(node: ElementTree.Element, a: dict[str, str]) -> None:
            add(node.text, a)
            for child in node:
                tag = svg_tag(child)
                if tag in ("title", "desc", ""):
                    pass
                elif tag == "tspan":
                    ca = dict(a)
                    ca.update(self.own_attrs(child))
                    if ca.get("display", "") == "none":
                        add(child.tail, a)
                        continue
                    if any(k in child.attrib for k in ("x", "y", "dx", "dy")):
                        last = lines[-1]
                        x0, y0 = last.local
                        size = size_of(ca)
                        if "x" not in child.attrib:
                            # 続きの位置: 前の行の始まりから、その文字の幅だけ右
                            x0 += (
                                max_content_width(last.runs, size_of(a))
                                / tf_scale(tf)
                                * (1.0 if last.anchor == "start" else 0.0)
                            )
                        x = [
                            svg_length(v, 0.0, size, vw)
                            for v in (child.get("x") or "")
                            .replace(",", " ")
                            .split()[:1]
                        ] or [x0]
                        y = [
                            svg_length(v, 0.0, size, vh)
                            for v in (child.get("y") or "")
                            .replace(",", " ")
                            .split()[:1]
                        ] or [y0]
                        dx = svg_length(
                            (child.get("dx") or "0").split()[0], 0.0, size, vw
                        )
                        dy = svg_length(
                            (child.get("dy") or "0").split()[0], 0.0, size, vh
                        )
                        new_line(ca, x[0] + dx, y[0] + dy)
                        lines[-1].anchor = ca.get(
                            "text-anchor", a.get("text-anchor", "start")
                        ).strip()
                    visit(child, ca)
                elif tag == "a":
                    visit(child, a)
                else:
                    raise SvgError(f"<text> の中の <{tag}>")
                add(child.tail, a)

        def first(name: str, ref: float) -> float:
            values = (attrs.get(name) or "0").replace(",", " ").split()
            return svg_length(values[0] if values else "0", 0.0, size_of(attrs), ref)

        x = first("x", vw) + first("dx", vw)
        y = first("y", vh) + first("dy", vh)
        new_line(attrs, x, y)
        visit(el, attrs)
        for line in lines:
            while line.runs and not line.runs[0].text.strip():
                line.runs.pop(0)
            while line.runs and not line.runs[-1].text.strip():
                line.runs.pop()
            if line.runs:
                line.runs[0].text = line.runs[0].text.lstrip()
                line.runs[-1].text = line.runs[-1].text.rstrip()
                self.items.append(line)

    def text_color(self, fill: str, attrs: dict[str, str]) -> str | None:
        """文字の色。グラデーションは最初の色にする"""
        color, _, grad = self.paint(fill, attrs, (0.0, 0.0, 1.0, 1.0))
        return grad.first()[0] if grad else color

    # -- 整える --

    def merge_arrowheads(self) -> None:
        """線の端に置いた三角形 (polygon) を、線の矢じりにする"""
        lines = [
            g
            for g in self.items
            if isinstance(g, Geom)
            and g.stroke
            and g.path
            and not any(c == "Z" for c, _ in g.path)
        ]
        for tri in list(self.items):
            if not (isinstance(tri, Geom) and tri.kind == "path" and tri.fill):
                continue
            pts = [ps[0] for c, ps in tri.path if c in ("M", "L")]
            if len(pts) == 4 and pts[0] == pts[3]:
                pts = pts[:3]
            if len(pts) != 3 or [c for c, _ in tri.path][-1] != "Z":
                continue
            if any(c not in ("M", "L", "Z") for c, _ in tri.path):
                continue
            # 先端は、いちばん短い辺の向かいの頂点
            edges = [
                (math.dist(pts[(i + 1) % 3], pts[(i + 2) % 3]), i) for i in range(3)
            ]
            base_len, tip_i = min(edges)
            tip = pts[tip_i]
            a, b = pts[(tip_i + 1) % 3], pts[(tip_i + 2) % 3]
            base = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            length = math.dist(tip, base)
            if length == 0:
                continue
            ux, uy = (tip[0] - base[0]) / length, (tip[1] - base[1]) / length
            for line in lines:
                if line.stroke != tri.fill:
                    continue
                for end in ("tail", "head"):
                    if getattr(line, end):
                        continue
                    i_end, i_prev = (-1, -2) if end == "tail" else (0, 1)
                    if len(line.path) < 2 or line.path[i_end][0] not in ("M", "L"):
                        continue
                    if end == "head" and line.path[1][0] not in ("L",):
                        continue
                    p = line.path[i_end][1][-1]
                    q = line.path[i_prev][1][-1]
                    seg = math.dist(p, q)
                    if seg == 0 or math.dist(p, base) > 0.6 * length + line.stroke_w:
                        continue
                    if ((p[0] - q[0]) * ux + (p[1] - q[1]) * uy) / seg < 0.95:
                        continue
                    line.path[i_end] = (line.path[i_end][0], [tip])
                    setattr(line, end, arrow_size(base_len / max(line.stroke_w, 0.1)))
                    self.items.remove(tri)
                    break
                else:
                    continue
                break

    def text_mid(self, t: SvgText, g: Geom) -> Point:
        """文字の行の真ん中を、図形 g を回す前の位置で表したもの"""
        bx, by, bw, bh = t.box()
        center = (bx + bw / 2, by + bh / 2)
        gx, gy, gw, gh = self.bbox(g)
        return rotate_point(center, (gx + gw / 2, gy + gh / 2), -g.rot)

    def place_texts(self) -> None:
        """箱 (四角・円・閉じた形) の中にある文字を、その図形の文字にする"""
        cx, cy, cw, ch = self.canvas
        for item in list(self.items):
            if not isinstance(item, SvgText) or item.vertical:
                continue
            best: Geom | None = None
            index = self.items.index(item)
            tx0, ty0, tx1, ty1 = self.item_bounds(item)
            for gi, g in enumerate(self.items[:index]):
                if not isinstance(g, Geom) or g.kind == "line":
                    continue
                # 図形と文字の間に描く図形が文字に重なるなら、図形の文字にすると重なりの順が
                # 変わり (文字が下になって隠れる)、見た目が変わるので付けない
                if any(
                    self.overlaps(self.item_bounds(o), (tx0, ty0, tx1, ty1))
                    for o in self.items[gi + 1 : index]
                    if not isinstance(o, SvgText)
                ):
                    continue
                if g.kind == "path" and not any(c == "Z" for c, _ in g.path):
                    continue
                if not (g.fill or g.stroke):
                    continue
                if abs(normalize_angle(item.rot - g.rot)) > 0.5:
                    continue
                gx, gy, gw, gh = self.bbox(g)
                if gw * gh >= 0.9 * cw * ch:  # 図全体の背景には付けない
                    continue
                mid_x, mid_y = self.text_mid(item, g)
                mid_y += (SVG_TEXT_BASELINE - SVG_TEXT_LINE / 2 - 0.35) * item.size
                if not (gx <= mid_x <= gx + gw and gy <= mid_y <= gy + gh):
                    continue
                if item.width > gw + 1:
                    continue
                others = self.texts.get(id(g), [])
                if others and (
                    others[0].anchor != item.anchor
                    or abs(
                        self.anchor_local(others[0], g)[0]
                        - self.anchor_local(item, g)[0]
                    )
                    > 1
                ):
                    continue
                if best is None or gw * gh < self.bbox(best)[2] * self.bbox(best)[3]:
                    best = g
            if best is not None:
                self.texts.setdefault(id(best), []).append(item)
                self.items.remove(item)

    @staticmethod
    def overlaps(
        a: tuple[float, float, float, float], b: tuple[float, float, float, float]
    ) -> bool:
        return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]

    def anchor_local(self, t: SvgText, g: Geom) -> Point:
        """文字の基準点を、図形 g を回す前の位置で表したもの"""
        gx, gy, gw, gh = self.bbox(g)
        return rotate_point((t.x, t.y), (gx + gw / 2, gy + gh / 2), -g.rot)

    @staticmethod
    def bbox(g: Geom) -> tuple[float, float, float, float]:
        if g.kind in ("line", "path"):
            pts = [p for _, ps in g.path for p in ps]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        return g.x, g.y, g.w, g.h

    def finish(self, g: Geom) -> None:
        """図形の位置を決め、中の文字を段落にする"""
        lines = sorted(
            self.texts.get(id(g), []), key=lambda t: self.anchor_local(t, g)[1]
        )
        anchors = [self.anchor_local(t, g) for t in lines]
        if g.kind in ("line", "path"):
            g.x, g.y, g.w, g.h = self.bbox(g)
            if g.kind == "line":
                (x1, y1), (x2, y2) = g.path[0][1][0], g.path[-1][1][-1]
                g.flip_h, g.flip_v = x2 < x1, y2 < y1
            g.path = [(c, [(p[0] - g.x, p[1] - g.y) for p in ps]) for c, ps in g.path]
        if not lines:
            return
        first = lines[0]
        fx, fy = anchors[0]
        # 楕円・角の丸い四角は、PowerPoint が図形の内側に文字の枠を取るので、その分を引く
        if g.kind == "ellipse":
            pre_x, pre_y = (
                g.w * (1 - math.sqrt(0.5)) / 2,
                g.h * (1 - math.sqrt(0.5)) / 2,
            )
        elif g.kind == "roundRect":
            pre_x = pre_y = g.radius * (1 - math.sqrt(0.5))
        else:
            pre_x = pre_y = 0.0
        g.align = {"middle": "ctr", "end": "r"}.get(first.anchor, "l")
        if g.align == "ctr":
            d = fx - (g.x + g.w / 2)
            g.inset_l, g.inset_r = max(2 * d, 0.0), max(-2 * d, 0.0)
        elif g.align == "l":
            g.inset_l = max(fx - g.x - pre_x, 0.0)
        else:
            g.inset_r = max(g.x + g.w - fx - pre_x, 0.0)
        g.inset_t = max(fy - SVG_TEXT_BASELINE * first.size - g.y - pre_y, 0.0)
        bottom: float | None = None  # 前の行の下端
        for line, (_, ay) in zip(lines, anchors):
            para = line.para(g.align)
            top = ay - SVG_TEXT_BASELINE * line.size
            if bottom is not None:
                para.space_before = max(top - bottom, 0.0)
                top = max(top, bottom)
            bottom = top + para.line
            g.paras.append(para)
        inner = g.w - 2 * pre_x - g.inset_l - g.inset_r
        g.wrap = all(t.width <= inner for t in lines)

    def free_text(self, t: SvgText) -> TextBox:
        align = {"middle": "ctr", "end": "r"}.get(t.anchor, "l")
        x, y, w, h = t.box()
        return TextBox(
            x,
            y,
            w,
            h,
            [t.para(align)],
            wrap=False,
            name="テキスト",
            rot=t.rot,
            vert=t.vertical,
        )

    @staticmethod
    def glue(line: Geom, items: list[Geom | TextBox | Picture]) -> None:
        """直線の端が箱の辺の真ん中 (円は上下左右と斜めの 8 か所) にあれば、その箱につなぐ"""
        start = (
            line.x + (line.w if line.flip_h else 0),
            line.y + (line.h if line.flip_v else 0),
        )
        end = (
            line.x + (0 if line.flip_h else line.w),
            line.y + (0 if line.flip_v else line.h),
        )
        for attr, p in (("glue_start", start), ("glue_end", end)):
            best = None
            for g in items:
                if not isinstance(g, Geom) or g.rot:
                    continue
                if g.kind in ("rect", "roundRect"):
                    sites = [
                        (g.x + g.w / 2, g.y),  # 0: 上
                        (g.x, g.y + g.h / 2),  # 1: 左
                        (g.x + g.w / 2, g.y + g.h),  # 2: 下
                        (g.x + g.w, g.y + g.h / 2),  # 3: 右
                    ]
                elif g.kind == "ellipse":
                    # 上から反時計回りに 45 度ずつ (PowerPoint の楕円の接続点の順)
                    cx, cy = g.x + g.w / 2, g.y + g.h / 2
                    sites = [
                        (
                            cx - g.w / 2 * math.sin(math.radians(45 * i)),
                            cy - g.h / 2 * math.cos(math.radians(45 * i)),
                        )
                        for i in range(8)
                    ]
                else:
                    continue
                for idx, site in enumerate(sites):
                    dist = math.dist(p, site)
                    if dist <= SVG_GLUE_DISTANCE and (best is None or dist < best[0]):
                        best = (dist, g, idx)
            if best:
                setattr(line, attr, (best[1], best[2]))


def svg_drawing(
    data: bytes,
    x: float,
    y: float,
    w: float,
    h: float,
    alt: str = "",
    base: Path | None = None,
) -> Drawing:
    """SVG を、PowerPoint の図形のグループにする。できなければ SvgError

    base は、SVG の中の画像 (<image href="...">) の相対パスの基準のフォルダ。
    """
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as e:
        raise SvgError("SVG として読めない") from e
    try:
        items = SvgConverter(root, (x, y, w, h), base).convert()
    except (ValueError, ZeroDivisionError, IndexError) as e:
        raise SvgError(f"数の書き方 ({e})") from e
    if not items:
        raise SvgError("図形が無い")
    return Drawing(x, y, w, h, items, alt)


# ---- レイアウト ----


class Layout:
    """1 枚のスライドを図形に並べる"""

    def __init__(self, base_dir: Path, warn: list[str]) -> None:
        self.base_dir = base_dir
        self.warn = warn
        self.number = 0  # 並べているスライドの番号 (警告に使う)
        # スライドの番号 → 小さくした本文の部分と倍率 ("body" / "left" / "right")
        self.fits: dict[int, dict[str, float]] = {}

    def resolve(self, src: str) -> Path | None:
        if re.match(r"^[a-z][a-z0-9+.-]*://", src, re.I):
            self.warn.append(f"Web 上の画像は使えません (省きました): {src}")
            return None
        path = Path(unescape(src))
        if not path.is_absolute():
            path = self.base_dir / path
        if not path.is_file():
            self.warn.append(f"画像がありません (省きました): {src}")
            return None
        if path.suffix.lower() not in ACCEPTED_IMAGES:
            self.warn.append(f"この形式の画像は使えません (省きました): {src}")
            return None
        return path

    def figure(
        self, path: Path, x: float, y: float, w: float, h: float, alt: str
    ) -> Shape:
        """本文の画像。SVG の図は PowerPoint の図形にし、できなければ画像のまま入れる"""
        # 仮の画像 (placeholder.svg) は差し替えるものなので、画像のまま (「図の変更」で替えられる)
        if path.suffix.lower() == ".svg" and path.name != "placeholder.svg":
            try:
                return svg_drawing(path.read_bytes(), x, y, w, h, alt, path.parent)
            except SvgError as e:
                self.warn.append(
                    f"SVG の図を PowerPoint の図形にできないので、画像のまま入れました"
                    f" ({e}): {path.name}"
                )
        return Picture(x, y, w, h, path, alt)

    # -- 本文の流し込み --

    def flow(
        self,
        blocks: list[Block],
        x: float,
        y: float,
        w: float,
        ctx: Context,
        shapes: list[Shape],
        first_margin: bool = True,
    ) -> float:
        """ブロックを上から順に並べ (余白は重ねる)、下端の y を返す"""
        box: TextBox | None = None
        prev_bottom: float | None = None
        for index, block in enumerate(blocks):
            top, bottom = block_margins(block, ctx)
            if index == 0 and not first_margin:
                top = 0.0
            gap = top if prev_bottom is None else max(prev_bottom, top)
            block_y = y + gap
            if is_text(block):
                paras, h = text_paras(block, ctx, w)
                if box is None:
                    box = TextBox(x, block_y, w, 0.0, [])
                    shapes.append(box)
                else:
                    paras[0].space_before += gap
                box.paras.extend(paras)
                y = block_y + h
                box.h = y - box.y
            else:
                box = None
                y = block_y + self.place_block(block, x, block_y, w, ctx, shapes)
            prev_bottom = bottom
        return y

    def flow_height(self, blocks: list[Block], w: float, first_margin: bool) -> float:
        """flow で並べたときの高さ (最初のブロックの上の余白から、最後のブロックの下端まで)"""
        if not blocks:
            return 0.0
        return self.flow(blocks, 0.0, 0.0, w, NORMAL, [], first_margin)

    def fit(
        self,
        blocks: list[Block],
        w: float,
        first_margin: bool,
        part: str,
        trailing: float = 0.0,
    ) -> tuple[float, float]:
        """本文の高さに入る最大の倍率と、そのときの高さを返す

        倍率 s は CSS の zoom と同じで、文字・余白・図をすべて s 倍にし、折り返しは
        幅 w / s で行う。入らなければ MIN_FIT の倍率にし、警告を出す。
        trailing は最後の要素の下に数える余白 (これも s 倍になる)。
        """
        avail = BODY_BOTTOM - BODY_TOP

        def height(s: float, width: float = w * FIT_WIDTH) -> float:
            return s * (self.flow_height(blocks, width / s, first_margin) + trailing)

        if not blocks or height(1.0) <= avail + 0.5:
            return 1.0, height(1.0, w)
        steps = round((1.0 - MIN_FIT) / FIT_STEP)
        for k in range(1, steps + 1):
            s = round(1.0 - k * FIT_STEP, 4)
            if height(s) <= avail + 0.5:
                self.fits.setdefault(self.number, {})[part] = s
                return s, height(s, w)
        self.fits.setdefault(self.number, {})[part] = MIN_FIT
        self.warn.append(
            f"スライド {self.number}: 本文が多すぎて、文字を {MIN_FIT:.0%} に"
            "小さくしても入りきりません (上から詰めて、下がはみ出します)"
        )
        return MIN_FIT, height(MIN_FIT, w)

    def flow_fit(
        self,
        blocks: list[Block],
        x: float,
        y: float,
        w: float,
        s: float,
        shapes: list[Shape],
        first_margin: bool,
    ) -> None:
        """flow を倍率 s で行う (幅 w / s で並べてから、(x, y) を中心に s 倍にする)"""
        if s == 1.0:
            self.flow(blocks, x, y, w, NORMAL, shapes, first_margin)
            return
        part: list[Shape] = []
        self.flow(blocks, x, y, w / s, NORMAL, part, first_margin)
        for shape in part:
            scale_shape(shape, x, y, s)
        shapes.extend(part)

    def place_block(
        self,
        block: Block,
        x: float,
        y: float,
        w: float,
        ctx: Context,
        shapes: list[Shape],
    ) -> float:
        """文字以外のブロック (表・画像・引用・コード) を置き、高さを返す"""
        if isinstance(block, Table):
            table = self.table(block, x, y, w, ctx)
            shapes.append(table)
            return sum(table.row_heights) + 1
        if isinstance(block, Image):
            path = self.resolve(block.src)
            if not path:
                return 0.0
            iw, ih = image_size(path)
            scale = min(1.0, w / iw)
            pw, ph = iw * scale, ih * scale
            px = x + (w - pw) / 2 if ctx.center else x
            shapes.append(self.figure(path, px, y, pw, ph, block.alt))
            return ph + 0.335 * ctx.size  # 画像は文字の行に乗るので、下に少しすき間
        if isinstance(block, Quote):
            size, line = ctx.size, ctx.size * ctx.line
            bar, pad = 0.25 * size, size
            h = count_lines(block.runs, size, w - bar - pad) * line
            shapes.append(Rect(x, y, round(bar), h, BORDER, "引用の線"))
            para = Para(block.runs, size, line, QUOTE_COLOR)
            shapes.append(
                TextBox(x + bar + pad, y, w - bar - pad, h, [para], name="引用")
            )
            return h
        if isinstance(block, Code):
            size = ctx.size * 0.85
            line = size * 1.15
            runs = []
            for n, text in enumerate(block.text.split("\n")):
                if n:
                    runs.append(Run("\n"))
                runs.append(Run(text or " ", code=True))
            lines = block.text.count("\n") + 1
            h = lines * line + 32 + 2
            para = Para(runs, size, line, CODE_TEXT)
            shapes.append(
                TextBox(
                    x,
                    y,
                    w,
                    h,
                    [para],
                    inset_t=17,
                    inset_b=17,
                    inset_l=17,
                    inset_r=17,
                    fill=ZEBRA,
                    border=BORDER,
                    name="コード",
                )
            )
            return h
        raise TypeError(block)

    # -- 表 --

    def table(
        self, tbl: Table, x: float, y: float, avail: float, ctx: Context
    ) -> TableShape:
        full = ctx.layout == "table"
        size = 24.0 if full else 22.0
        line = size * 1.5
        pad_x, pad_y = 32.0, (12.0 if full else 8.0)
        rows = [tbl.header, *tbl.rows]
        ncol = len(tbl.header)
        max_w = [0.0] * ncol
        min_w = [0.0] * ncol
        for r, row in enumerate(rows):
            for c, runs in enumerate(row):
                runs = header_runs(runs) if r == 0 else runs
                text_w = max_content_width(runs, size) * WIDTH_SLACK
                max_w[c] = max(max_w[c], text_w + 2 * pad_x + 1)
                min_w[c] = max(min_w[c], min_content_width(runs, size) + 2 * pad_x + 1)
        widths = table_widths(min_w, max_w, avail, full)
        heights = []
        shape_rows = []
        for r, row in enumerate(rows):
            lines = 1
            cells = []
            for c, runs in enumerate(row):
                header = r == 0
                align = tbl.aligns[c] or ("ctr" if header else "l")
                para = Para(
                    runs,
                    size,
                    line,
                    WHITE if header else TEXT,
                    bold=header,
                    align=align,
                )
                measured = header_runs(runs) if header else runs
                inner = widths[c] - 2 * pad_x - 1
                lines = max(lines, count_lines(measured, size, inner))
                fill = ACCENT if header else (ZEBRA if r % 2 == 0 else WHITE)
                cells.append(Cell([para], fill, pad_x, pad_y))
            heights.append(lines * line + 2 * pad_y + 1)
            shape_rows.append(cells)
        return TableShape(x + 0.5, y + 0.5, widths, heights, shape_rows)

    # -- スライド --

    def slide(self, slide: Slide, number: int, total: int) -> PageShapes:
        self.number = number
        if slide.cls.split() and "cover" in slide.cls.split():
            return self.cover(slide)
        shapes: list[Shape] = []
        for bg in slide.backgrounds:
            self.background(bg, shapes)
        line_w = SLIDE_W - 2 * LINE_INSET
        shapes.append(
            Rect(LINE_INSET, HEADER_H - LINE_W, line_w, LINE_W, LINE, "ヘッダーの線")
        )
        shapes.append(
            Rect(LINE_INSET, SLIDE_H - FOOTER_H, line_w, LINE_W, LINE, "フッターの線")
        )
        blocks = list(slide.blocks)
        title_index = next(
            (
                i
                for i, b in enumerate(blocks)
                if isinstance(b, Heading) and b.level == 2
            ),
            None,
        )
        after_title = False
        if title_index is not None:
            title = blocks.pop(title_index)
            assert isinstance(title, Heading)
            after_title = title_index == 0
            para = Para(title.runs, 36, 45, TEXT, bold=True)
            shapes.append(
                TextBox(
                    SIDE, 0, BODY_W, HEADER_H, [para], anchor="ctr", name="タイトル"
                )
            )
        layout = next(
            (
                c
                for c in slide.cls.split()
                if c
                in ("cols", "image-right", "image-left", "table", "image", "center")
            ),
            "",
        )
        # 小見出しがヘッダーのすぐ下 (または本文の最初) なら上の余白を付けない
        first_margin = not (
            blocks and isinstance(blocks[0], Heading) and blocks[0].level == 3
        )
        del after_title
        if layout == "cols":
            self.cols(blocks, shapes, first_margin)
        elif layout in ("image-right", "image-left"):
            self.side_image(blocks, layout, shapes, first_margin)
        elif layout == "center":
            self.center(blocks, shapes)
        elif layout in ("table", "image"):
            self.centered_column(blocks, layout, shapes)
        else:
            s, height = self.fit(blocks, BODY_W, first_margin, "body")
            top = centered_top(height)
            self.flow_fit(blocks, BODY_LEFT, top, BODY_W, s, shapes, first_margin)
        self.footer(slide, number, total, shapes)
        return PageShapes(WHITE, shapes)

    def background(self, bg: Image, shapes: list[Shape]) -> None:
        path = self.resolve(bg.src)
        if not path:
            return
        iw, ih = image_size(path)
        words = bg.alt.split()
        if "contain" in words or "fit" in words:
            x, y, w, h = contain(0, 0, SLIDE_W, SLIDE_H, iw, ih, upscale=True)
            shapes.append(Picture(x, y, w, h, path, name="背景"))
        else:
            crop = cover_crop(iw, ih, SLIDE_W, SLIDE_H)
            shapes.append(Picture(0, 0, SLIDE_W, SLIDE_H, path, crop=crop, name="背景"))

    def cover(self, slide: Slide) -> PageShapes:
        shapes: list[Shape] = []
        for bg in slide.backgrounds:
            self.background(bg, shapes)
        blocks = list(slide.blocks)
        width = SLIDE_W - 2 * COVER_SIDE
        title_index = next(
            (
                i
                for i, b in enumerate(blocks)
                if isinstance(b, Heading) and b.level == 1
            ),
            None,
        )
        if title_index is not None:
            title = blocks.pop(title_index)
            assert isinstance(title, Heading)
            para = Para(title.runs, 56, 72.8, TEXT, bold=True)
            bottom = COVER_TITLE_H - COVER_TITLE_PAD - COVER_LINE
            shapes.append(
                TextBox(
                    COVER_SIDE, 0, width, bottom, [para], anchor="b", name="タイトル"
                )
            )
        shapes.append(
            Rect(
                COVER_SIDE,
                COVER_TITLE_H - COVER_LINE,
                width,
                COVER_LINE,
                TEXT,
                "表紙の線",
            )
        )
        y = COVER_TITLE_H + 28
        paras: list[Para] = []
        for n, block in enumerate(blocks):
            if isinstance(block, Paragraph):
                para = Para(block.runs, 28, 47.6, TEXT)
                paras.append(para)
            elif is_text(block):
                ctx = Context(28, 1.7, TEXT)
                sub, _ = text_paras(block, ctx, width)
                for p in sub:
                    p.color = TEXT
                paras.extend(sub)
        if paras:
            height = SLIDE_H - y
            shapes.append(
                TextBox(COVER_SIDE, y, width, height, paras, name="部署名と日付")
            )
        return PageShapes(WHITE, shapes)

    def footer(
        self, slide: Slide, number: int, total: int, shapes: list[Shape]
    ) -> None:
        top = SLIDE_H - FOOTER_H
        if slide.paginate:
            para = Para(
                [Run(str(number)), Run(f" / {total}")],
                PAGE_NUMBER_SIZE,
                PAGE_NUMBER_SIZE * 1.5,
                MUTED,
                field_slidenum=True,
            )
            shapes.append(
                TextBox(
                    SIDE, top, 400, FOOTER_H, [para], anchor="ctr", name="ページ番号"
                )
            )
        if not slide.footer:
            return
        images = re.findall(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?\s*\)", slide.footer)
        if images:
            right = SLIDE_W - SIDE
            for alt, src in reversed(images):
                path = self.resolve(src)
                if not path:
                    continue
                iw, ih = image_size(path)
                w = LOGO_H * iw / ih
                right -= w
                shapes.append(
                    Picture(
                        right,
                        top + (FOOTER_H - LOGO_H) / 2,
                        w,
                        LOGO_H,
                        path,
                        alt,
                        name="ロゴ",
                    )
                )
            return
        para = Para(parse_inline(slide.footer), 18, 27, MUTED, align="r")
        shapes.append(
            TextBox(SIDE, top, BODY_W, FOOTER_H, [para], anchor="ctr", name="フッター")
        )

    # -- 本文のレイアウト --

    def cols(
        self, blocks: list[Block], shapes: list[Shape], first_margin: bool
    ) -> None:
        h3 = [
            i for i, b in enumerate(blocks) if isinstance(b, Heading) and b.level == 3
        ]
        split = h3[1] if len(h3) >= 2 else len(blocks)
        col_w = (BODY_W - COLS_GAP) / 2
        left, right = blocks[:split], blocks[split:]
        # 2 つのカラムは上端をそろえ、高いほうの高さのかたまりを上下の真ん中に置く
        # (theme.css の column-fill: balance。カラムの最後の余白は数えない)。
        # 入りきらないカラムは、そのカラムだけ文字を小さくする
        s_left, h_left = self.fit(left, col_w, first_margin, "left")
        s_right, h_right = self.fit(right, col_w, False, "right")
        top = centered_top(max(h_left, h_right))
        self.flow_fit(left, BODY_LEFT, top, col_w, s_left, shapes, first_margin)
        if right:
            x = BODY_LEFT + col_w + COLS_GAP
            self.flow_fit(right, x, top, col_w, s_right, shapes, False)

    def side_image(
        self, blocks: list[Block], layout: str, shapes: list[Shape], first_margin: bool
    ) -> None:
        images = [i for i, b in enumerate(blocks) if isinstance(b, Image)]
        text_w = SLIDE_W - 2 * SIDE - IMAGE_W - IMAGE_GAP
        if layout == "image-right":
            text_x, image_x = BODY_LEFT, SLIDE_W - SIDE - IMAGE_W
        else:
            text_x, image_x = SIDE + IMAGE_W + IMAGE_GAP, SIDE
        # 画像が最後なら、テキストの最後のブロックの下の余白も高さに数える
        # (Marp は最後の要素の下の余白を 0 にするが、そのときの最後は画像の段落)
        trailing = 0.0
        if images and blocks[: images[-1]] and images[-1] == len(blocks) - 1:
            trailing = block_margins(blocks[images[-1] - 1], NORMAL)[1]
        if images:
            image = blocks.pop(images[-1])
            assert isinstance(image, Image)
            path = self.resolve(image.src)
            if path:
                iw, ih = image_size(path)
                box = contain(
                    image_x, BODY_TOP, IMAGE_W, BODY_BOTTOM - BODY_TOP, iw, ih
                )
                shapes.append(self.figure(path, *box, image.alt))
        s, height = self.fit(blocks, text_w, first_margin, "body", trailing)
        top = centered_top(height)
        self.flow_fit(blocks, text_x, top, text_w, s, shapes, first_margin)

    def center(self, blocks: list[Block], shapes: list[Shape]) -> None:
        """文字を大きく、上下左右の真ん中に置く (1 つのテキストボックスで、上下の中央ぞろえ)"""
        ctx = Context(34, 1.6, TEXT, center=True, flex=True, layout="center")
        texts = [b for b in blocks if is_text(b)]
        others = [b for b in blocks if not is_text(b)]
        paras: list[Para] = []
        prev_bottom = 0.0
        first_top = 0.0
        for n, block in enumerate(texts):
            top, bottom = block_margins(block, ctx)
            sub, _ = text_paras(block, ctx, BODY_W)
            if n == 0:
                first_top = top
            else:
                sub[0].space_before += prev_bottom + top
            paras.extend(sub)
            prev_bottom = bottom
        if paras:
            shapes.append(
                TextBox(
                    BODY_LEFT,
                    BODY_TOP,
                    BODY_W,
                    BODY_BOTTOM - BODY_TOP,
                    paras,
                    anchor="ctr",
                    inset_t=first_top,
                    name="本文",
                )
            )
        if others:  # 表や画像は、文字の下に並べる (このレイアウトでは使わない想定)
            self.flow(others, BODY_LEFT, BODY_TOP, BODY_W, NORMAL, shapes)

    def centered_column(
        self, blocks: list[Block], layout: str, shapes: list[Shape]
    ) -> None:
        """table / image: 本文を縦に並べ、全体を上下の真ん中に置く (余白は重ねない)

        image は本文の余白を狭くし、SVG の図は枠いっぱいに拡大する (theme.css と同じ)
        """
        ctx = Context(26, 1.5, TEXT, center=True, flex=True, layout=layout)
        if layout == "image":
            left, width = IMAGE_BODY_LEFT, IMAGE_BODY_W
            body_top, body_bottom = IMAGE_BODY_TOP, IMAGE_BODY_BOTTOM
        else:
            left, width, body_top, body_bottom = (
                BODY_LEFT,
                BODY_W,
                BODY_TOP,
                BODY_BOTTOM,
            )
        avail = body_bottom - body_top
        items: list[tuple[Block, float, float, float]] = []  # (ブロック, 上, 高さ, 下)
        image_index = None
        for n, block in enumerate(blocks):
            top, bottom = block_margins(block, ctx)
            if n == len(blocks) - 1:
                bottom = 0.0  # 最後の要素の下の余白は無し
            if isinstance(block, Image) and layout == "image" and image_index is None:
                image_index = n
                top = bottom = 0.0
                h = 0.0
            elif is_text(block):
                _, h = text_paras(block, ctx, width)
            elif isinstance(block, Table):
                tbl = self.table(block, 0, 0, width, ctx)
                h = sum(tbl.row_heights) + 1
            else:
                h = self.place_block(block, 0, 0, width, ctx, [])
            items.append((block, top, h, bottom))
        used = sum(t + h + b for _, t, h, b in items)
        if image_index is not None:
            block, t, _, b = items[image_index]
            items[image_index] = (block, t, max(avail - used, 0.0), b)
            used = avail
        y = body_top + (avail - used) / 2
        for block, top, h, bottom in items:
            y += top
            if isinstance(block, Image) and layout == "image":
                path = self.resolve(block.src)
                if path:
                    iw, ih = image_size(path)
                    svg = path.suffix.lower() == ".svg"
                    box = contain(left, y, width, h, iw, ih, upscale=svg)
                    shapes.append(self.figure(path, *box, block.alt))
            elif is_text(block):
                paras, _ = text_paras(block, ctx, width)
                shapes.append(TextBox(left, y, width, h, paras))
            elif isinstance(block, Table):
                shapes.append(self.table(block, left, y, width, ctx))
            else:
                self.place_block(block, left, y, width, ctx, shapes)
            y += h + bottom


def scale_para(para: Para, s: float) -> None:
    for run in para.runs:
        run.spacing *= s
    para.size *= s
    para.line *= s
    para.space_before *= s
    para.space_after *= s
    para.mar_l *= s
    para.indent *= s


def scale_shape(shape: Shape | Geom, ox: float, oy: float, s: float) -> None:
    """図形を (ox, oy) を中心に s 倍にする (CSS の zoom と同じく、文字・線・余白も)"""
    shape.x = ox + (shape.x - ox) * s
    shape.y = oy + (shape.y - oy) * s
    if isinstance(shape, TableShape):
        shape.col_widths = [w * s for w in shape.col_widths]
        shape.row_heights = [h * s for h in shape.row_heights]
        for row in shape.rows:
            for cell in row:
                cell.pad_x *= s
                cell.pad_y *= s
                for para in cell.paras:
                    scale_para(para, s)
        return
    shape.w *= s
    shape.h *= s
    if isinstance(shape, TextBox):
        shape.inset_t *= s
        shape.inset_b *= s
        shape.inset_l *= s
        shape.inset_r *= s
        for para in shape.paras:
            scale_para(para, s)
    elif isinstance(shape, Geom):
        shape.stroke_w *= s
        shape.radius *= s
        if shape.shadow:
            dx, dy, blur, color, alpha = shape.shadow
            shape.shadow = (dx * s, dy * s, blur * s, color, alpha)
        shape.inset_l *= s
        shape.inset_r *= s
        shape.inset_t *= s
        shape.path = [
            (op, [(px * s, py * s) for px, py in pts]) for op, pts in shape.path
        ]
        for para in shape.paras:
            scale_para(para, s)
    elif isinstance(shape, Drawing):
        for item in shape.items:
            scale_shape(item, ox, oy, s)


def centered_top(height: float) -> float:
    """高さ height の本文を、ヘッダーとフッターの間の上下の真ん中に置いたときの上端。
    入りきらないときは上から詰める (theme.css の place-content: safe center)"""
    return BODY_TOP + max(BODY_BOTTOM - BODY_TOP - height, 0.0) / 2


def header_runs(runs: list[Run]) -> list[Run]:
    """見出しの行 (th) は太字"""
    return [replace(r, bold=True) for r in runs]


def table_widths(
    min_w: list[float], max_w: list[float], avail: float, full: bool
) -> list[float]:
    """表の列の幅 (ブラウザの table-layout: auto と同じ考え方)

    - 全部の列が最大の幅で収まるとき: そのまま (full なら幅いっぱいまで比例して広げる)
    - 収まらないとき: 最小の幅から、残りを (最大 - 最小) に比例して配る
    """
    total_max, total_min = sum(max_w), sum(min_w)
    if total_max <= avail:
        if full and total_max > 0:
            return [w * avail / total_max for w in max_w]
        return list(max_w)
    if total_min >= avail:
        return list(min_w)
    extra = (avail - total_min) / (total_max - total_min)
    return [lo + (hi - lo) * extra for lo, hi in zip(min_w, max_w)]


# ---- PPTX (Office Open XML) を書く ----

NS = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
)
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
SVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
SLIDENUM_FIELD_ID = "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}"
INVALID_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def emu(px: float) -> int:
    return round(px * EMU_PER_PX)


def pt100(px: float) -> int:
    """px を 1/100 pt にする (文字の大きさ・行の高さ・段落の間隔)"""
    return round(px * 75)


def esc(text: str) -> str:
    text = INVALID_XML_RE.sub("", text)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def png_1x1() -> bytes:
    """SVG を表示できないソフト向けの代わりの画像 (透明な 1x1 の PNG)"""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00\x00")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


class Package:
    """PPTX の中のファイル (部品) を集めて zip に書く"""

    def __init__(self) -> None:
        self.parts: dict[str, bytes] = {}
        self.overrides: dict[str, str] = {}
        self.media: dict[Path, str] = {}  # 画像のパス -> 部品名
        self.fallback: str | None = None

    def add(
        self, name: str, data: str | bytes, content_type: str | None = None
    ) -> None:
        self.parts[name] = data.encode("utf-8") if isinstance(data, str) else data
        if content_type:
            self.overrides[name] = content_type

    def add_media(self, path: Path) -> str:
        if path not in self.media:
            ext = path.suffix.lower()
            ext = ".jpeg" if ext == ".jpg" else ext
            name = f"ppt/media/image{len(self.media) + 1}{ext}"
            self.add(name, path.read_bytes())
            self.media[path] = name
        return self.media[path]

    def add_media_bytes(self, data: bytes, suffix: str) -> str:
        """中身から画像を入れる (同じ中身は 1 つにまとめる)"""
        key = Path(f"<data>/{hashlib.sha1(data).hexdigest()}{suffix}")
        if key not in self.media:
            ext = ".jpeg" if suffix.lower() == ".jpg" else suffix.lower()
            name = f"ppt/media/image{len(self.media) + 1}{ext}"
            self.add(name, data)
            self.media[key] = name
        return self.media[key]

    def fallback_png(self) -> str:
        if not self.fallback:
            self.fallback = "ppt/media/fallback.png"
            self.add(self.fallback, png_1x1())
        return self.fallback

    def content_types(self) -> str:
        defaults = {
            "rels": "application/vnd.openxmlformats-package.relationships+xml",
            "xml": "application/xml",
        }
        for name in self.parts:
            ext = name.rsplit(".", 1)[-1]
            if ext in ("svg", "png", "jpeg", "gif"):
                defaults[ext] = ACCEPTED_IMAGES["." + ext]
        items = [
            f'<Default Extension="{e}" ContentType="{t}"/>' for e, t in defaults.items()
        ]
        items += [
            f'<Override PartName="/{n}" ContentType="{t}"/>'
            for n, t in self.overrides.items()
        ]
        return (
            XML_HEAD
            + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            + "".join(items)
            + "</Types>"
        )

    def write(self, path: Path) -> None:
        tmp = path.with_name(path.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", self.content_types())
            for name, data in self.parts.items():
                zf.writestr(name, data)
        tmp.replace(path)


def rels_xml(rels: list[tuple[str, str, str]]) -> str:
    """(Id, 種類, 行き先) の一覧を .rels の XML にする"""
    items = []
    for rid, kind, target in rels:
        mode = ' TargetMode="External"' if kind == "hyperlink" else ""
        kind_uri = kind if kind.startswith("http") else f"{DOC_REL}/{kind}"
        items.append(
            f'<Relationship Id="{rid}" Type="{kind_uri}" Target="{esc(target)}"{mode}/>'
        )
    return (
        XML_HEAD
        + f'<Relationships xmlns="{REL_NS}">'
        + "".join(items)
        + "</Relationships>"
    )


class SlideWriter:
    """1 枚のスライドの XML を作る"""

    def __init__(self, package: Package) -> None:
        self.package = package
        self.rels: list[tuple[str, str, str]] = [
            ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")
        ]
        self.next_id = 2

    def rel(self, kind: str, target: str) -> str:
        for rid, k, t in self.rels:
            if k == kind and t == target:
                return rid
        rid = f"rId{len(self.rels) + 1}"
        self.rels.append((rid, kind, target))
        return rid

    def shape_id(self) -> int:
        self.next_id += 1
        return self.next_id - 1

    def xml(self, page: PageShapes) -> str:
        body = "".join(self.shape(s) for s in page.shapes)
        return (
            XML_HEAD
            + f"<p:sld {NS}><p:cSld>"
            + f'<p:bg><p:bgPr><a:solidFill><a:srgbClr val="{page.background}"/></a:solidFill>'
            + "<a:effectLst/></p:bgPr></p:bg>"
            + '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            + '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            + '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            + body
            + "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
        )

    def shape(self, s: Shape) -> str:
        if isinstance(s, TextBox):
            return self.textbox(s)
        if isinstance(s, Picture):
            return self.picture(s)
        if isinstance(s, Rect):
            return self.rect(s)
        if isinstance(s, Drawing):
            return self.drawing(s)
        return self.table(s)

    @staticmethod
    def xfrm(
        x: float, y: float, w: float, h: float, tag: str = "a:xfrm", rot: float = 0.0
    ) -> str:
        angle = f' rot="{round(rot % 360 * 60000)}"' if rot % 360 else ""
        return (
            f'<{tag}{angle}><a:off x="{emu(x)}" y="{emu(y)}"/>'
            f'<a:ext cx="{max(emu(w), 0)}" cy="{max(emu(h), 0)}"/></{tag}>'
        )

    def rect(self, s: Rect) -> str:
        sid = self.shape_id()
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{esc(s.name)} {sid}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            f"<p:spPr>{self.xfrm(s.x, s.y, s.w, s.h)}"
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            f'<a:solidFill><a:srgbClr val="{s.color}"/></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr>'
            "</p:sp>"
        )

    def picture(self, s: Picture) -> str:
        sid = self.shape_id()
        media = (
            self.package.add_media_bytes(s.data, s.path.suffix)
            if s.data is not None
            else self.package.add_media(s.path)
        )
        target = "../" + media.removeprefix("ppt/")
        if media.endswith(".svg"):
            png = self.rel(
                "image", "../" + self.package.fallback_png().removeprefix("ppt/")
            )
            svg = self.rel("image", target)
            blip = (
                f'<a:blip r:embed="{png}"><a:extLst><a:ext uri="{SVG_EXT_URI}">'
                f'<asvg:svgBlip xmlns:asvg="{SVG_NS}" r:embed="{svg}"/></a:ext></a:extLst></a:blip>'
            )
        else:
            alpha = (
                f'<a:alphaModFix amt="{round(s.alpha * 100000)}"/>'
                if s.alpha < 1
                else ""
            )
            blip = f'<a:blip r:embed="{self.rel("image", target)}">{alpha}</a:blip>'
        left, top, right, bottom = (round(v * 100000) for v in s.crop)
        crop = (
            f'<a:srcRect l="{left}" t="{top}" r="{right}" b="{bottom}"/>'
            if any((left, top, right, bottom))
            else ""
        )
        return (
            f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="{esc(s.name)} {sid}" descr="{esc(s.alt)}"/>'
            '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
            f"<p:blipFill>{blip}{crop}<a:stretch><a:fillRect/></a:stretch></p:blipFill>"
            f"<p:spPr>{self.xfrm(s.x, s.y, s.w, s.h, rot=s.rot)}"
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
        )

    def textbox(self, s: TextBox) -> str:
        sid = self.shape_id()
        fill = (
            f'<a:solidFill><a:srgbClr val="{s.fill}"/></a:solidFill>'
            if s.fill
            else "<a:noFill/>"
        )
        line = (
            f'<a:ln w="{EMU_PER_PX}"><a:solidFill><a:srgbClr val="{s.border}"/></a:solidFill></a:ln>'
            if s.border
            else ""
        )
        body = self.body_pr(
            s.wrap, s.inset_l, s.inset_t, s.inset_r, s.inset_b, s.anchor, s.vert
        )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{esc(s.name)} {sid}"/>'
            '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f"<p:spPr>{self.xfrm(s.x, s.y, s.w, s.h, rot=s.rot)}"
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{fill}{line}</p:spPr>'
            f"<p:txBody>{body}{''.join(self.paragraph(p) for p in s.paras)}</p:txBody></p:sp>"
        )

    @staticmethod
    def body_pr(
        wrap: bool,
        left: float,
        top: float,
        right: float,
        bottom: float,
        anchor: str,
        vert: bool = False,
    ) -> str:
        direction = ' vert="eaVert"' if vert else ""
        return (
            f'<a:bodyPr{direction} wrap="{"square" if wrap else "none"}" lIns="{emu(left)}" '
            f'tIns="{emu(top)}" rIns="{emu(right)}" bIns="{emu(bottom)}" '
            f'anchor="{anchor}" rtlCol="0"><a:noAutofit/></a:bodyPr><a:lstStyle/>'
        )

    # -- SVG の図 (図形のグループ) --

    def drawing(self, d: Drawing) -> str:
        sid = self.shape_id()
        ids = {id(g): self.shape_id() for g in d.items if isinstance(g, Geom)}
        children = "".join(
            self.geom(g, ids)
            if isinstance(g, Geom)
            else self.picture(g)
            if isinstance(g, Picture)
            else self.textbox(g)
            for g in d.items
        )
        boxes = [(g.x, g.y, g.x + g.w, g.y + g.h) for g in d.items]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        off = f'<a:off x="{emu(x0)}" y="{emu(y0)}"/>'
        ext = f'<a:ext cx="{emu(x1 - x0)}" cy="{emu(y1 - y0)}"/>'
        ch = off.replace("a:off", "a:chOff") + ext.replace("a:ext", "a:chExt")
        return (
            f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="{sid}" name="{esc(d.name)} {sid}" '
            f'descr="{esc(d.alt)}"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f"<p:grpSpPr><a:xfrm>{off}{ext}{ch}</a:xfrm></p:grpSpPr>"
            f"{children}</p:grpSp>"
        )

    @staticmethod
    def color(value: str, alpha: float = 1.0) -> str:
        inner = f'<a:alpha val="{round(alpha * 100000)}"/>' if alpha < 1 else ""
        return (
            f'<a:solidFill><a:srgbClr val="{value}">{inner}</a:srgbClr></a:solidFill>'
        )

    def line_props(self, g: Geom) -> str:
        if not g.stroke:
            return "<a:ln><a:noFill/></a:ln>"
        if g.dash_pattern:
            pairs = list(zip(g.dash_pattern[0::2], g.dash_pattern[1::2]))
            dash = (
                "<a:custDash>"
                + "".join(
                    f'<a:ds d="{max(round(d * 100000), 1)}" sp="{max(round(sp * 100000), 1)}"/>'
                    for d, sp in pairs
                )
                + "</a:custDash>"
            )
        else:
            dash = f'<a:prstDash val="{"dash" if g.dash else "solid"}"/>'
        join = {"round": "<a:round/>", "bevel": "<a:bevel/>"}.get(
            g.join, '<a:miter lim="800000"/>'
        )
        ends = "".join(
            f'<a:{tag} type="{kind}" w="{size}" len="{size}"/>'
            for tag, size, kind in (
                ("headEnd", g.head, g.head_type),
                ("tailEnd", g.tail, g.tail_type),
            )
            if size
        )
        return (
            f'<a:ln w="{emu(g.stroke_w)}" cap="{g.cap}">'
            f"{self.color(g.stroke, g.stroke_alpha)}"
            f"{dash}{join}{ends}</a:ln>"
        )

    @staticmethod
    def gradient(grad: Gradient, alpha: float) -> str:
        stops = "".join(
            f'<a:gs pos="{round(pos * 100000)}"><a:srgbClr val="{color}">'
            + (f'<a:alpha val="{round(a * alpha * 100000)}"/>' if a * alpha < 1 else "")
            + "</a:srgbClr></a:gs>"
            for pos, color, a in grad.stops
        )
        if grad.kind == "linear":
            shade = f'<a:lin ang="{round(grad.angle % 360 * 60000)}" scaled="1"/>'
        else:
            cx, cy = grad.center
            rect = (
                f'l="{round(cx * 100000)}" t="{round(cy * 100000)}" '
                f'r="{round((1 - cx) * 100000)}" b="{round((1 - cy) * 100000)}"'
            )
            shade = f'<a:path path="circle"><a:fillToRect {rect}/></a:path>'
        return (
            f'<a:gradFill flip="none" rotWithShape="1"><a:gsLst>{stops}</a:gsLst>'
            f"{shade}</a:gradFill>"
        )

    @staticmethod
    def effects(g: Geom) -> str:
        if not g.shadow:
            return ""
        dx, dy, blur, color, alpha = g.shadow
        dist = math.hypot(dx, dy)
        angle = math.degrees(math.atan2(dy, dx)) % 360 if dist else 0.0
        return (
            f'<a:effectLst><a:outerShdw blurRad="{emu(blur)}" dist="{emu(dist)}" '
            f'dir="{round(angle * 60000)}" algn="ctr" rotWithShape="0">'
            f'<a:srgbClr val="{color}"><a:alpha val="{round(alpha * 100000)}"/>'
            "</a:srgbClr></a:outerShdw></a:effectLst>"
        )

    def geom(self, g: Geom, ids: dict[int, int]) -> str:
        sid = ids[id(g)]
        name = f'<p:cNvPr id="{sid}" name="{esc(g.name)} {sid}"/>'
        line = self.line_props(g)
        if g.kind == "line":
            glue = "".join(
                f'<a:{tag} id="{ids[id(target[0])]}" idx="{target[1]}"/>'
                for tag, target in (("stCxn", g.glue_start), ("endCxn", g.glue_end))
                if target and id(target[0]) in ids
            )
            flips = (' flipH="1"' if g.flip_h else "") + (
                ' flipV="1"' if g.flip_v else ""
            )
            xfrm = self.xfrm(g.x, g.y, g.w, g.h).replace("<a:xfrm>", f"<a:xfrm{flips}>")
            return (
                f"<p:cxnSp><p:nvCxnSpPr>{name}<p:cNvCxnSpPr>{glue}</p:cNvCxnSpPr><p:nvPr/>"
                f"</p:nvCxnSpPr><p:spPr>{xfrm}"
                '<a:prstGeom prst="straightConnector1"><a:avLst/></a:prstGeom>'
                f"<a:noFill/>{line}{self.effects(g)}</p:spPr></p:cxnSp>"
            )
        if g.kind == "path":
            geometry = self.cust_geom(g)
        elif g.kind == "roundRect":
            adj = min(round(g.radius / max(min(g.w, g.h), 0.01) * 100000), 50000)
            geometry = (
                '<a:prstGeom prst="roundRect"><a:avLst>'
                f'<a:gd name="adj" fmla="val {adj}"/></a:avLst></a:prstGeom>'
            )
        else:
            geometry = f'<a:prstGeom prst="{g.kind}"><a:avLst/></a:prstGeom>'
        if g.fill_grad:
            fill = self.gradient(g.fill_grad, g.fill_alpha)
        else:
            fill = self.color(g.fill, g.fill_alpha) if g.fill else "<a:noFill/>"
        if g.paras:
            body = self.body_pr(g.wrap, g.inset_l, g.inset_t, g.inset_r, 0, "t")
            paras = "".join(self.paragraph(p) for p in g.paras)
        else:  # 文字を入力したときは、真ん中に図の文字と同じ書式で入る
            body = self.body_pr(True, 0, 0, 0, 0, "ctr")
            empty = Para([], 20, 24, TEXT, align="ctr")
            end = self.run_props(empty, Run(""), tag="a:endParaRPr")
            paras = f'<a:p><a:pPr algn="ctr"/>{end}</a:p>'
        return (
            f"<p:sp><p:nvSpPr>{name}<p:cNvSpPr/><p:nvPr/></p:nvSpPr>"
            f"<p:spPr>{self.xfrm(g.x, g.y, g.w, g.h, rot=g.rot)}{geometry}{fill}{line}"
            f"{self.effects(g)}</p:spPr>"
            f"<p:txBody>{body}{paras}</p:txBody></p:sp>"
        )

    @staticmethod
    def cust_geom(g: Geom) -> str:
        tags = {"M": "a:moveTo", "L": "a:lnTo", "C": "a:cubicBezTo", "Q": "a:quadBezTo"}
        cmds = []
        for c, pts in g.path:
            if c == "Z":
                cmds.append("<a:close/>")
                continue
            inner = "".join(f'<a:pt x="{emu(x)}" y="{emu(y)}"/>' for x, y in pts)
            cmds.append(f"<{tags[c]}>{inner}</{tags[c]}>")
        fill = "" if g.fill or g.fill_grad else ' fill="none"'
        return (
            "<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/>"
            '<a:rect l="l" t="t" r="r" b="b"/><a:pathLst>'
            f'<a:path w="{max(emu(g.w), 1)}" h="{max(emu(g.h), 1)}"{fill}>'
            f"{''.join(cmds)}</a:path></a:pathLst></a:custGeom>"
        )

    def table(self, s: TableShape) -> str:
        sid = self.shape_id()
        grid = "".join(f'<a:gridCol w="{emu(w)}"/>' for w in s.col_widths)
        rows = []
        for cells, h in zip(s.rows, s.row_heights):
            tcs = []
            for cell in cells:
                border = "".join(
                    f'<a:{side} w="{EMU_PER_PX}" cap="flat" cmpd="sng" algn="ctr">'
                    f'<a:solidFill><a:srgbClr val="{BORDER}"/></a:solidFill>'
                    '<a:prstDash val="solid"/></a:' + side + ">"
                    for side in ("lnL", "lnR", "lnT", "lnB")
                )
                fill = (
                    f'<a:solidFill><a:srgbClr val="{cell.fill}"/></a:solidFill>'
                    if cell.fill
                    else "<a:noFill/>"
                )
                paras = "".join(self.paragraph(p) for p in cell.paras)
                tcs.append(
                    f"<a:tc><a:txBody><a:bodyPr/><a:lstStyle/>{paras}</a:txBody>"
                    f'<a:tcPr marL="{emu(cell.pad_x)}" marR="{emu(cell.pad_x)}" '
                    f'marT="{emu(cell.pad_y)}" marB="{emu(cell.pad_y)}" anchor="ctr">'
                    f"{border}{fill}</a:tcPr></a:tc>"
                )
            rows.append(f'<a:tr h="{emu(h)}">{"".join(tcs)}</a:tr>')
        w, h = sum(s.col_widths), sum(s.row_heights)
        return (
            f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{sid}" name="{esc(s.name)} {sid}"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/>'
            f"</p:nvGraphicFramePr>{self.xfrm(s.x, s.y, w, h, 'p:xfrm')}"
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
            f'<a:tbl><a:tblPr firstRow="1" bandRow="1"/><a:tblGrid>{grid}</a:tblGrid>'
            f"{''.join(rows)}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
        )

    def paragraph(self, p: Para) -> str:
        attrs = f' algn="{p.align}"'
        if p.level:
            attrs = f' lvl="{p.level}"' + attrs
        if p.mar_l or p.indent:
            attrs = f' marL="{emu(p.mar_l)}" indent="{emu(p.indent)}"' + attrs
        props = (
            f'<a:lnSpc><a:spcPts val="{pt100(p.line)}"/></a:lnSpc>'
            f'<a:spcBef><a:spcPts val="{pt100(p.space_before)}"/></a:spcBef>'
            f'<a:spcAft><a:spcPts val="{pt100(p.space_after)}"/></a:spcAft>'
        )
        if p.autonum:
            props += f'<a:buFont typeface="+mj-lt"/><a:buAutoNum type="{p.autonum}"'
            props += f' startAt="{p.start}"/>' if p.start != 1 else "/>"
        elif p.bullet:
            props += f'<a:buFont typeface="{esc(p.bullet_font)}"/><a:buChar char="{esc(p.bullet)}"/>'
        else:
            props += "<a:buNone/>"
        runs = []
        for n, run in enumerate(p.runs):
            if run.text == "\n":
                runs.append(f"<a:br>{self.run_props(p, run)}</a:br>")
            elif n == 0 and p.field_slidenum:
                runs.append(
                    f'<a:fld id="{SLIDENUM_FIELD_ID}" type="slidenum">'
                    f"{self.run_props(p, run)}<a:t>{esc(run.text)}</a:t></a:fld>"
                )
            else:
                runs.append(
                    f"<a:r>{self.run_props(p, run)}<a:t>{esc(run.text)}</a:t></a:r>"
                )
        end = self.run_props(p, Run(""), tag="a:endParaRPr")
        return f"<a:p><a:pPr{attrs}>{props}</a:pPr>{''.join(runs)}{end}</a:p>"

    def run_props(self, p: Para, run: Run, tag: str = "a:rPr") -> str:
        size = p.size * (0.85 if run.code else 1)
        attrs = f'lang="ja-JP" altLang="en-US" sz="{pt100(size)}"'
        if p.bold or run.bold:
            attrs += ' b="1"'
        if p.italic or run.italic:
            attrs += ' i="1"'
        if run.underline:
            attrs += ' u="sng"'
        if run.strike:
            attrs += ' strike="sngStrike"'
        if run.spacing:
            attrs += f' spc="{pt100(run.spacing)}"'
        attrs += ' dirty="0"'
        color = run.color or p.color  # <span class="red"> などの色
        inner = f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
        if run.code:
            inner += f'<a:highlight><a:srgbClr val="{INLINE_CODE_BG}"/></a:highlight>'
            fonts = (MONO_FONT, EA_FONT, MONO_FONT)
        else:
            fonts = (LATIN_FONT, EA_FONT, LATIN_FONT)
        if run.font or run.ea_font:
            latin = run.font or fonts[0]
            fonts = (latin, run.ea_font or fonts[1], latin)
        inner += (
            f'<a:latin typeface="{fonts[0]}"/><a:ea typeface="{fonts[1]}"/>'
            f'<a:cs typeface="{fonts[2]}"/>'
        )
        if run.link and tag == "a:rPr":
            rid = self.rel("hyperlink", run.link)
            inner += f'<a:hlinkClick r:id="{rid}"/>'
        return f"<{tag} {attrs}>{inner}</{tag}>"


def theme_xml() -> str:
    colors = [
        ("dk1", '<a:sysClr val="windowText" lastClr="000000"/>'),
        ("lt1", f'<a:sysClr val="window" lastClr="{WHITE}"/>'),
        ("dk2", f'<a:srgbClr val="{TEXT}"/>'),
        ("lt2", '<a:srgbClr val="E7E6E6"/>'),
        ("accent1", f'<a:srgbClr val="{ACCENT}"/>'),
        ("accent2", '<a:srgbClr val="2C6CB0"/>'),
        ("accent3", '<a:srgbClr val="A5A5A5"/>'),
        ("accent4", '<a:srgbClr val="FFC000"/>'),
        ("accent5", '<a:srgbClr val="5B9BD5"/>'),
        ("accent6", '<a:srgbClr val="70AD47"/>'),
        ("hlink", '<a:srgbClr val="0563C1"/>'),
        ("folHlink", '<a:srgbClr val="954F72"/>'),
    ]
    clr = "".join(f"<a:{n}>{v}</a:{n}>" for n, v in colors)
    font = (
        f'<a:latin typeface="{LATIN_FONT}"/><a:ea typeface="{EA_FONT}"/><a:cs typeface="{LATIN_FONT}"/>'
        f'<a:font script="Jpan" typeface="{EA_FONT}"/>'
    )
    solid = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    lines = "".join(
        f'<a:ln w="{w}" cap="flat" cmpd="sng" algn="ctr">{solid}<a:prstDash val="solid"/></a:ln>'
        for w in (6350, 12700, 19050)
    )
    return (
        XML_HEAD
        + '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="kit-slides">'
        + f'<a:themeElements><a:clrScheme name="kit-slides">{clr}</a:clrScheme>'
        + f'<a:fontScheme name="kit-slides"><a:majorFont>{font}</a:majorFont>'
        + f"<a:minorFont>{font}</a:minorFont></a:fontScheme>"
        + '<a:fmtScheme name="kit-slides">'
        + f"<a:fillStyleLst>{solid * 3}</a:fillStyleLst>"
        + f"<a:lnStyleLst>{lines}</a:lnStyleLst>"
        + "<a:effectStyleLst>"
        + "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3
        + "</a:effectStyleLst>"
        + f"<a:bgFillStyleLst>{solid * 3}</a:bgFillStyleLst>"
        + "</a:fmtScheme></a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>"
    )


def text_levels() -> str:
    """既定の文字の書式 (PowerPoint で新しく打った文字に使われる)"""
    return "".join(
        f'<a:lvl{n}pPr marL="{(n - 1) * 457200}" algn="l"><a:defRPr sz="1950">'
        f'<a:solidFill><a:srgbClr val="{TEXT}"/></a:solidFill>'
        '<a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/>'
        f"</a:defRPr></a:lvl{n}pPr>"
        for n in range(1, 4)
    )


def text_style(tag: str) -> str:
    return f"<p:{tag}>{text_levels()}</p:{tag}>"


EMPTY_TREE = (
    '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
    '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree>'
)
CLR_MAP = (
    'bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
    'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
    'hlink="hlink" folHlink="folHlink"'
)
CT = "application/vnd.openxmlformats-officedocument.presentationml"


def build_package(pages: list[PageShapes], title: str) -> Package:
    package = Package()
    package.add(
        "_rels/.rels",
        rels_xml(
            [
                ("rId1", "officeDocument", "ppt/presentation.xml"),
                (
                    "rId2",
                    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
                    "docProps/core.xml",
                ),
                ("rId3", "extended-properties", "docProps/app.xml"),
            ]
        ),
    )
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    package.add(
        "docProps/core.xml",
        XML_HEAD
        + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"<dc:title>{esc(title)}</dc:title>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
        "</cp:coreProperties>",
        "application/vnd.openxmlformats-package.core-properties+xml",
    )
    package.add(
        "docProps/app.xml",
        XML_HEAD
        + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        f"<Application>llm-assist-kit marp-slides</Application><Slides>{len(pages)}</Slides>"
        "</Properties>",
        "application/vnd.openxmlformats-officedocument.extended-properties+xml",
    )
    package.add(
        "ppt/theme/theme1.xml",
        theme_xml(),
        "application/vnd.openxmlformats-officedocument.theme+xml",
    )
    package.add(
        "ppt/slideMasters/slideMaster1.xml",
        XML_HEAD + f"<p:sldMaster {NS}><p:cSld>"
        '<p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
        f"{EMPTY_TREE}</p:cSld><p:clrMap {CLR_MAP}/>"
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        f"<p:txStyles>{text_style('titleStyle')}{text_style('bodyStyle')}{text_style('otherStyle')}</p:txStyles>"
        "</p:sldMaster>",
        f"{CT}.slideMaster+xml",
    )
    package.add(
        "ppt/slideMasters/_rels/slideMaster1.xml.rels",
        rels_xml(
            [
                ("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
                ("rId2", "theme", "../theme/theme1.xml"),
            ]
        ),
    )
    package.add(
        "ppt/slideLayouts/slideLayout1.xml",
        XML_HEAD
        + f'<p:sldLayout {NS} type="blank" preserve="1"><p:cSld name="白紙">{EMPTY_TREE}</p:cSld>'
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>",
        f"{CT}.slideLayout+xml",
    )
    package.add(
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
        rels_xml([("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]),
    )
    pres_rels = [("rId1", "slideMaster", "slideMasters/slideMaster1.xml")]
    slide_ids = []
    for n, page in enumerate(pages, start=1):
        writer = SlideWriter(package)
        xml = writer.xml(page)
        package.add(f"ppt/slides/slide{n}.xml", xml, f"{CT}.slide+xml")
        package.add(f"ppt/slides/_rels/slide{n}.xml.rels", rels_xml(writer.rels))
        rid = f"rId{n + 1}"
        pres_rels.append((rid, "slide", f"slides/slide{n}.xml"))
        slide_ids.append(f'<p:sldId id="{255 + n}" r:id="{rid}"/>')
    k = len(pages) + 2
    pres_rels += [
        (f"rId{k}", "presProps", "presProps.xml"),
        (f"rId{k + 1}", "viewProps", "viewProps.xml"),
        (f"rId{k + 2}", "theme", "theme/theme1.xml"),
        (f"rId{k + 3}", "tableStyles", "tableStyles.xml"),
    ]
    package.add(
        "ppt/presentation.xml",
        XML_HEAD + f'<p:presentation {NS} saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f"<p:sldIdLst>{''.join(slide_ids)}</p:sldIdLst>"
        f'<p:sldSz cx="{emu(SLIDE_W)}" cy="{emu(SLIDE_H)}"/><p:notesSz cx="6858000" cy="9144000"/>'
        f"<p:defaultTextStyle>{text_levels()}</p:defaultTextStyle>"
        "</p:presentation>",
        f"{CT}.presentation.main+xml",
    )
    package.add("ppt/_rels/presentation.xml.rels", rels_xml(pres_rels))
    package.add(
        "ppt/presProps.xml",
        XML_HEAD + f"<p:presentationPr {NS}/>",
        f"{CT}.presProps+xml",
    )
    package.add(
        "ppt/viewProps.xml",
        XML_HEAD
        + f'<p:viewPr {NS}><p:normalViewPr><p:restoredLeft sz="15620"/><p:restoredTop sz="94660"/>'
        '</p:normalViewPr><p:gridSpacing cx="76200" cy="76200"/></p:viewPr>',
        f"{CT}.viewProps+xml",
    )
    package.add(
        "ppt/tableStyles.xml",
        XML_HEAD
        + '<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>',
        "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml",
    )
    return package


# 本文を小さくするときに、Marp (PDF / HTML) の各スライドに足す CSS。
# 小さくする要素: タイトル (##)・ヘッダー・フッター以外。image-right / image-left の画像は除く
FIT_SELECTORS = {
    "body": "section > :not(h2, header, footer, p:has(> img:only-child))",
    "left": "section > :not(h2, header, footer, h3 ~ h3, h3 ~ h3 ~ *)",
    "right": "section > h3 ~ h3, section > h3 ~ h3 ~ :not(header, footer)",
}


def fit_style(fits: dict[str, float]) -> str:
    """本文を小さくする <style scoped> (CSS の zoom。editable_pptx の倍率と同じ)"""
    rules = " ".join(
        f"{FIT_SELECTORS[part]} {{ zoom: {s:g}; }}" for part, s in sorted(fits.items())
    )
    return f"<style scoped>{rules}</style>"


def layout_slides(source: Path) -> tuple[list[Slide], list[PageShapes], Layout]:
    slides = parse_markdown(source.read_text(encoding="utf-8"))
    layout = Layout(source.parent, [])
    total = len(slides)
    pages = [layout.slide(slide, n, total) for n, slide in enumerate(slides, start=1)]
    return slides, pages, layout


def fit_markdown(source: Path) -> tuple[str | None, list[str]]:
    """本文が入りきらないスライドに、文字を小さくする <style scoped> を足した Markdown と
    警告を返す (小さくするスライドが無ければ None)。Marp で PDF / HTML にするときに使う"""
    _, _, layout = layout_slides(source)
    warnings = [w for w in dict.fromkeys(layout.warn) if w.startswith("スライド ")]
    if not layout.fits:
        return None, warnings
    lines = source.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
    ranges = slide_ranges(lines, front_matter_end(lines))
    for number in sorted(layout.fits, reverse=True):
        _, end = ranges[number - 1]
        lines[end:end] = ["", fit_style(layout.fits[number]), ""]
    return "\n".join(lines), warnings


def convert(source: Path, output: Path) -> list[str]:
    """Markdown のファイルを、編集できる PPTX にする。警告の一覧を返す"""
    slides = parse_markdown(source.read_text(encoding="utf-8"))
    warnings: list[str] = []
    layout = Layout(source.parent, warnings)
    total = len(slides)
    pages = [layout.slide(slide, n, total) for n, slide in enumerate(slides, start=1)]
    title = next(
        (
            plain_text(b.runs)
            for s in slides
            for b in s.blocks
            if isinstance(b, Heading) and b.level in (1, 2)
        ),
        source.stem,
    )
    build_package(pages, title).write(output)
    return list(dict.fromkeys(warnings))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Marp のスライドを、編集できる PPTX にする"
    )
    parser.add_argument("slides", type=Path, help="スライドの Markdown ファイル")
    parser.add_argument("-o", "--output", type=Path, help="出力ファイル (.pptx)")
    args = parser.parse_args(argv)
    source: Path = args.slides
    if not source.is_file():
        print(f"スライドのファイルがありません: {source}", file=sys.stderr)
        return 1
    output: Path = args.output or source.with_suffix(".pptx")
    for message in convert(source, output):
        print(f"警告: {message}", file=sys.stderr)
    print(f"作成しました: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
