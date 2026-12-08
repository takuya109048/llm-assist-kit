"""文書を圧縮するパッチを適用し、圧縮の結果 (文字数と、消えた重要語) を表示する

使い方 (プロジェクトのフォルダで):
    ... | python check.py              # 標準入力のパッチを適用 (PowerShell のヒアストリングを渡す)
    python check.py -f patch.txt       # ファイルから
    python check.py --compare 元.md 新.md  # 2 つのファイルを比べるだけ (パッチは使わない)
    ... | python check.py --source 議事録.md  # 資料から新しく書いた文書・スライドを資料と比べる

パッチの適用は、となりの apply-patch スキルの apply.py にそのまま任せる。
適用の前後でパッチが触ったファイルの内容を比べ、次を表示する:

- 文字数 (空白・改行と Markdown の記号を除く) と行数の変化
- 元の文書にあって、圧縮後の文書に無くなった重要語
  (数値と単位・人や組織の名前・URL・コード・英字の語・かぎかっこの語・カタカナ語)
- 要確認の文: 否定・禁止・条件・例外・義務・確かさの言葉を含む元の文のうち、
  圧縮後の文書に「内容が同じで、同じ種類の言葉もある行」が見つからないもの
  (禁止が消えた、「検討中」が言い切りになった、ただし書きが消えた、以上が以下になった、などを見つける)
- 別名の組: 「塗装ロボット (R-03)」のような名前と識別子の組のうち、圧縮後に片方が消えたもの・
  1 か所も並んで書かれていないもの

どれも、LLM が意図して削ったものか、落としてはいけない情報かを見直すための手がかり。

--source を付けると、パッチの前の内容ではなく、指定した資料 (議事録・仕様・メモなど) と比べる
(資料をもとに文書を新しく書いた・書き足したとき)。書いたファイルが Marp のスライド
(`marp: true`) なら、スライドは要点だけを載せるものなので、確かめる項目を絞る:
載せていない数値・名前の一覧と、載せた行の値・言葉の誤り (否定が消えた、値が入れ替わった、
以上・以下が逆になった、別名の組の片方だけが残った) だけを出す。

パッチの後ろ (`*** End Patch` の次の行から) に `*** Begin Map` 〜 `*** End Map` で、
圧縮で行った言い換えの申告 (JSON) を付けられる:

    {"same": {"元の言い方": "新しい言い方"},
     "merged": [{"from": "元の文", "to": "まとめた先の行の一部"}],
     "pairs": [["装置名", "機番"]]}

申告は照合に使うが、元の文書・圧縮後の文書に実在しないもの、否定・条件などの言葉の種類や
以上・以下の向きが変わるもの、別名の組を 1 つにするものは認めない。使った申告は結果に一覧で出す。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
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
# スライドの形と、本文が入りきるかを調べる (となりの marp-slides スキルの PPTX の書き出しと同じ計算)
MARP_PY = HERE.parent / "marp-slides" / "editable_pptx.py"

SHOW_LIMIT = 20  # 種類ごとに表示する消えた語の数
NOT_FOUND = "対応する行が見つからない"  # 要確認の文の理由 (対応する行そのものが無い)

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
    rf"(?<![A-Za-z0-9_.])(?<![A-Za-z][-_])"
    rf"(\d+(?:,\d{{3}})*(?:\.\d+)?)(?:[ \t]*({UNITS})(?![A-Za-z]))?"
)
# 英字と数字を含む識別子 (E1001・R-03・v2 など。どの行の値かを比べる)
IDENT_RE = re.compile(r"(?<![A-Za-z0-9_.-])[A-Za-z][A-Za-z_-]*\d[A-Za-z0-9_-]*")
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


def katakana_stem(word: str) -> str:
    """カタカナ語の語末の長音を外す (「サーバー」と「サーバ」を同じ語とみなす)"""
    return word.rstrip("ー") or word


KATAKANA_STEMS = frozenset(katakana_stem(w) for w in KATAKANA_STOPWORDS)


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


def drop_heading_numbers(text: str) -> str:
    """見出しの行の、単位の付かない数値 (「議題1」「第2章」の番号) を消す

    見出しの番号は、構成を組み替えると変わるのが普通なので、消えても情報が減らない。
    """

    def drop(line: str) -> str:
        if not (HEADING_RE.match(line) or TEXT_HEADING_RE.match(line)):
            return line
        return NUMBER_RE.sub(lambda m: m.group(0) if m.group(2) else " ", line)

    return "\n".join(drop(line) for line in text.split("\n"))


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
    rest = drop_heading_numbers(LIST_NUMBER_RE.sub(" ", rest))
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
    katakana = {
        k
        for k in (k.rstrip("・") for k in KATAKANA_RE.findall(rest))
        if katakana_stem(k) not in KATAKANA_STEMS
    }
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
    if category == "katakana":
        return katakana_stem(key) in new_text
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
            r"ない|なく|無い|無く|ません|せず|(?<![まわ必])ず(?:[、。にとも]|(?=[一-龯]))"
            r"|禁止|不可|不要|なし|無し"
        ),
    ),
    (
        "限定・例外",
        re.compile(
            r"のみ|だけ|以外|除[くきいけ]|ただし|但し|例外|限[りるら]|原則"
            r"|最大|最小|最低|上限|下限"
        ),
    ),
    (
        "条件",
        re.compile(
            r"場合|とき[はに、]|際[はに、]|(?<![0-9同])(?<![0-9] )時[はのに]|(?<![名午以])前(?:に|$|(?=[)）]))|(?<![最午今])後(?:に|$|(?=[)）]))"
            r"|以上(?!の)|以下(?!の)|未満|以前|以降|超え"
            r"|(?<![もあ])たら(?![すしさせ])|なら(?![なずびでれ])"
        ),
    ),
    ("義務", re.compile(r"必ず|必須|必要")),
    (
        "見込み",
        re.compile(r"予定|見込(?!み?客)|目標|想定"),
    ),  # 「見込み客」は見込みではない
    ("おおよそ", re.compile(r"約(?=[ \t]*\d)|およそ|ほぼ|おおむね|概ね|大筋|程度")),
    ("未確定", re.compile(r"検討|未定|未決定|可能性|暫定|かもしれ")),
    ("許可", re.compile(r"構わ|かまわ|差し支え|(?<!不)可(?!能)|てもよい|ても良い")),
]
# 範囲の向き。同じ「条件」でも、以上 (下限) と以下 (上限) が入れ替わると意味が逆になる
DIRECTIONS = [
    # 「以上のように」「以上です」(ここまでの内容) は範囲ではない
    (
        "以上",
        re.compile(
            r"以上(?!の?(?:よう|とおり|通り)|です|となります)|超|上回|以降|より多|より後"
        ),
    ),
    ("以下", re.compile(r"以下|未満|以内|下回|以前|まで|より少|より前")),
]
# 読み手へのお願い・挨拶 (前置きとして削ってよい言い方。言葉の種類を判断する前に外す)
READER_PHRASE_RE = re.compile(
    r"(?:必ず)?(?:お読み|ご一読|ご確認|ご注意|ご了承|ご協力)(?:ください|下さい|いただけ[^。、]*)"
    r"|幸いです|よろしくお願い[^。、]*"
)
# 言葉の種類を判断する前に外す言い方 (その種類ではないもの)
NOT_MARKER_RE = re.compile(
    r"だけでなく|だけではなく|のみならず|のみでなく|ばかりでなく"  # 「〜だけでなく」は限定ではない
    r"|検討(?:の|した|を重ねた|を経た)結果"  # 検討を終えて決まったこと (未確定ではない)
)
# 「必要な場合」「必要に応じて」は義務ではなく条件
NEEDED_IF_RE = re.compile(r"必要(?:な(?:場合|とき|際)|に応じ|があれば|であれば|なら)")
# 「A ではなく B」は否定ではなく対比 (否定の言葉として数えない)
CONTRAST_RE = re.compile(r"ではなく|でなく")
# 「構いません」などは否定ではなく許可 (否定の言葉として数えない)
PERMISSIVE_RE = re.compile(
    r"構いません|構わない|かまいません|かまわない|差し支えない|差し支えありません"
    r"|問題ない|問題ありません"
)
# 「〜しなければならない」「〜しないといけません」などは否定ではなく義務 (否定の言葉として数えない)
OBLIGATION_RE = re.compile(
    r"(?:なければ|なくては|なくちゃ|ないと|ねば)"
    r"(?:ならな[いかく]|ならず|なりません|いけな[いかく]|いけません|だめ|ダメ)"
    r"|ざるを得(?:ない|ません)"
)
CJK_RUN_RE = re.compile(r"[一-龯々]+|[ァ-ヺ][ァ-ヺー]+")
TOKEN_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9_.+#-]*[A-Za-z0-9+#]|[A-Za-z]{2,}|(?<![A-Za-z0-9])[A-Z](?![A-Za-z0-9])"
    r"|\d+(?:\.\d+)?"
)
# 内容の比較に使わない語 (言葉の種類の側で見るもの・どこにでも出るもの)
STOP_TOKENS = frozenset(
    """禁止 不可 不要 無し 以外 但し 例外 場合 以上 以下 未満 以前 以降 必須 必要 予定 見込 目標
    想定 検討 未定 未決 決定 可能 能性 暫定 注意 内容 発生 実施 実行 必 際 仮 可 不 未 無 時 前
    後 超 以内 下回 上回 原則 最大 最小 最低 上限 下限 程度 大筋 概 約 認""".split()
)
# 元の節の内容の語のうち、この割合以上 (かつ 2 語以上) が 1 つの行 (と見出し・親の行) にあれば
# 対応とみなす。語が 2 つしかない節は、2 つともそろう必要がある
COVERAGE = 0.5
# スライドは短い行に言い換えるので、一部の語 (「招待状」) が重なるだけの別の事実の行と
# 取り違えやすい。資料の節の語の、この割合以上がそろう行だけを対応とみなす
BRIEF_COVERAGE = 0.75
MIN_MATCH = 2
MIN_TOKENS = 2  # 内容がこれより少ない文は見ない
MIN_CLAUSE_TOKENS = 2  # 内容がこれより少ない節は、次の節とつなげて 1 つの節にする


def number_keys(text: str) -> set[str]:
    """数値 (単位と組。番号付きリストの番号は除く)"""
    text = LIST_NUMBER_RE.sub(" ", text)
    return {n.replace(",", "") + unit for n, unit in NUMBER_RE.findall(text)}


def fact_keys(text: str) -> set[str]:
    """節に含まれる数値と、人・組織の名前と、識別子"""
    names = {n for n in NAME_RE.findall(text) if n not in NAME_STOPWORDS}
    return number_keys(text) | names | set(IDENT_RE.findall(text))


def fact_kind(key: str) -> str:
    """数値・名前・識別子の種類 (数値は単位ごと。入れ替わりは同じ種類の中で見る)"""
    if IDENT_RE.fullmatch(key):
        return "識別子"
    number = re.match(r"\d+(?:\.\d+)?", key)
    if number:
        return "数値" + key[number.end() :]
    return "名前"


def conflicting(facts: set[str], others: set[str]) -> bool:
    """同じ種類の値が、片方にしか無いものとして両方にあるか (値の入れ替わり)"""
    missing = {fact_kind(k) for k in facts - others}
    return bool(missing & {fact_kind(k) for k in others - facts})


# 語の後ろに付いて時・場面を表す漢字 (3 文字以上の漢字の並びの最後なら外して比べる)
SUFFIX_KANJI = frozenset("時中前後際")
# 数値に付く単位の漢字 1 文字 (内容の語としては数えない)
UNIT_KANJI = frozenset("年月日時分秒週回件名人台個円万億割倍歳行字枚点社度階")


def core_tokens(text: str, tokens: set[str]) -> set[str]:
    """内容の語のうち、数値・単位・人や組織の名前・識別子を除いたもの

    行が対応しているかは、この語で見る (数値や名前が同じだけの別の行に対応させない。
    数値と名前は、対応した行にあるかを別に確かめる)。
    """
    facts = {t.lower() for t in fact_keys(text)}
    for name in NAME_RE.findall(text):
        facts |= content_tokens(name)
    core = {
        t
        for t in tokens
        if t not in facts
        and t not in UNIT_KANJI
        and not re.fullmatch(r"\d+(?:\.\d+)?", t)
    }
    return core or tokens


def marker_groups(text: str) -> set[str]:
    """文に含まれる言葉の種類"""
    text = NOT_MARKER_RE.sub("", READER_PHRASE_RE.sub("", text))
    text = NEEDED_IF_RE.sub("場合", CONTRAST_RE.sub("、", text))
    groups = {"許可"} if PERMISSIVE_RE.search(text) else set()
    if OBLIGATION_RE.search(text):
        groups.add("義務")
    text = OBLIGATION_RE.sub("", PERMISSIVE_RE.sub("", text))
    groups |= {name for name, pattern in MARKER_GROUPS if pattern.search(text)}
    return groups


# 消えると範囲が無くなる言葉 (「まで」「以降」は、期限の形にしても意味が残るので含めない)
RANGE_RE = re.compile(
    r"以上(?!の?(?:よう|とおり|通り)|です|となります)|以下|未満|超|以内|上回|下回"
)


def directions(text: str) -> set[str]:
    """文に含まれる範囲の向き (以上・以下)"""
    return {name for name, pattern in DIRECTIONS if pattern.search(text)}


def has_range(text: str) -> bool:
    """以上・以下などの範囲の言葉があるか"""
    return bool(RANGE_RE.search(text))


def content_tokens(text: str) -> set[str]:
    """文の内容を表す語

    漢字は 2 文字ずつ (1 文字だけならその字。動詞の「置く」「置かない」も同じ字になる)、
    カタカナ語は 1 語として (語末の長音は外す)、英字の語と数値はそのまま。
    """
    tokens = set()
    text = READER_PHRASE_RE.sub("", text)
    for m in CJK_RUN_RE.finditer(text):
        run = m.group()
        if run[0] >= "ァ" and run[0] <= "ヺ":
            tokens.add(katakana_stem(run))
            continue
        if (
            len(run) >= 2
            and run[0] in UNIT_KANJI
            and text[m.start() - 1 : m.start()].isdigit()
        ):
            run = run[
                1:
            ]  # 「15分程度」「3日以内」の単位は数値の側 (「分程」「日以」を語にしない)
        if len(run) >= 3 and run[-1] in SUFFIX_KANJI:
            run = run[
                :-1
            ]  # 「退勤時」「休業中」は「退勤」「休業」で比べる (「出勤時」と混ざらない)
        if len(run) == 1:
            tokens.add(run)
        else:
            tokens.update(run[i : i + 2] for i in range(len(run) - 1))
    tokens.update(t.lower() for t in TOKEN_RE.findall(text))
    return tokens - STOP_TOKENS


# Marp のディレクティブ (`<!-- _class: table -->`)。スライドの見た目の指定で、内容ではない
DIRECTIVE_RE = re.compile(r"^[ \t]*<!--[ \t]*_?[A-Za-z]+[ \t]*:[^\n]*?-->[ \t]*$", re.M)


def plain_lines(text: str) -> list[str]:
    """コードブロックと URL を除き、インラインコードの囲みを外した行

    段落を折り返した行と、箇条書きの続きの行は、前の行につなげて 1 行にする。
    """
    text = FENCE_RE.sub("\n", normalize(text))
    text = DIRECTIVE_RE.sub("", text)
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
        or bool(TEXT_HEADING_RE.match(line))
        or bool(TABLE_ROW_RE.match(line))
        or bool(MARKUP_LINE_RE.match(line))
    )


def continues(previous: str, line: str) -> bool:
    """line が前の行 (段落か箇条書き) の続きか

    箇条書きの続きは字下げした行だけ (テキストの文書の「1. 見出し」の次の行をつなげない)。
    """
    if LIST_ITEM_RE.match(previous) and not line[:1].isspace():
        return False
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


def critical_sentences(
    text: str, names: bool = False
) -> list[tuple[str, list[tuple[str, set[str]]]]]:
    """確かめる文と、確かめる節 (重複は 1 つ)

    否定・条件・例外・確かさなどの言葉か、数値を含む節を確かめる
    (人の名前は、言葉の種類か数値と同じ節にあるときに、対応する行にあるかを見る)。
    names なら、人や組織の名前だけを含む節 (「担当は佐藤さん」) も確かめる。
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
            found = [
                (c, g)
                for c, g in found
                if g or number_keys(c) or (names and NAME_RE.search(c))
            ]
            if found:
                seen[part] = found
    return list(seen.items())


