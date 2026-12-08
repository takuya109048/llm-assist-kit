"""文書を圧縮するパッチを適用し、圧縮の結果 (文字数と、消えた重要語) を表示する

使い方 (プロジェクトのフォルダで):
    ... | python check.py              # 標準入力のパッチを適用 (PowerShell のヒアストリングを渡す)
    python check.py -f patch.txt       # ファイルから
    python check.py --compare 元.md 新.md  # 2 つのファイルを比べるだけ (パッチは使わない)

パッチの適用は、となりの apply-patch スキルの apply.py にそのまま任せる。
適用の前後でパッチが触ったファイルの内容を比べ、次を表示する:

- 文字数 (空白・改行と Markdown の記号を除く) と行数の変化
- 元の文書にあって、圧縮後の文書に無くなった重要語
  (数値・URL・コード・英字の語・かぎかっこの語・カタカナ語)

消えた語は、LLM が意図して削ったものか、落としてはいけない情報かを見直すための手がかり。
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
APPLY_PY = HERE.parent / "apply-patch" / "apply.py"

SHOW_LIMIT = 20  # 種類ごとに表示する消えた語の数

# ---------------------------------------------------------------------------
# 重要語の取り出し
# ---------------------------------------------------------------------------

FENCE_RE = re.compile(r"^(```+|~~~+)[^\n]*\n(.*?)^\1[ \t]*$", re.M | re.S)
INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1")
URL_RE = re.compile(r"https?://[^\s<>\"'`()（）「」『』、。]+")
LIST_NUMBER_RE = re.compile(r"^[ \t]*(?:\d+[.)]|#+[ \t]*\d+(?:\.\d+)*\.?)[ \t]", re.M)
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.])\d+(?:,\d{3})*(?:\.\d+)?")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+#/-]*[A-Za-z0-9_+#]|[A-Za-z]{2,}")
QUOTE_RE = re.compile(r"「([^「」\n]{1,40})」|『([^『』\n]{1,40})』")
KATAKANA_RE = re.compile(r"[ァ-ヺ][ァ-ヺー・]{2,}")
JAPANESE_RE = re.compile(r"[ぁ-んァ-ヺ一-龯]")

# 圧縮で消えても情報が減らない英語の語 (英語の文書で、機能語が大量に出ないようにする)
ENGLISH_STOPWORDS = frozenset(
    """a an the and or but if then else of to in on at by for with from as is are was
    were be been being it its this that these those there here which who whom whose what
    when where why how not no do does did done can could will would shall should may might
    must have has had into onto over under than so such also very just only all any some
    each every both either neither more most less least other another same own our your
    their his her my we you they he she them us me i""".split()
)
# 文書によく出て、消えても情報が減らないカタカナ語
KATAKANA_STOPWORDS = frozenset(
    """ドキュメント システム ファイル データ ユーザー ケース ポイント メリット デメリット
    イメージ レベル タイミング パターン ベース サポート チェック メンバー プロジェクト
    スケジュール ページ テキスト""".split()
)


@dataclass
class Keys:
    """文書の重要語 (種類ごと)"""

    numbers: set[str]
    urls: set[str]
    code: set[str]
    words: set[str]
    quotes: set[str]
    katakana: set[str]


CATEGORIES = [
    ("numbers", "数値"),
    ("urls", "URL"),
    ("code", "コード"),
    ("words", "英字の語"),
    ("quotes", "かぎかっこの語"),
    ("katakana", "カタカナ語"),
]


def normalize(text: str) -> str:
    """全角の英数字を半角にそろえ、改行を \\n にする"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return unicodedata.normalize("NFKC", text)


