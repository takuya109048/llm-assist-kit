"""文書を圧縮するパッチを適用し、圧縮の結果 (文字数と、消えた重要語) を表示する

使い方 (プロジェクトのフォルダで):
    ... | python check.py              # 標準入力のパッチを適用 (PowerShell のヒアストリングを渡す)
    python check.py -f patch.txt       # ファイルから
    python check.py --compare 元.md 新.md  # 2 つのファイルを比べるだけ (パッチは使わない)

パッチの適用は、となりの apply-patch スキルの apply.py にそのまま任せる。
適用の前後でパッチが触ったファイルの内容を比べ、次を表示する:

- 文字数 (空白・改行と Markdown の記号を除く) と行数の変化
- 元の文書にあって、圧縮後の文書に無くなった重要語
  (数値と単位・人や組織の名前・URL・コード・英字の語・かぎかっこの語・カタカナ語)
- 要確認の文: 否定・禁止・条件・例外・義務・確かさの言葉を含む元の文のうち、
  圧縮後の文書に「内容が同じで、同じ種類の言葉もある行」が見つからないもの
  (禁止が消えた、「検討中」が言い切りになった、ただし書きが消えた、などを見つける)

どちらも、LLM が意図して削ったものか、落としてはいけない情報かを見直すための手がかり。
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
# 数値の後の単位 (長いものを先に)。数値は単位と組で比べる (15 分 と 15 秒 を区別する)
UNITS = (
    "ヶ月|か月|カ月|ヵ月|時間|分間|秒間|日間|週間|年間|年度|万円|億円|千円|万人|文字|ページ|"
    "年|月|日|時|分|秒|週|件|人|名|台|回|個|円|万|億|割|倍|歳|行|字|枚|点|社|度|階|%|"
    "GB|MB|KB|TB|GHz|MHz|ms|px|pt|cm|mm|km|kg"
)
NUMBER_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])(\d+(?:,\d{{3}})*(?:\.\d+)?)(?:[ \t]*({UNITS})(?![A-Za-z]))?"
)
# 人 (〜さん・〜部長など) と組織 (〜部・〜課など) の名前
NAME_RE = re.compile(
    r"[一-龯々ァ-ヺー]{1,6}?(?:さん|様|氏|部長|課長|係長|社長|室長|主任|先生)"
    r"|[一-龯々ァ-ヺーA-Za-z]{1,8}?(?:事業部|本部|部|課|室|グループ|チーム|センター)"
    r"(?![一-龯々])"
)
NAME_STOPWORDS = frozenset(
    """皆さん 皆様 客様 各位 一部 全部 内部 外部 上部 下部 細部 幹部 大部 会議室 教室 個室
    和室""".split()
)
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
    スケジュール ページ テキスト ダウンロード インストール クリック""".split()
)


@dataclass
class Keys:
    """文書の重要語 (種類ごと)"""

    numbers: set[str]
    names: set[str]
    urls: set[str]
    code: set[str]
    words: set[str]
    quotes: set[str]
    katakana: set[str]