HEADING_RE = re.compile(r"^[ \t]*(#{1,6})[ \t]+(.*)$")
# テキストの文書の見出し (「■ 休業期間」「【お知らせ】〜」)
TEXT_HEADING_RE = re.compile(r"^[ \t]*([■□◆◇▼▽【])")
LIST_ITEM_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+")
LABEL_RE = re.compile(r"^[ \t*]*([^:。]{1,30}):")
CONDITION_MARK = "場合"  # 条件の形の行に足す言葉 (marker_groups が「条件」と判断する)
TABLE_ROW_RE = re.compile(r"^[ \t]*\|")


def parent_context(line: str) -> str:
    """子の箇条書きに付ける、親の行の見出し (「予算:」などの見出しか、最初の文)"""
    body = MARKUP_PREFIX_RE.sub("", line)
    label = LABEL_RE.match(body)
    if label:
        return label.group(1)
    return re.split(r"(?<=[。!?])", body, maxsplit=1)[0]


def context_units(text: str) -> list[tuple[str, str, str]]:
    """圧縮後の文書の行 (文) ごとの (内容を探す範囲, 言葉の種類と数値を探す範囲, 行)

    行に対応する元の文は、その行の見出し・表の列名・親の箇条書きも合わせて読むと
    意味が通ることが多い。内容の語は親の箇条書きの行全体からも探すが、否定・条件などの
    言葉と数値は、その行 (文) と見出し・列名・親の行の見出し (「予算:」など) からだけ探す
    (親の行の別の文にある言葉で、対応したことにしない)。
    """
    units: list[tuple[str, str, str]] = []
    headings: list[tuple[int, str]] = []
    parents: list[tuple[int, str, str]] = []  # (字下げ, 行全体, 行の見出し)
    table_header: str | None = None
    for line in plain_lines(text):
        if not line.strip():
            parents, table_header = [], None
            continue
        heading = HEADING_RE.match(line)
        text_heading = TEXT_HEADING_RE.match(line)
        if heading or text_heading:
            if heading:
                level, title = len(heading.group(1)), heading.group(2)
            else:
                level, title = (
                    (1 if line.lstrip().startswith("【") else 2),
                    line.strip(),
                )
            headings = [h for h in headings if h[0] < level] + [(level, title)]
            parents, table_header = [], None
            joined = " ".join(h for _, h in headings)
            units.append((joined, joined, line))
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
        # 番号付きリストの番号は値ではないので外す (「1.」を数値として数えない)
        body = LIST_NUMBER_RE.sub("", line) if LIST_ITEM_RE.match(line) else line
        sentences = [x for x in re.split(r"(?<=[。!?])", body) if x.strip()]
        label = LABEL_RE.match(MARKUP_PREFIX_RE.sub("", line))
        # 表の行と「見出し: 内容」の行は、それ自体が「条件: 結果」の形 (条件の言葉があるとみなす)
        conditional = [CONDITION_MARK] if label or TABLE_ROW_RE.match(line) else []
        for i, sentence in enumerate(sentences):
            extra = [label.group(1)] if label and i else []
            units.append(
                (
                    " ".join([*content_context, *extra, sentence]),
                    " ".join([*local_context, *extra, *conditional, sentence]),
                    line,
                )
            )
    return units