def mostly_japanese(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    return sum(bool(JAPANESE_RE.match(c)) for c in letters) / len(letters) >= 0.3


SENTENCE_START_RE = re.compile(r"(?:^|[.!?:]\s+|^[ \t]*(?:[-*+>]|#+|\d+[.)])[ \t]+)$")


def sentence_start(text: str, pos: int) -> bool:
    """text の pos が文の始め (行頭・箇条書きの頭・句点の後) か"""
    before = text[text.rfind("\n", 0, pos) + 1 : pos]
    if len(before) > 30:
        before = "x" + before[-30:]  # 行頭ではないことを残して短くする
    return bool(SENTENCE_START_RE.search(before))


def identifier_like(word: str) -> bool:
    """略語・識別子らしい語 (2 文字目以降に大文字、または数字・記号を含む)"""
    return any(c.isupper() for c in word[1:]) or bool(re.search(r"[0-9_.+#/-]", word))


def extract_keys(text: str) -> Keys:
    """文書から、圧縮で落としてはいけない可能性が高い語を取り出す"""
    text = normalize(text)
    code: set[str] = set()

    def take_block(m: re.Match[str]) -> str:
        body = m.group(2).strip("\n")
        if body.strip():
            code.add(body)
        return "\n"

    rest = FENCE_RE.sub(take_block, text)

    def take_inline(m: re.Match[str]) -> str:
        body = m.group(2).strip()
        if body:
            code.add(body)
        return " "

    rest = INLINE_CODE_RE.sub(take_inline, rest)
    urls = {u.rstrip(".,;:!?") for u in URL_RE.findall(rest)}
    rest = URL_RE.sub(" ", rest)
    # 番号付きリストや見出しの番号は、組み替えで変わるのが普通なので数えない
    rest = LIST_NUMBER_RE.sub(" ", rest)
    numbers = {n.replace(",", "") for n in NUMBER_RE.findall(rest)}

    japanese = mostly_japanese(rest)
    words = set()
    for m in WORD_RE.finditer(rest):
        w = m.group().rstrip(".-/")
        if len(w) < 2 or w.lower() in ENGLISH_STOPWORDS:
            continue
        if japanese or identifier_like(w):
            words.add(w)
        elif w[0].isupper() and not sentence_start(rest, m.start()):
            words.add(w)  # 文の途中で大文字で始まる語 (固有名詞らしい)
    quotes = {a or b for a, b in QUOTE_RE.findall(rest)}
    katakana = {k.rstrip("・") for k in KATAKANA_RE.findall(rest)} - KATAKANA_STOPWORDS
    return Keys(numbers, urls, code, words, quotes, katakana)


def present(key: str, category: str, new_text: str, new_keys: Keys) -> bool:
    """古い文書の重要語が、新しい文書に残っているか"""
    if category == "numbers":
        return key in new_keys.numbers
    if category == "words":
        lowered = {w.lower() for w in new_keys.words}
        return key.lower() in lowered or key.lower() in new_text.lower()
    if category == "code":
        # コードブロックは、行頭の空白を無視して中身がそのまま残っているかを見る
        squeeze = re.compile(r"[ \t]+")
        return squeeze.sub(" ", key) in squeeze.sub(" ", new_text)
    return key in new_text


def missing_keys(old: str, new: str) -> dict[str, list[str]]:
    """古い文書にあって新しい文書に無い重要語 (種類ごと、出てきた順)"""
    old_n, new_n = normalize(old), normalize(new)
    old_keys, new_keys = extract_keys(old_n), extract_keys(new_n)
    result: dict[str, list[str]] = {}
    for attr, _ in CATEGORIES:
        keys = getattr(old_keys, attr)
        lost = [k for k in keys if not present(k, attr, new_n, new_keys)]
        if lost:
            result[attr] = sorted(lost, key=lambda k: (old_n.find(k), k))
    return result


# ---------------------------------------------------------------------------
# 文字数
# ---------------------------------------------------------------------------

MARKUP_LINE_RE = re.compile(
    r"^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*$"
)
MARKUP_PREFIX_RE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+|\d+[.)][ \t]+)"
)


def count_chars(text: str) -> int:
    """本文の文字数 (空白・改行と、Markdown の見出し・箇条書き・表・強調の記号を除く)"""
    total = 0
    for line in normalize(text).split("\n"):
        if MARKUP_LINE_RE.match(line):
            continue
        line = MARKUP_PREFIX_RE.sub("", line)
        line = line.replace("**", "").replace("__", "").replace("|", "")
        total += sum(not c.isspace() for c in line)
    return total


def count_lines(text: str) -> int:
    return len([line for line in normalize(text).split("\n") if line.strip()])


# ---------------------------------------------------------------------------
# 表示
# ---------------------------------------------------------------------------