CATEGORIES = [
    ("numbers", "数値"),
    ("names", "人・組織"),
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
    numbers = {n.replace(",", "") + unit for n, unit in NUMBER_RE.findall(rest)}
    names = {n for n in NAME_RE.findall(rest) if n not in NAME_STOPWORDS}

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
    return Keys(numbers, names, urls, code, words, quotes, katakana)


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
# 要確認の文 (否定・条件・例外・確かさの言葉か、数値を含む文)
# ---------------------------------------------------------------------------

# 言葉の種類と、その種類に入る言い方。圧縮で言い方が変わっても、種類が同じなら残っているとみなす
MARKER_GROUPS = [
    (
        "否定・禁止",
        re.compile(
            r"ない|なく|ません|せず|(?<![まわ必])ず[、。にとも]|禁止|不可|不要|なし|無し"
        ),
    ),
    (
        "限定・例外",
        re.compile(r"のみ|だけ|以外|除[くきいけ]|ただし|但し|例外|限[りるら]"),
    ),
    (
        "条件",
        re.compile(
            r"場合|とき[はに、]|際[はに、]|(?<![0-9])(?<![0-9] )時[はの]|前に|(?<!最)後に"
            r"|以上(?!の)|以下(?!の)|未満|以前|以降|超え"
        ),
    ),
    ("義務", re.compile(r"必ず|必須|必要")),
    ("見込み", re.compile(r"予定|見込|目標|想定")),
    ("未確定", re.compile(r"検討|未定|未決定|可能性|暫定|かもしれ")),
    ("許可", re.compile(r"構わ|かまわ|差し支え|(?<!不)可(?!能)|てもよい|ても良い")),
]
# 読み手へのお願い・挨拶 (前置きとして削ってよい言い方。言葉の種類を判断する前に外す)
READER_PHRASE_RE = re.compile(
    r"(?:必ず)?(?:お読み|ご一読|ご確認|ご注意|ご了承|ご協力)(?:ください|下さい|いただけ[^。、]*)"
    r"|幸いです|よろしくお願い[^。、]*"
)
# 「A ではなく B」は否定ではなく対比 (否定の言葉として数えない)
CONTRAST_RE = re.compile(r"ではなく|でなく")
# 「構いません」などは否定ではなく許可 (否定の言葉として数えない)
PERMISSIVE_RE = re.compile(
    r"構いません|構わない|かまいません|かまわない|差し支えない|差し支えありません"
    r"|問題ない|問題ありません"
)
CJK_RUN_RE = re.compile(r"[一-龯々]+|[ァ-ヺ][ァ-ヺー]+")
TOKEN_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9_.+#-]*[A-Za-z0-9+#]|[A-Za-z]{2,}|(?<![A-Za-z0-9])[A-Z](?![A-Za-z0-9])"
    r"|\d+(?:\.\d+)?"
)
# 内容の比較に使わない語 (言葉の種類の側で見るもの・どこにでも出るもの)
STOP_TOKENS = frozenset(
    """禁止 不可 不要 無し 以外 但し 例外 場合 以上 以下 未満 以前 以降 必須 必要 予定 見込 目標
    想定 検討 未定 未決 決定 可能 能性 暫定 注意 内容 発生 実施 実行 必 際 仮 可 不 未 時 前 後
    """.split()
)
# 元の節の内容の語のうち、この割合以上 (かつ 2 語以上) が 1 つの行 (と見出し・親の行) にあれば
# 対応とみなす。語が 2 つしかない節は、2 つともそろう必要がある
COVERAGE = 0.5
MIN_MATCH = 2
MIN_TOKENS = 2  # 内容がこれより少ない文は見ない
MIN_CLAUSE_TOKENS = 2  # 内容がこれより少ない節は、次の節とつなげて 1 つの節にする


def number_keys(text: str) -> set[str]:
    """数値 (単位と組。番号付きリストの番号は除く)"""
    text = LIST_NUMBER_RE.sub(" ", text)
    return {n.replace(",", "") + unit for n, unit in NUMBER_RE.findall(text)}


def fact_keys(text: str) -> set[str]:
    """節に含まれる数値と、人・組織の名前"""
    names = {n for n in NAME_RE.findall(text) if n not in NAME_STOPWORDS}
    return number_keys(text) | names


def marker_groups(text: str) -> set[str]:
    """文に含まれる言葉の種類"""
    text = CONTRAST_RE.sub("、", READER_PHRASE_RE.sub("", text))
    groups = {"許可"} if PERMISSIVE_RE.search(text) else set()
    text = PERMISSIVE_RE.sub("", text)
    groups |= {name for name, pattern in MARKER_GROUPS if pattern.search(text)}
    return groups


def content_tokens(text: str) -> set[str]:
    """文の内容を表す語

    漢字は 2 文字ずつ (1 文字だけならその字。動詞の「置く」「置かない」も同じ字になる)、
    カタカナ語は 1 語として、英字の語と数値はそのまま。
    """
    tokens = set()
    text = READER_PHRASE_RE.sub("", text)
    for run in CJK_RUN_RE.findall(text):
        if run[0] >= "ァ" and run[0] <= "ヺ":
            tokens.add(run)
        elif len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[i : i + 2] for i in range(len(run) - 1))
    tokens.update(t.lower() for t in TOKEN_RE.findall(text))
    return tokens - STOP_TOKENS