@dataclass
class Unit:
    """圧縮後の文書の 1 文と、照合に使うもの"""

    tokens: set[str]  # 内容の語 (見出し・親の箇条書きの行を含む)
    groups: set[str]  # 言葉の種類
    facts: set[str]  # 人名・数値
    directions: set[str]  # 範囲の向き (以上・以下)
    line: str  # その文がある行 (申告の「まとめた先」を探す)
    own_facts: set[str]  # その行だけにある人名・数値 (見出しの「(4台)」などを除く)
    own_tokens: set[str]  # その行だけにある内容の語


def make_units(new: str) -> list[Unit]:
    return [
        Unit(
            content_tokens(content),
            marker_groups(local),
            fact_keys(local),
            directions(local),
            compact(line),
            fact_keys(LIST_NUMBER_RE.sub("", line)),
            content_tokens(line),
        )
        for content, local, line in context_units(new)
    ]


def value_reason(reason: str) -> bool:
    """lacking の理由が、数値・名前が無いことか (言葉の種類・範囲の向きではない)"""
    return not reason.startswith("「") and not reason.endswith("が逆")


def long_tokens(tokens: set[str]) -> set[str]:
    """2 文字以上の語 (無ければそのまま)。スライドの短い行は、漢字 1 文字の重なりで対応させない"""
    return {t for t in tokens if len(t) >= 2} or tokens