def show(value: str) -> str:
    first = value.split("\n", 1)[0]
    if len(first) > 60:
        first = first[:60] + "…"
    if "\n" in value:
        first += " … (コードブロック)"
    return f"`{first}`" if "`" not in first else first


def report(path: str, old: str, new: str) -> str:
    """1 ファイル分の圧縮の結果"""
    before, after = count_chars(old), count_chars(new)
    ratio = f"{after / before:.0%}" if before else "-"
    lines = [
        f"### {path}",
        "",
        f"- 文字数: {before:,} → {after:,} (元の {ratio}、{before - after:,} 字減)",
        f"- 行数 (空行を除く): {count_lines(old):,} → {count_lines(new):,}",
    ]
    lost = missing_keys(old, new)
    if not lost:
        lines.append("- 消えた重要語: なし")
        return "\n".join(lines)
    total = sum(len(v) for v in lost.values())
    lines.append(f"- 消えた重要語 (元の文書にあって、圧縮後に無いもの): {total} 件")
    for attr, label in CATEGORIES:
        keys = lost.get(attr)
        if not keys:
            continue
        shown = ", ".join(show(k) for k in keys[:SHOW_LIMIT])
        more = f" ほか {len(keys) - SHOW_LIMIT} 件" if len(keys) > SHOW_LIMIT else ""
        lines.append(f"  - {label}: {shown}{more}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# パッチの適用
# ---------------------------------------------------------------------------


def load_apply() -> ModuleType:
    if not APPLY_PY.is_file():
        raise FileNotFoundError(f"apply-patch スキルが見つかりません: {APPLY_PY}")
    spec = importlib.util.spec_from_file_location("apply_patch_skill", APPLY_PY)
    if spec is None or spec.loader is None:
        raise ImportError(f"読み込めません: {APPLY_PY}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


def target_paths(apply: ModuleType, patch_text: str) -> list[str]:
    """パッチが書き換えるファイル (移動しないもの)"""
    paths: list[str] = []
    moved: set[str] = set()
    for patch in apply.extract_patches(patch_text):
        ops = apply.summarize(patch)
        for i, (op, path) in enumerate(ops):
            if op == "Move to" and i > 0:
                moved.add(ops[i - 1][1])
            elif op in ("Add File", "Update File") and path not in paths:
                paths.append(path)
    return [p for p in paths if p not in moved and not apply.unsafe_path(p)]


def apply_and_report(patch_text: str) -> int:
    apply = load_apply()
    try:
        paths = target_paths(apply, patch_text)
    except ValueError:
        paths = []  # 壊れたパッチの扱いは apply.py に任せる
    before = {p: read_text(Path(p)) for p in paths}

    fd, tmp = tempfile.mkstemp(suffix=".patch")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(patch_text)
        code = apply.main(["-f", tmp])
    finally:
        os.unlink(tmp)
    sys.stdout.flush()

    sections = []
    for path in paths:
        old, new = before[path], read_text(Path(path))
        if old is None or new is None or old == new:
            continue  # 新しく作ったファイル・失敗したファイル・変わらなかったファイル
        sections.append(report(path, old, new))
    if sections:
        print()
        print("## 圧縮の確認")
        print()
        print("\n\n".join(sections))
    return code


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="文書を圧縮するパッチを適用し、文字数と消えた重要語を表示する"
    )
    parser.add_argument(
        "-f",
        "--file",
        default="-",
        help="パッチのファイル (既定 - は標準入力)",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("OLD", "NEW"),
        help="パッチを使わず、2 つのファイルを比べる",
    )
    args = parser.parse_args(argv)

    if args.compare:
        old_path, new_path = (Path(p) for p in args.compare)
        old, new = read_text(old_path), read_text(new_path)
        if old is None or new is None:
            print("ファイルを読めません", file=sys.stderr)
            return 2
        print(report(str(new_path), old, new))
        return 0

    if args.file == "-":
        apply = load_apply()
        patch_text = apply.decode_input(sys.stdin.buffer.read())
    else:
        patch_text = Path(args.file).read_text(encoding="utf-8-sig")
    return apply_and_report(patch_text)


if __name__ == "__main__":
    sys.exit(main())