def plain_lines(text: str) -> list[str]:
    """コードブロックと URL を除き、インラインコードの囲みを外した行

    段落を折り返した行と、箇条書きの続きの行は、前の行につなげて 1 行にする。
    """
    text = FENCE_RE.sub("\n", normalize(text))
    text = INLINE_CODE_RE.sub(lambda m: m.group(2), text)
    lines: list[str] = []
    for line in URL_RE.sub(" ", text).split("\n"):
        if lines and continues(lines[-1], line):
            prev = lines[-1].rstrip()
            cur = line.strip()
            space = " " if prev[-1:].isascii() and cur[:1].isascii() else ""
            lines[-1] = prev + space + cur
        else:
            lines.append(line)
    return lines


def block_line(line: str) -> bool:
    """段落の続きにならない行 (空行・見出し・表・区切り線)"""
    return (
        not line.strip()
        or bool(HEADING_RE.match(line))
        or bool(TABLE_ROW_RE.match(line))
        or bool(MARKUP_LINE_RE.match(line))
    )


def continues(previous: str, line: str) -> bool:
    """line が前の行 (段落か箇条書き) の続きか"""
    return not (
        block_line(previous) or block_line(line) or MARKUP_PREFIX_RE.match(line)
    )


def clauses(sentence: str) -> list[str]:
    """文を「、」で節に分ける。内容の少ない節 (「ただし」「なお」など) は次の節につなげる"""
    result: list[str] = []
    pending = ""
    for part in re.split(r"(?<=、)|(?<=,)(?!\d)", sentence):
        pending += part
        if len(content_tokens(pending)) >= MIN_CLAUSE_TOKENS:
            result.append(pending)
            pending = ""
    if pending:
        if result:
            result[-1] += pending
        else:
            result.append(pending)
    return result


def critical_sentences(text: str) -> list[tuple[str, list[tuple[str, set[str]]]]]:
    """確かめる文と、確かめる節 (重複は 1 つ)

    否定・条件・例外・確かさなどの言葉か、数値を含む節を確かめる
    (人の名前は、言葉の種類か数値と同じ節にあるときに、対応する行にあるかを見る)。
    """
    seen: dict[str, list[tuple[str, set[str]]]] = {}
    for line in plain_lines(text):
        if not line.strip() or MARKUP_LINE_RE.match(line) or HEADING_RE.match(line):
            continue
        line = MARKUP_PREFIX_RE.sub("", line).replace("**", "")
        for part in re.split(r"(?<=[。!?])", line):
            part = part.strip(" \t|")
            if part in seen or len(content_tokens(part)) < MIN_TOKENS:
                continue
            found = [(c, marker_groups(c)) for c in clauses(part)]
            found = [(c, g) for c, g in found if g or number_keys(c)]
            if found:
                seen[part] = found
    return list(seen.items())


HEADING_RE = re.compile(r"^[ \t]*(#{1,6})[ \t]+(.*)$")
LABEL_RE = re.compile(r"^[ \t*]*([^:。]{1,20}):")
CONDITION_MARK = "場合"  # 条件の形の行に足す言葉 (marker_groups が「条件」と判断する)
TABLE_ROW_RE = re.compile(r"^[ \t]*\|")


def parent_context(line: str) -> str:
    """子の箇条書きに付ける、親の行の見出し (「予算:」などの見出しか、最初の文)"""
    body = MARKUP_PREFIX_RE.sub("", line)
    label = LABEL_RE.match(body)
    if label:
        return label.group(1)
    return re.split(r"(?<=[。!?])", body, maxsplit=1)[0]