def reversed_direction(wanted: set[str], found: set[str]) -> bool:
    """以上が以下に (以下が以上に) なっているか"""
    return bool(wanted) and not (wanted & found) and bool(found - wanted)


def lacking(
    clause_groups: set[str],
    clause_dirs: set[str],
    clause_range: bool,
    clause_facts: set[str],
    groups: set[str],
    dirs: set[str],
    facts: set[str],
) -> str | None:
    """対応する行に足りないもの (無ければ None)"""
    missing = clause_groups - groups
    if missing:
        labels = "・".join(n for n, _ in MARKER_GROUPS if n in missing)
        return f"「{labels}」の言葉が無い"
    if reversed_direction(clause_dirs, dirs):
        return "以上・以下の向きが逆"
    if clause_range and not dirs:
        return "「以上・以下」などの範囲の言葉が無い"
    missing_facts = clause_facts - facts
    if missing_facts:
        return f"{', '.join(sorted(missing_facts))} が無い"
    return None


def at_line(where: str, reason: str) -> str:
    """lacking の理由に、どの行のことかを付ける"""
    if reason.startswith("「"):
        return reason if where == "対応する行" else f"{where}に{reason}"
    if reason.endswith("が逆"):
        return f"{where}の{reason}"
    return f"{where}に {reason}"


# 行の重なり (数値と名前を除いた内容の重なり, 同じ数値・名前の数, 内容全体の重なり)
Overlap = tuple[float, int, float]


def match_clause(
    clause: str,
    groups: set[str],
    units: list[Unit],
    brief: bool = False,
    claimed: dict[int, Overlap] | None = None,
    ok_out: dict[int, Overlap] | None = None,
) -> str | None:
    """節に対応する行があれば None、無ければ理由

    内容の語が半分以上重なる行のうち、言葉の種類・数値・名前・範囲の向きがそろう行を探す。
    ただし、数値と名前を除いた内容の語がもっと重なる行が別にあり、そちらには元の文と
    違う数値・名前があるなら、値が別の対象と入れ替わったとみて、その理由を返す
    (担当者・期限の入れ替えを見つける)。
    brief (スライド) なら、数値・名前は載せなくてよいので、無いだけの行はそろう行とみなし、
    その行自体に同じ種類の別の値がある行 (入れ替わり) だけを足りない行とする。また、claimed の行
    (ほかの文とそろう行と、その重なり) は、この節よりほかの文とよく重なるなら、言葉の種類・範囲の
    向きが違っても、この節の行とはみなさない (資料の「±5℃以内」と「±5℃を超えたら止める」のうち、
    後の文だけを載せた行など)。ok_out には、そろう行の番号と重なりを入れる。
    """
    tokens = content_tokens(clause)
    if not tokens:
        return None
    core = core_tokens(clause, tokens)
    if brief:
        tokens, core = long_tokens(tokens), long_tokens(core)
    facts, dirs, ranged = fact_keys(clause), directions(clause), has_range(clause)
    no_line: Overlap = (-1.0, -1, -1.0)
    ok_core = no_line  # そろう行の重なり
    swapped_core = no_line  # 元の文と違う数値・名前がある行の重なり
    need = BRIEF_COVERAGE if brief else COVERAGE
    worst: tuple[float, int, float] = (-1.0, -1, -1.0)
    worst_reason = ""
    for index, unit in enumerate(units):
        matched = len(tokens & unit.tokens)
        cover = matched / len(tokens)
        core_matched = len(core & unit.tokens)
        core_cover = core_matched / len(core)
        full_ok = cover >= need and matched >= min(MIN_MATCH, len(tokens))
        core_ok = core_cover >= need and core_matched >= min(MIN_MATCH, len(core))
        overlap = (core_cover, len(facts & unit.facts), cover)
        if not (full_ok or core_ok):
            continue
        if brief and not tokens & unit.own_tokens:
            continue  # 表紙のタイトルなど、見出しの語だけで重なる行は対応とみなさない
        reason = lacking(
            groups, dirs, ranged, facts, unit.groups, unit.directions, unit.facts
        )
        unit_facts = unit.own_facts if brief else unit.facts
        if brief and reason and value_reason(reason):
            if not conflicting(facts, unit_facts):
                reason = None  # 値を載せていないだけ
        if reason is None:
            ok_core = max(ok_core, overlap)
            # 行そのもの (見出し・表紙のタイトルではなく) と 2 語以上重なる行だけを取る
            if ok_out is not None and len(tokens & unit.own_tokens) >= MIN_MATCH:
                ok_out[index] = max(ok_out.get(index, no_line), overlap)
            continue
        if (
            claimed
            and index in claimed
            and claimed[index] >= overlap
            and not value_reason(reason)
        ):
            continue
        # 入れ替わりとみなすのは、2 文字以上の語が 2 つ以上重なる行だけ (漢字 1 文字は弱い)
        strong = sum(len(t) >= 2 for t in core & unit.tokens)
        if core_ok and strong >= 2 and conflicting(facts, unit_facts):
            swapped_core = max(swapped_core, overlap)
        rank = (core_cover if core_ok else 0.0, len(facts & unit.facts), cover)
        if rank > worst:
            worst, worst_reason = rank, at_line("対応する行", reason)
    if ok_core > no_line and ok_core >= swapped_core:
        return None
    return worst_reason or NOT_FOUND


def match_merged(
    sentence: str,
    found: list[tuple[str, set[str]]],
    merged: list[tuple[str, str]],
    units: list[Unit],
) -> str | None:
    """申告で「まとめた」とされた文を、まとめた先の行と照らし合わせる

    申告が無ければ "" を返す。まとめた先の行に、元の文の言葉の種類・数値・名前・範囲の向きが
    そろっていれば None、足りなければ理由。
    """
    whole = compact(sentence)
    for old, new in merged:
        old_c = compact(old)
        if not (old_c in whole and len(old_c) * 2 >= len(whole)) and whole not in old_c:
            continue
        targets = [u for u in units if compact(new) in u.line]
        if not targets:
            continue
        groups = set().union(*(u.groups for u in targets))
        dirs = set().union(*(u.directions for u in targets))
        facts = set().union(*(u.facts for u in targets))
        reason = lacking(
            set().union(*(g for _, g in found)),
            set().union(*(directions(c) for c, _ in found)),
            any(has_range(c) for c, _ in found),
            set().union(*(fact_keys(c) for c, _ in found)),
            groups,
            dirs,
            facts,
        )
        return None if reason is None else at_line("まとめた先の行", reason)
    return ""


def match_topic(
    sentence: str, found: list[tuple[str, set[str]]], units: list[Unit]
) -> str | None:
    """スライドで、確かめる節に対応する行が無いとき、文のほかの節 (主題) で行を探す

    「スマホからの打刻は、確認が終わるまで使えません」が「スマホからの打刻はできる」に
    なった、のように、短い行に主題だけが残って否定・確かさの言葉が消えたものを見つける。
    主題の節の語がすべて (見出しではなく) その行にある行に、文の言葉の種類・範囲の向きが無ければ理由を返す
    (数値と名前は、入れ替わったときだけ)。そろう行が無ければ NOT_FOUND。
    確かめる節も主題として使う (「不在のときは、保全課に連絡」の「保全課に連絡」だけが残った行)。
    """
    groups = set().union(*(g for _, g in found))
    dirs = set().union(*(directions(c) for c, _ in found))
    ranged = any(has_range(c) for c, _ in found)
    facts = set().union(*(fact_keys(c) for c, _ in found))
    worst = None
    for topic in clauses(sentence):
        tokens = long_tokens(content_tokens(topic))
        if len(tokens) < MIN_MATCH:
            continue
        for unit in units:
            if not tokens <= unit.own_tokens:
                continue
            reason = lacking(
                groups, dirs, ranged, set(), unit.groups, unit.directions, set()
            )
            if reason is None and conflicting(facts, unit.own_facts):
                reason = f"{', '.join(sorted(facts - unit.own_facts))} が無い"
            if reason is None:
                return None
            worst = worst or at_line("対応する行", reason)
    return worst or NOT_FOUND


def unmatched_sentences(
    old: str,
    new: str,
    same: list[tuple[str, str]] | None = None,
    merged: list[tuple[str, str]] | None = None,
    brief: bool = False,
) -> list[tuple[str, str]]:
    """元の文書の要確認の文のうち、圧縮後に対応する行が無いもの (文, 理由)

    否定・条件などの言葉を含む節ごとに、内容の半分以上と同じ種類の言葉がそろった行
    (見出し・表の列名・親の箇条書きを含む) を探す。same (認めた言い換え) は、元の文を
    言い換えてから探す。merged (まとめた文) は、見つからなかった文をまとめた先の行と比べる。
    brief (資料から作ったスライド) なら、名前だけの節も確かめ、値を載せていないだけの行は
    そろう行とみなし、対応する行が無い文は主題の節で行を探す (match_topic)。
    """
    units = make_units(new)
    sentences = []
    for sentence, found in critical_sentences(old, names=brief):
        if same:
            replaced = substitute(sentence, same)
            if replaced != sentence:
                found = [
                    f for _, fs in critical_sentences(replaced, names=brief) for f in fs
                ]
        sentences.append((sentence, found))
    # スライドでは、どの文とそろう行かを先に調べる (ほかの文の行と取り違えない)
    owners: dict[int, list[tuple[int, Overlap]]] = {}
    if brief:
        for number, (_, found) in enumerate(sentences):
            ok: dict[int, Overlap] = {}
            for clause, groups in found:
                match_clause(clause, groups, units, brief, ok_out=ok)
            for index, overlap in ok.items():
                owners.setdefault(index, []).append((number, overlap))
    result = []
    for number, (sentence, found) in enumerate(sentences):
        claimed = {
            index: max(o for n, o in who if n != number)
            for index, who in owners.items()
            if any(n != number for n, _ in who)
        }
        reason = None
        for clause, groups in found:
            reason = match_clause(clause, groups, units, brief, claimed)
            if reason:
                break
        if brief and reason == NOT_FOUND:
            reason = match_topic(sentence, found, units)
        if reason and merged:
            merged_reason = match_merged(sentence, found, merged, units)
            if merged_reason != "":
                reason = merged_reason
        if reason:
            result.append((sentence, reason))
    return result


# ---------------------------------------------------------------------------
# 別名の組 (装置名と機番など、同じ物を指すが両方残すもの)
# ---------------------------------------------------------------------------

# 「塗装ロボット (R-03)」「経費システム (ES)」: 日本語の名前と、括弧の中の英字を含む識別子
PAIR_RE = re.compile(
    r"([一-龯々ァ-ヺーA-Za-z0-9_-]{2,30})[ \t]*\([ \t]*"
    r"([A-Za-z0-9][A-Za-z0-9_.\-/#]*)[ \t]*\)"
)


def compact(text: str) -> str:
    """照合用: 強調の記号と空白を除く"""
    return re.sub(r"\s+", "", normalize(text).replace("**", ""))


def searchable(text: str) -> str:
    """申告の言葉を探す文書 (折り返しをつなげ、強調の記号を除く)"""
    return "\n".join(plain_lines(text)).replace("**", "")


def loose(phrase: str) -> re.Pattern[str]:
    """空白の有無を問わずに phrase を探す正規表現"""
    chars = [c for c in normalize(phrase).replace("**", "") if not c.isspace()]
    return re.compile(r"[ \t]*".join(re.escape(c) for c in chars))


def substitute(text: str, same: list[tuple[str, str]]) -> str:
    """認めた言い換えで、元の言い方を新しい言い方に置き換える (長いものから)"""
    for old, new in sorted(same, key=lambda p: -len(p[0])):
        text = loose(old).sub(lambda _m, new=new: new, text)
    return text


def identifier(word: str) -> bool:
    """機番・型番・略称らしい語 (英字を含み、数字か 2 文字以上の大文字がある)"""
    letters = re.search(r"[A-Za-z]", word)
    upper = sum(c.isupper() for c in word)
    return bool(letters) and (bool(re.search(r"\d", word)) or upper >= 2)


def auto_pairs(old: str) -> list[tuple[str, str]]:
    """元の文書の「名前 (識別子)」の組"""
    pairs: list[tuple[str, str]] = []
    for name, ident in PAIR_RE.findall(searchable(old)):
        name = name.strip("_-")
        if (
            JAPANESE_RE.search(name)
            and identifier(ident)
            and ident not in name
            and (name, ident) not in pairs
        ):
            pairs.append((name, ident))
    return pairs


BOTH_MISSING = "どちらも無い"


def pair_problems(new: str, pairs: list[tuple[str, str]]) -> list[tuple[str, str, str]]:
    """別名の組のうち、圧縮後に片方が無いか、1 か所も並んで書かれていないもの"""
    lines = [compact(line) for line in plain_lines(new)]
    near = lines + [compact(content) for content, _, _ in context_units(new)]
    whole = "\n".join(lines)
    problems = []
    for name, ident in pairs:
        n, i = compact(name), compact(ident)
        if n not in whole and i not in whole:
            problems.append((name, ident, BOTH_MISSING))
        elif n not in whole:
            problems.append((name, ident, f"「{name}」が無い"))
        elif i not in whole:
            problems.append((name, ident, f"「{ident}」が無い"))
        elif not any(n in text and i in text for text in near):
            problems.append(
                (name, ident, "同じ行 (見出し・親の行を含む) に並んでいない")
            )
    return problems


# ---------------------------------------------------------------------------
# 言い換えの申告 (マップ)
# ---------------------------------------------------------------------------

MAP_BEGIN = "*** Begin Map"
NO_MAP = (
    "- 申告が付いていない: 言い換え・まとめた文は「消えた」「対応する行が見つからない」と"
    "出ることがある。次からは `*** End Patch` の次に `*** Begin Map` 〜 `*** End Map` "
    "の申告を必ず付ける (無ければ `{}`)"
)
MAP_END = "*** End Map"