def context_units(text: str) -> list[tuple[str, str]]:
    """圧縮後の文書の行 (文) ごとの (内容を探す範囲, 言葉の種類と数値を探す範囲)

    行に対応する元の文は、その行の見出し・表の列名・親の箇条書きも合わせて読むと
    意味が通ることが多い。内容の語は親の箇条書きの行全体からも探すが、否定・条件などの
    言葉と数値は、その行 (文) と見出し・列名・親の行の見出し (「予算:」など) からだけ探す
    (親の行の別の文にある言葉で、対応したことにしない)。
    """
    units: list[tuple[str, str]] = []
    headings: list[tuple[int, str]] = []
    parents: list[tuple[int, str, str]] = []  # (字下げ, 行全体, 行の見出し)
    table_header: str | None = None
    for line in plain_lines(text):
        if not line.strip():
            parents, table_header = [], None
            continue
        heading = HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            headings = [h for h in headings if h[0] < level] + [
                (level, heading.group(2))
            ]
            parents, table_header = [], None
            joined = " ".join(h for _, h in headings)
            units.append((joined, joined))
            continue
        if MARKUP_LINE_RE.match(line):
            continue
        context = [h for _, h in headings]
        if TABLE_ROW_RE.match(line):
            if table_header is None:
                table_header = line
            else:
                context.append(table_header)
        content_context, local_context = list(context), list(context)
        indent = len(line) - len(line.lstrip())
        if MARKUP_PREFIX_RE.match(line):
            parents = [p for p in parents if p[0] < indent]
            content_context += [whole for _, whole, _ in parents]
            local_context += [label for _, _, label in parents]
            parents.append((indent, line, parent_context(line)))
        # 1 行に文が複数あれば文ごとに分ける (行の頭の「予算:」のような見出しは各文に付ける)
        sentences = [x for x in re.split(r"(?<=[。!?])", line) if x.strip()]
        label = LABEL_RE.match(MARKUP_PREFIX_RE.sub("", line))
        # 表の行と「見出し: 内容」の行は、それ自体が「条件: 結果」の形 (条件の言葉があるとみなす)
        conditional = [CONDITION_MARK] if label or TABLE_ROW_RE.match(line) else []
        for i, sentence in enumerate(sentences):
            extra = [label.group(1)] if label and i else []
            units.append(
                (
                    " ".join([*content_context, *extra, sentence]),
                    " ".join([*local_context, *extra, *conditional, sentence]),
                )
            )
    return units


Unit = tuple[set[str], set[str], set[str]]  # (内容の語, 言葉の種類, 人名・数値)


def match_clause(clause: str, groups: set[str], units: list[Unit]) -> str | None:
    """節に対応する行があれば None、無ければ理由"""
    tokens = content_tokens(clause)
    if not tokens:
        return None
    facts = fact_keys(clause)
    best_cover, best_reason = 0.0, ""
    for unit_tokens, unit_groups, unit_facts in units:
        matched = len(tokens & unit_tokens)
        cover = matched / len(tokens)
        if cover < COVERAGE or matched < min(MIN_MATCH, len(tokens)):
            continue
        missing = groups - unit_groups
        missing_facts = facts - unit_facts
        if not missing and not missing_facts:
            return None
        if cover > best_cover:
            best_cover = cover
            if missing:
                labels = "・".join(n for n, _ in MARKER_GROUPS if n in missing)
                best_reason = f"「{labels}」の言葉が無い"
            else:
                shown = ", ".join(sorted(missing_facts))
                best_reason = f"対応する行に {shown} が無い"
    return best_reason or "対応する行が見つからない"


def unmatched_sentences(old: str, new: str) -> list[tuple[str, str]]:
    """元の文書の要確認の文のうち、圧縮後に対応する行が無いもの (文, 理由)

    否定・条件などの言葉を含む節ごとに、内容の 6 割以上と同じ種類の言葉がそろった行
    (見出し・表の列名・親の箇条書きを含む) を探す。
    """
    units = [
        (content_tokens(content), marker_groups(local), fact_keys(local))
        for content, local in context_units(new)
    ]
    result = []
    for sentence, found in critical_sentences(old):
        for clause, groups in found:
            reason = match_clause(clause, groups, units)
            if reason:
                result.append((sentence, reason))
                break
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
    else:
        total = sum(len(v) for v in lost.values())
        lines.append(f"- 消えた重要語 (元の文書にあって、圧縮後に無いもの): {total} 件")
        for attr, label in CATEGORIES:
            keys = lost.get(attr)
            if not keys:
                continue
            shown = ", ".join(show(k) for k in keys[:SHOW_LIMIT])
            more = (
                f" ほか {len(keys) - SHOW_LIMIT} 件" if len(keys) > SHOW_LIMIT else ""
            )
            lines.append(f"  - {label}: {shown}{more}")
    unmatched = unmatched_sentences(old, new)
    if not unmatched:
        lines.append("- 要確認の文: なし")
    else:
        lines.append(
            "- 要確認の文 (否定・条件・例外・確かさなどの言葉か数値を含む元の文で、"
            f"圧縮後に対応する行が見つからないもの): {len(unmatched)} 件"
        )
        for sentence, reason in unmatched[:SHOW_LIMIT]:
            text = sentence if len(sentence) <= 80 else sentence[:80] + "…"
            lines.append(f"  - {text} → {reason}")
        if len(unmatched) > SHOW_LIMIT:
            lines.append(f"  - ほか {len(unmatched) - SHOW_LIMIT} 件")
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