@dataclass
class Declaration:
    kind: str  # same (言い換え) / merged (まとめた) / pairs (別名の組)
    old: str
    new: str


@dataclass
class Declarations:
    """パッチに付けられた申告と、どのファイルで使ったか"""

    items: list[Declaration]
    errors: list[str]
    used: set[int]


def split_map(text: str) -> tuple[str, str | None]:
    """最後の `*** End Patch` より後ろの `*** Begin Map` 〜 `*** End Map` を切り出す

    (マップを除いたパッチ, マップの中身) を返す。マップが無ければ中身は None。
    """
    lines = text.splitlines(keepends=True)
    ends = [i for i, line in enumerate(lines) if line.strip() == "*** End Patch"]
    start = ends[-1] + 1 if ends else 0
    begin = next(
        (i for i in range(start, len(lines)) if lines[i].strip() == MAP_BEGIN), None
    )
    if begin is None:
        return text, None
    stop = next(
        (i for i in range(begin + 1, len(lines)) if lines[i].strip() == MAP_END),
        len(lines),
    )
    body = "".join(lines[begin + 1 : stop])
    return "".join(lines[:begin] + lines[stop + 1 :]), body


def parse_map(body: str) -> Declarations:
    """マップ (JSON) を読む。形の違う項目は errors に入れて飛ばす"""
    result = Declarations([], [], set())
    try:
        data = json.loads(body)
    except json.JSONDecodeError as e:
        result.errors.append(f"マップの JSON を読めません ({e.lineno} 行目: {e.msg})")
        return result
    if not isinstance(data, dict):
        result.errors.append("マップは {...} (オブジェクト) で書いてください")
        return result

    def add(kind: str, old: object, new: object) -> None:
        if (
            isinstance(old, str)
            and isinstance(new, str)
            and old.strip()
            and new.strip()
        ):
            result.items.append(Declaration(kind, old.strip(), new.strip()))
        else:
            result.errors.append(f"{kind} の項目の形が違います: {old!r} → {new!r}")

    same = data.get("same", {})
    if isinstance(same, dict):
        for old, new in same.items():
            add("same", old, new)
    elif isinstance(same, list):
        for item in same:
            if isinstance(item, list) and len(item) == 2:
                add("same", item[0], item[1])
            else:
                add("same", item, None)
    for item in data.get("merged", []) if isinstance(data.get("merged"), list) else []:
        if isinstance(item, dict):
            add("merged", item.get("from"), item.get("to"))
        elif isinstance(item, list) and len(item) == 2:
            add("merged", item[0], item[1])
        else:
            add("merged", item, None)
    for item in data.get("pairs", []) if isinstance(data.get("pairs"), list) else []:
        if isinstance(item, list) and len(item) == 2:
            add("pairs", item[0], item[1])
        else:
            add("pairs", item, None)
    unknown = sorted(set(data) - {"same", "merged", "pairs"})
    if unknown:
        result.errors.append(f"知らない項目です: {', '.join(unknown)}")
    return result


def refusal(old: str, new: str, pairs: list[tuple[str, str]]) -> str | None:
    """認めない言い換えの理由 (認めるなら None)"""
    before, after = marker_groups(old), marker_groups(new)
    if before != after:
        lost = [n for n, _ in MARKER_GROUPS if n in before - after]
        if lost:
            return f"「{'・'.join(lost)}」の言葉が消える"
        added = [n for n, _ in MARKER_GROUPS if n in after - before]
        return f"「{'・'.join(added)}」の言葉が増える"
    if directions(old) != directions(new):
        return "以上・以下の向きが変わる"
    o, n = compact(old), compact(new)
    for name, ident in pairs:
        members = {compact(name), compact(ident)}
        in_old = {m for m in members if m in o}
        in_new = {m for m in members if m in n}
        if in_old - in_new and in_new:
            return f"別名の組 ({name} / {ident}) の片方を消す"
    return None


@dataclass
class Reviewed:
    """1 ファイル分の、認めた申告と報告の行"""

    same: list[tuple[str, str]]
    merged: list[tuple[str, str]]
    pairs: list[tuple[str, str]]
    lines: list[str]
    refused: int


def short(text: str, limit: int = 40) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


def review_declarations(
    declarations: Declarations, old: str, new: str, pairs: list[tuple[str, str]]
) -> Reviewed:
    """申告のうち、このファイルの元の文書にあるものを確かめる"""
    old_text, new_text = searchable(old), searchable(new)
    result = Reviewed([], [], [], [], 0)
    for index, item in enumerate(declarations.items):
        if item.kind == "pairs":
            if loose(item.old).search(old_text) and loose(item.new).search(old_text):
                declarations.used.add(index)
                result.pairs.append((item.old, item.new))
                result.lines.append(f"別名の組: 「{item.old}」と「{item.new}」")
            continue
        if not loose(item.old).search(old_text):
            continue
        declarations.used.add(index)
        shown = f"「{short(item.old)}」→「{short(item.new)}」"
        if not loose(item.new).search(new_text):
            result.lines.append(
                f"無効: {shown} (圧縮後の文書に「{short(item.new)}」が無い)"
            )
            result.refused += 1
            continue
        if item.kind == "merged":
            result.merged.append((item.old, item.new))
            result.lines.append(f"まとめた: {shown}")
            continue
        reason = refusal(item.old, item.new, pairs)
        if reason:
            result.lines.append(f"認めない: {shown} ({reason})")
            result.refused += 1
            continue
        result.same.append((item.old, item.new))
        note = (
            " (数値が変わる)" if number_keys(item.old) != number_keys(item.new) else ""
        )
        result.lines.append(f"言い換え: {shown}{note}")
    return result


def unused_declarations(declarations: Declarations) -> list[str]:
    """どのファイルの元の文書にも見つからなかった申告と、読めなかった申告"""
    lines = list(declarations.errors)
    for index, item in enumerate(declarations.items):
        if index in declarations.used:
            continue
        if item.kind == "pairs":
            lines.append(f"別名の組「{item.old}」「{item.new}」が元の文書に無い")
        else:
            lines.append(f"「{short(item.old)}」が元の文書に無い ({item.kind})")
    return lines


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


FRONT_MATTER_RE = re.compile(
    r"\A\ufeff?---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*$", re.M | re.S
)
MARP_RE = re.compile(r"^marp[ \t]*:[ \t]*true[ \t]*$", re.M | re.I)


def is_slides(text: str) -> bool:
    """Marp のスライド (先頭のフロントマターに `marp: true`) か"""
    m = FRONT_MATTER_RE.match(normalize(text))
    return bool(m and MARP_RE.search(m.group(1)))


# 照合の種類: 圧縮 (前後の比較)・資料から書いた文書・資料から作ったスライド
COMPRESS, SOURCE, SLIDES = "compress", "source", "slides"
# スライドで確かめる重要語 (説明の文・語は載せなくてよいので、値だけを見る)
SLIDE_CATEGORIES = ("numbers", "names")


def check_kind(old: str, new: str, from_source: bool) -> str:
    """資料と比べるときは、資料ではないスライドなら SLIDES (確かめる項目を絞る)"""
    if is_slides(new) and not is_slides(old):
        return SLIDES
    return SOURCE if from_source else COMPRESS


# ---------------------------------------------------------------------------
# スライド (Marp) の確認: 枚数・消えた画像・形の崩れ・入りきらないスライド
# ---------------------------------------------------------------------------

IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")
IMAGE_LAYOUTS = {"image", "image-right", "image-left"}
_marp: list[ModuleType | None] = []


def load_marp() -> ModuleType | None:
    """marp-slides スキルの editable_pptx.py (無ければ None。スライドの確認を省く)"""
    if not _marp:
        module = None
        if MARP_PY.is_file():
            spec = importlib.util.spec_from_file_location("marp_slides_pptx", MARP_PY)
            if spec and spec.loader:
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                try:
                    spec.loader.exec_module(module)
                except Exception:  # noqa: BLE001 (読めなければ確認を省くだけ)
                    module = None
        _marp.append(module)
    return _marp[0]


def slide_images(text: str) -> list[str]:
    """スライドで使っている画像・図のパス (出てきた順、重複なし)"""
    return list(dict.fromkeys(IMAGE_REF_RE.findall(FENCE_RE.sub("", normalize(text)))))


def slide_title(marp: ModuleType, slide: object, number: int) -> str:
    for block in getattr(slide, "blocks", []):
        if isinstance(block, marp.Heading) and block.level in (1, 2):
            return f"{number} 枚目「{short(marp.plain_text(block.runs), 20)}」"
    return f"{number} 枚目"


def slide_problems(marp: ModuleType, slides: list) -> list[str]:
    """marp-slides の決まりから外れたスライド"""
    problems = []
    for number, slide in enumerate(slides, start=1):
        name = slide_title(marp, slide, number)
        heads = [b.level for b in slide.blocks if isinstance(b, marp.Heading)]
        classes = set(slide.cls.split())
        if number == 1:
            if "cover" not in classes:
                problems.append(
                    f"{name}: 1 枚目が表紙 (`<!-- _class: cover -->`) ではない"
                )
            continue
        if "cover" in classes:
            problems.append(f"{name}: 表紙は 1 枚目だけ")
        if heads.count(2) != 1:
            problems.append(
                f"{name}: `## タイトル` が {heads.count(2)} 個 (1 個にする)"
            )
        if 1 in heads:
            problems.append(f"{name}: `#` の見出しは表紙だけ (`###` 以下にする)")
        if "cols" in classes and heads.count(3) != 2:
            problems.append(
                f"{name}: cols の `###` が {heads.count(3)} 個 (2 個にする)"
            )
        tables = sum(isinstance(b, marp.Table) for b in slide.blocks)
        if "table" in classes and tables != 1:
            problems.append(f"{name}: table の表が {tables} 個 (1 個にする)")
        images = sum(isinstance(b, marp.Image) for b in slide.blocks)
        if classes & IMAGE_LAYOUTS and images != 1:
            problems.append(
                f"{name}: 画像のレイアウトの画像が {images} 個 (1 個にする)"
            )
    return problems


def slide_fits(marp: ModuleType, path: Path) -> dict[int, float]:
    """本文が入りきらず、書き出しで小さくするスライド (番号: 倍率)"""
    try:
        _, _, layout = marp.layout_slides(path)
    except Exception:  # noqa: BLE001 (計算できなければ省く)
        return {}
    return {n: min(parts.values()) for n, parts in layout.fits.items() if parts}


def slide_report(
    old: str, new: str, new_path: Path | None, compress: bool
) -> list[str]:
    """スライドの確認の行 (marp-slides スキルが無ければ空)"""
    marp = load_marp()
    if marp is None:
        return []
    slides = marp.parse_markdown(normalize(new))
    lines = []
    if compress:
        before = len(marp.parse_markdown(normalize(old)))
        lines.append(f"- スライドの枚数: {before} → {len(slides)}")
        new_images = set(slide_images(new))
        lost = [i for i in slide_images(old) if i not in new_images]
        if lost:
            shown = ", ".join(f"`{i}`" for i in lost)
            lines.append(
                f"- 消えた画像・図 (元のスライドにあって、圧縮後に無いもの): {shown}"
            )
    else:
        lines.append(f"- スライドの枚数: {len(slides)}")
    problems = slide_problems(marp, slides)
    if problems:
        lines.append(
            f"- スライドの形の崩れ (marp-slides の決まりと違うもの): {len(problems)} 件"
        )
        lines.extend(f"  - {p}" for p in problems[:SHOW_LIMIT])
    else:
        lines.append("- スライドの形の崩れ: なし")
    fits = slide_fits(marp, new_path) if new_path and new_path.is_file() else {}
    if fits:
        lines.append(
            "- 入りきらないスライド (書き出しで文字が小さくなる。"
            f"まとめすぎなら分ける・削る): {len(fits)} 枚"
        )
        lines.extend(
            f"  - {slide_title(marp, slides[n - 1], n)}: {s:.0%} に縮小"
            for n, s in sorted(fits.items())
            if n <= len(slides)
        )
    elif new_path and new_path.is_file():
        lines.append("- 入りきらないスライド: なし")
    return lines


def report(
    path: str,
    old: str,
    new: str,
    declarations: Declarations | None = None,
    kind: str = COMPRESS,
    new_path: Path | None = None,
) -> str:
    """1 ファイル分の圧縮の結果 (declarations は LLM が申告した言い換え)

    kind が SOURCE・SLIDES なら、old は資料 (議事録・仕様など) で、new はそれをもとに書いた文書。
    SLIDES では、載せていない数値・名前と、載せた行の誤りだけを出す
    (資料の説明の文がスライドに無いのは、要点だけを載せた結果なので出さない)。
    new が Marp のスライドなら、枚数・形の崩れ・入りきらないスライド (new_path から計算) と、
    スライドの圧縮では消えた画像も出す。
    """
    before, after = count_chars(old), count_chars(new)
    ratio = f"{after / before:.0%}" if before else "-"
    if kind == COMPRESS:
        lines = [
            f"### {path}",
            "",
            f"- 文字数: {before:,} → {after:,} (元の {ratio}、{before - after:,} 字減)",
            f"- 行数 (空行を除く): {count_lines(old):,} → {count_lines(new):,}",
        ]
    else:
        lines = [
            f"### {path}" + (" (スライド)" if kind == SLIDES else ""),
            "",
            f"- 文字数: 資料 {before:,} → {after:,} (資料の {ratio})",
        ]
    if is_slides(new):
        lines += slide_report(old, new, new_path, compress=kind == COMPRESS)
    pairs = auto_pairs(old)
    reviewed = (
        review_declarations(declarations, old, new, pairs)
        if declarations
        else Reviewed([], [], [], [], 0)
    )
    pairs += [p for p in reviewed.pairs if p not in pairs]
    if reviewed.same:
        old_for_keys = substitute(normalize(old).replace("**", ""), reviewed.same)
    else:
        old_for_keys = old
    lost = missing_keys(old_for_keys, new)
    if kind == SLIDES:
        lost = {k: v for k, v in lost.items() if k in SLIDE_CATEGORIES}
    lost_title, lost_note = {
        COMPRESS: ("消えた重要語", "元の文書にあって、圧縮後に無いもの"),
        SOURCE: ("資料にあって文書に無い重要語", "書き漏らしか、意図して省いたもの"),
        SLIDES: (
            "スライドに載せていない値",
            "資料の数値・人や組織の名前。載せなかったなら説明に書く",
        ),
    }[kind]
    if not lost:
        lines.append(f"- {lost_title}: なし")
    else:
        total = sum(len(v) for v in lost.values())
        lines.append(f"- {lost_title} ({lost_note}): {total} 件")
        for attr, label in CATEGORIES:
            keys = lost.get(attr)
            if not keys:
                continue
            shown = ", ".join(show(k) for k in keys[:SHOW_LIMIT])
            more = (
                f" ほか {len(keys) - SHOW_LIMIT} 件" if len(keys) > SHOW_LIMIT else ""
            )
            lines.append(f"  - {label}: {shown}{more}")
    unmatched = unmatched_sentences(
        old, new, reviewed.same, reviewed.merged, brief=kind == SLIDES
    )
    if kind == SLIDES:
        unmatched = [(s, r) for s, r in unmatched if r != NOT_FOUND]
    unmatched_note = {
        COMPRESS: "否定・条件・例外・確かさなどの言葉か数値を含む元の文で、"
        "圧縮後に対応する行が見つからないもの",
        SOURCE: "否定・条件・例外・確かさなどの言葉か数値を含む資料の文で、"
        "文書に対応する行が見つからないもの",
        SLIDES: "資料の文に対応するスライドの行で、否定・条件・確かさなどの言葉か"
        "数値・名前が違うもの",
    }[kind]
    if not unmatched:
        lines.append("- 要確認の文: なし")
    else:
        lines.append(f"- 要確認の文 ({unmatched_note}): {len(unmatched)} 件")
        for sentence, reason in unmatched[:SHOW_LIMIT]:
            text = sentence if len(sentence) <= 80 else sentence[:80] + "…"
            lines.append(f"  - {text} → {reason}")
        if len(unmatched) > SHOW_LIMIT:
            lines.append(f"  - ほか {len(unmatched) - SHOW_LIMIT} 件")
    if pairs:
        broken = pair_problems(new, pairs)
        if kind == SLIDES:  # スライドに載せなかった組は数えない
            absent = {(n, i) for n, i, r in broken if r == BOTH_MISSING}
            pairs = [p for p in pairs if p not in absent]
            broken = [b for b in broken if b[2] != BOTH_MISSING]
        title = "- 別名の組 (名前と機番・型番・略称など、両方残すもの)"
        if not broken:
            lines.append(f"{title}: {len(pairs)} 組とも残っている")
        else:
            lines.append(f"{title}: {len(pairs)} 組中 {len(broken)} 組が崩れた")
            for name, ident, reason in broken[:SHOW_LIMIT]:
                lines.append(f"  - {name} / {ident} → {reason}")
    if reviewed.lines:
        refused = (
            f" (うち認めない・無効 {reviewed.refused} 件)" if reviewed.refused else ""
        )
        lines.append(f"- 申告された言い換え: {len(reviewed.lines)} 件{refused}")
        lines.extend(f"  - {line}" for line in reviewed.lines)
    elif declarations is not None:
        lines.append("- 申告された言い換え: なし")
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


def read_declarations(map_body: str | None) -> Declarations | None:
    return None if map_body is None else parse_map(map_body)


def unused_section(declarations: Declarations | None) -> str:
    """どのファイルにも使えなかった申告 (無ければ空)"""
    if declarations is None:
        return ""
    unused = unused_declarations(declarations)
    if not unused:
        return ""
    return "\n".join(["### 使えなかった申告", "", *(f"- {line}" for line in unused)])


def read_sources(paths: list[str]) -> tuple[str | None, list[str]]:
    """資料をつなげた内容と、読めなかった資料 (指定されたとおりの書き方で)"""
    texts, unreadable = [], []
    for path in paths:
        text = read_text(Path(path))
        if text is None:
            unreadable.append(path)
        else:
            texts.append(text)
    return ("\n\n".join(texts) if texts else None), unreadable


def apply_and_report(patch_text: str, sources: list[str] | None = None) -> int:
    """パッチを適用し、圧縮の結果 (sources があれば、資料との照合) を出す"""
    patch_text, map_body = split_map(patch_text)
    declarations = read_declarations(map_body)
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

    if sources:
        source, unreadable = read_sources(sources)
        title = "## 元の資料との照合"
    else:
        source, unreadable = None, []
        title = "## 圧縮の確認"
    sections = []
    if unreadable:
        sections.append(
            "- 資料を読めません (パスを確かめる): "
            + ", ".join(f"`{p}`" for p in unreadable)
        )
    for path in paths:
        old, new = before[path], read_text(Path(path))
        if new is None or old == new:
            continue  # 失敗したファイル・変わらなかったファイル
        if sources:
            if source is None:
                continue
            kind = check_kind(source, new, from_source=True)
            sections.append(report(path, source, new, declarations, kind, Path(path)))
        elif old is not None:  # 新しく作ったファイルは、比べる元が無い
            sections.append(report(path, old, new, declarations, new_path=Path(path)))
    if sections and map_body is None:
        sections.insert(0, NO_MAP)
    if sections:
        unused = unused_section(declarations)
        if unused:
            sections.append(unused)
        print()
        print(title)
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
    parser.add_argument(
        "--source",
        nargs="+",
        metavar="FILE",
        help="パッチの前の内容ではなく、この資料 (議事録・仕様など) と比べる",
    )
    parser.add_argument(
        "--map",
        metavar="JSON",
        help="--compare で使う、言い換えの申告 (JSON) のファイル",
    )
    args = parser.parse_args(argv)

    if args.compare:
        old_path, new_path = (Path(p) for p in args.compare)
        old, new = read_text(old_path), read_text(new_path)
        if old is None or new is None:
            print("ファイルを読めません", file=sys.stderr)
            return 2
        declarations = None
        if args.map:
            map_body = read_text(Path(args.map))
            if map_body is None:
                print("マップのファイルを読めません", file=sys.stderr)
                return 2
            declarations = parse_map(map_body)
        kind = check_kind(old, new, from_source=False)
        print(report(str(new_path), old, new, declarations, kind, new_path))
        unused = unused_section(declarations)
        if unused:
            print()
            print(unused)
        return 0

    if args.file == "-":
        apply = load_apply()
        patch_text = apply.decode_input(sys.stdin.buffer.read())
    else:
        patch_text = Path(args.file).read_text(encoding="utf-8-sig")
    return apply_and_report(patch_text, args.source or [])


if __name__ == "__main__":
    sys.exit(main())
