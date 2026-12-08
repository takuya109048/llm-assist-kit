"""compress-doc スキル (skills/compress-doc/check.py) のテスト"""

from __future__ import annotations

import importlib.util
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

import ctx

SKILL = Path(__file__).resolve().parent.parent / "skills" / "compress-doc"

ORIGINAL = """\
# 新しいログ収集基盤の導入について

## はじめに

本ドキュメントでは、新しいログ収集基盤の導入についてご説明させていただきます。

## 背景

現在のシステムでは、各サーバーのログはそれぞれのサーバー上に保存されている形となっております。
実際に、先月発生した障害では、原因の特定までに約3時間を要しました。
また、ログの保存期間も30日となっております。

## 方針

新しい基盤では、Fluent Bit を用いて各サーバーからログを収集し、OpenSearch に集約することを予定しています。
保存期間は90日に延長します。ただし、個人情報を含むログについては、マスキング処理を行った上で保存し、
マスキングされていないログは7日経過後に自動的に削除します。
設定は `config/fluent-bit.conf` に置きます。詳細は https://example.com/logging を参照してください。

## スケジュール

1. 12月中に検証環境で動作確認を行います。
2. 1月15日から本番環境への段階的な導入を開始します。
"""

GOOD = """\
# ログ収集基盤の導入

## 課題

- ログが各サーバーに分散 (先月の障害: 原因特定まで約3時間)
- 保存期間が30日

## 方針

| 項目 | 内容 |
| --- | --- |
| 収集 | Fluent Bit で各サーバーから |
| 集約先 | OpenSearch (予定) |
| 保存期間 | 90日 |
| 個人情報を含むログ (例外) | マスキングして保存。マスキングしていないログは7日後に自動削除 |

- 設定: `config/fluent-bit.conf`
- 詳細: https://example.com/logging

## スケジュール

1. 12月: 検証環境で動作確認
2. 1月15日〜: 本番環境へ段階的に導入
"""

# 個人情報の扱い (7日・マスキング)・設定ファイル・URL を落とした圧縮
BAD = """\
# ログ収集基盤の導入

## 課題

- ログが各サーバーに分散 (先月の障害: 原因特定まで約3時間)
- 保存期間が30日

## 方針

- Fluent Bit で収集し、OpenSearch に集約 (予定)。保存期間は90日

## スケジュール

1. 12月: 検証環境で動作確認
2. 1月15日〜: 本番環境へ段階的に導入
"""


def load_check() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "compress_doc_check", SKILL / "check.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclass が型の名前を引けるように登録する
    spec.loader.exec_module(module)
    return module


check = load_check()


def has_binary() -> bool:
    apply = check.load_apply()
    exe = "apply_patch.exe" if sys.platform == "win32" else "apply_patch"
    with zipfile.ZipFile(apply.ZIP_PATH) as zf:
        return f"{apply.platform_key()}/{exe}" in zf.namelist()


needs_binary = pytest.mark.skipif(
    not has_binary(), reason="この OS 用の apply_patch が zip に入っていない"
)


def add_file_patch(path: str, text: str) -> str:
    body = "\n".join("+" + line for line in text.rstrip("\n").split("\n"))
    return f"*** Begin Patch\n*** Add File: {path}\n{body}\n*** End Patch\n"


# ---------------------------------------------------------------------------
# 重要語の取り出し
# ---------------------------------------------------------------------------


def test_extract_keys_finds_each_kind():
    keys = check.extract_keys(ORIGINAL)
    assert {"3時間", "30日", "90日", "7日", "12月", "1月", "15日"} <= keys.numbers
    assert keys.urls == {"https://example.com/logging"}
    assert keys.code == {"config/fluent-bit.conf"}
    assert {"Fluent", "Bit", "OpenSearch"} <= keys.words
    assert "マスキング" in keys.katakana
    # よく使うカタカナ語は数えない
    assert "ドキュメント" not in keys.katakana
    assert "システム" not in keys.katakana


def test_numbers_after_japanese_are_found():
    """直前が日本語の数値も取り出す (日本語の文字は \\w に入るので、それで弾かない)"""
    assert check.extract_keys("ログは7日後に削除").numbers == {"7日"}


def test_list_numbers_and_heading_numbers_are_ignored():
    keys = check.extract_keys("## 2. 方針\n\n1. 検証する\n2) 導入する\n")
    assert keys.numbers == set()


def test_numbers_are_normalized():
    keys = check.extract_keys("費用は１０,０００円、率は2.5%、版は3.11")
    assert keys.numbers == {"10000円", "2.5%", "3.11"}


def test_numbers_are_compared_with_units():
    """15 分 と 15 秒 は別の値 (単位を変えた圧縮を見つける)。数値と単位の間の空白は無視する"""
    assert check.extract_keys("再起動に約 15 分、容量は 16GB").numbers == {
        "15分",
        "16GB",
    }
    assert check.missing_keys("再起動に約 15 分", "再起動に約15分") == {}
    assert check.missing_keys("再起動に約 15 分", "再起動に約 15 秒") == {
        "numbers": ["15分"]
    }


def test_names_of_people_and_organizations():
    keys = check.extract_keys(
        "開発部の鈴木部長と田中さんが、法務部に依頼。皆さん、一部は会議室 B で。"
    )
    assert keys.names == {"開発部", "鈴木部長", "田中さん", "法務部"}
    assert check.missing_keys("担当: 開発部の鈴木部長", "担当: 開発部の部長") == {
        "names": ["鈴木部長"]
    }


def test_fenced_code_is_one_key_and_not_split():
    text = "説明\n\n```bash\npip install -e .\nexport PORT=8080\n```\n"
    keys = check.extract_keys(text)
    assert keys.code == {"pip install -e .\nexport PORT=8080"}
    assert keys.numbers == set()  # コードの中の 8080 は数値として数えない


def test_quotes_are_found():
    keys = check.extract_keys("「仮承認」の状態と『運用手順書』")
    assert keys.quotes == {"仮承認", "運用手順書"}


def test_english_document_ignores_common_words():
    keys = check.extract_keys(
        "The service stores logs for 30 days. Use OpenSearch and the API v2.1."
    )
    assert "OpenSearch" in keys.words
    assert "API" in keys.words
    assert "the" not in {w.lower() for w in keys.words}
    assert "stores" not in keys.words  # 英語の文書では、小文字だけの一般の語は見ない


# ---------------------------------------------------------------------------
# 消えた重要語と文字数
# ---------------------------------------------------------------------------


def test_good_compression_loses_nothing():
    assert check.missing_keys(ORIGINAL, GOOD) == {}


def test_bad_compression_reports_lost_information():
    lost = check.missing_keys(ORIGINAL, BAD)
    assert lost["numbers"] == ["7日"]
    assert lost["urls"] == ["https://example.com/logging"]
    assert lost["code"] == ["config/fluent-bit.conf"]
    assert lost["katakana"] == ["マスキング"]


def test_reformatting_keeps_words_and_code():
    """英字の語は大文字・小文字の違いを、コードブロックは字下げの違いを許す"""
    old = "Use opensearch.\n\n```\nfoo  bar\n```\n"
    new = "- OpenSearch を使う\n\n```\nfoo bar\n```\n"
    assert check.missing_keys(old, new) == {}


def test_count_chars_ignores_markup_and_spaces():
    assert check.count_chars("## 見出し\n\n- 項目 A\n1. 手順\n> 引用\n**太字**\n") == (
        len("見出し項目A手順引用太字")
    )
    table = "| 項目 | 内容 |\n| --- | :---: |\n| 期間 | 90日 |\n"
    assert check.count_chars(table) == len("項目内容期間90日")


def test_report_format():
    text = check.report("docs/log.md", ORIGINAL, BAD)
    assert text.startswith("### docs/log.md\n")
    before, after = check.count_chars(ORIGINAL), check.count_chars(BAD)
    assert f"- 文字数: {before:,} → {after:,} (元の {after / before:.0%}" in text
    assert "- 消えた重要語 (元の文書にあって、圧縮後に無いもの): 4 件" in text
    assert "  - 数値: `7日`" in text
    assert "  - URL: `https://example.com/logging`" in text
    assert (
        "- 要確認の文 (否定・条件・例外・確かさなどの言葉か数値を含む元の文で、" in text
    )
    assert "マスキングされていないログは7日経過後に自動的に削除します。 → " in text
    good = check.report("a.md", ORIGINAL, GOOD)
    assert "- 消えた重要語: なし" in good
    assert "- 要確認の文: なし" in good


def test_report_limits_each_kind():
    old = " ".join(str(n) for n in range(100, 130))
    text = check.report("a.md", old, "なし")
    assert f"ほか {30 - check.SHOW_LIMIT} 件" in text


def test_compare_option(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    (tmp_path / "old.md").write_text(ORIGINAL, encoding="utf-8")
    (tmp_path / "new.md").write_text(BAD, encoding="utf-8")
    code = check.main(["--compare", str(tmp_path / "old.md"), str(tmp_path / "new.md")])
    assert code == 0
    assert "  - 数値: `7日`" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 要確認の文 (否定・条件・例外・確かさ・数値の対応)
# ---------------------------------------------------------------------------

SERVERS = """\
# 検証環境サーバーの運用について

## はじめに

本ドキュメントは検証環境のサーバーの運用方法をまとめたものです。運用に関わる方は必ずお読みください。

## サーバー A

サーバー A は Web サーバーです。担当者は田中さんです。サーバー A は本番環境ではなく検証環境のサーバーですので、本番のデータを置いてはいけません。バックアップは毎日深夜 2 時に取得しており、保存期間は 14 日です。再起動する場合は、事前に #dev-infra チャンネルで告知してください。

## サーバー B

サーバー B は DB サーバーです。担当者は佐藤さんです。サーバー B は本番環境ではなく検証環境のサーバーですので、本番のデータを置いてはいけません。バックアップは毎日深夜 2 時に取得しており、保存期間は 30 日です。再起動する場合は、事前に #dev-infra チャンネルで告知してください。また、サーバー B は再起動に約 15 分かかるため、業務時間中 (9 時〜18 時) の再起動は禁止です。

## サーバー C

サーバー C はバッチサーバーです。担当者は田中さんです。サーバー C は本番環境ではなく検証環境のサーバーですので、本番のデータを置いてはいけません。バックアップは取得していません。再起動する場合は、事前に #dev-infra チャンネルで告知してください。なお、サーバー C の OS は 2027 年 3 月までに更新することを検討中です。

## 障害時の連絡

障害が発生した場合は、各サーバーの担当者に連絡してください。担当者に連絡がつかない場合は、開発部の鈴木部長に連絡してください。夜間・休日の障害は、翌営業日の対応で構いません。ただし、サーバー B の障害は夜間・休日でも当番の担当者が対応します。

## まとめ

本番のデータは置かないこと、再起動の前には #dev-infra で告知すること、障害時は担当者に連絡することを守ってください。
"""

# 構成を組み替えた、情報を落としていない圧縮 (共通の決まりを前に出し、同じ形の章を表に、まとめを削除)
SERVERS_GOOD = """\
# 検証環境サーバーの運用

## 全サーバー共通の決まり

- **本番のデータを置かない**
- 再起動の前に #dev-infra チャンネルで告知
- バックアップ: 毎日深夜 2 時に取得 (サーバー C は取得しない)

## サーバー一覧

| サーバー | 用途 | 担当 | バックアップの保存期間 | 注意 |
| --- | --- | --- | --- | --- |
| A | Web サーバー | 田中さん | 14 日 | - |
| B | DB サーバー | 佐藤さん | 30 日 | 再起動に約 15 分。**業務時間中 (9 時〜18 時) の再起動は禁止** |
| C | バッチサーバー | 田中さん | なし | 2027 年 3 月までに OS の更新を検討中 |

## 障害時の連絡

1. 各サーバーの担当者に連絡
2. 担当者に連絡がつかない場合: 開発部の鈴木部長
- 夜間・休日: 翌営業日の対応で可。ただしサーバー B は夜間・休日も当番の担当者が対応
"""

# (欠陥の名前, 圧縮後の文書から置き換える部分, 置き換え後, 指摘される元の文の一部)
SERVER_DEFECTS = [
    (
        "否定・禁止を落とす",
        "- **本番のデータを置かない**\n",
        "",
        "本番のデータを置いてはいけません",
    ),
    (
        "例外を落として範囲が広がる",
        "取得 (サーバー C は取得しない)",
        "取得",
        "バックアップは取得していません。",
    ),
    ("確かさを変える", "OS の更新を検討中", "OS を更新", "検討中です"),
    (
        "禁止を推奨に変える",
        "の再起動は禁止**",
        "の再起動は避ける**",
        "の再起動は禁止です",
    ),
    (
        "ただし書きを落とす",
        "。ただしサーバー B は夜間・休日も当番の担当者が対応",
        "",
        "当番の担当者",
    ),
    ("人を落とす", "開発部の鈴木部長", "開発部の部長", "人・組織: `鈴木部長`"),
    ("数値を入れ替える", "| 14 日 |", "| 30 日 |", "保存期間は 14 日です"),
    ("単位を変える", "再起動に約 15 分", "再起動に約 15 秒", "約 15 分かかる"),
]


def test_restructured_compression_has_nothing_to_check():
    assert check.missing_keys(SERVERS, SERVERS_GOOD) == {}
    assert check.unmatched_sentences(SERVERS, SERVERS_GOOD) == []


@pytest.mark.parametrize(
    ("old", "new", "flagged"),
    [(old, new, flagged) for _, old, new, flagged in SERVER_DEFECTS],
    ids=[name for name, *_ in SERVER_DEFECTS],
)
def test_defects_are_flagged(old: str, new: str, flagged: str):
    """欠陥は、消えた重要語か要確認の文のどちらかに出る"""
    assert old in SERVERS_GOOD
    bad = SERVERS_GOOD.replace(old, new, 1)
    text = check.report("a.md", SERVERS, bad)
    assert flagged in text, text


def test_reason_names_the_missing_kind_or_value():
    bad = SERVERS_GOOD.replace("OS の更新を検討中", "OS を更新")
    assert (
        "なお、サーバー C の OS は 2027 年 3 月までに更新することを検討中です。",
        "「未確定」の言葉が無い",
    ) in check.unmatched_sentences(SERVERS, bad)
    bad = SERVERS_GOOD.replace("| 14 日 |", "| 30 日 |")
    assert (
        "バックアップは毎日深夜 2 時に取得しており、保存期間は 14 日です。",
        "対応する行に 14日 が無い",
    ) in check.unmatched_sentences(SERVERS, bad)


@pytest.mark.parametrize(
    ("text", "groups"),
    [
        ("本番のデータを置いてはいけません", {"否定・禁止"}),
        (
            "まず、伊藤さんから報告がありました",
            set(),
        ),  # 「まず、」の「ず」は否定ではない
        ("最後に、結果を報告します", set()),  # 「最後に」は条件ではない
        ("深夜 2 時に取得します", set()),  # 時刻は条件ではない
        ("障害時は担当者に連絡", {"条件"}),
        ("翌営業日の対応で構いません", {"許可"}),  # 否定ではなく許可
        ("会議費ではなく交際費として精算", set()),  # 「ではなく」は対比
        ("運用に関わる方は必ずお読みください", set()),  # 読み手へのお願いは数えない
        ("ただし、出張の場合は経理部に相談", {"限定・例外", "条件"}),
        ("2027 年 3 月までに更新を検討中", {"未確定"}),
        ("回答は 12 月 4 日の見込み", {"見込み"}),
        ("領収書を必ず添付", {"義務"}),
    ],
)
def test_marker_groups(text: str, groups: set[str]):
    assert check.marker_groups(text) == groups


def test_label_line_and_table_row_count_as_condition():
    """「条件: 結果」の行と表の行は、条件の言葉が無くても条件の形とみなす"""
    old = "新幹線を利用する場合は、出張旅費として精算してください。"
    assert check.unmatched_sentences(old, "- 新幹線: 出張旅費として精算\n") == []
    table = "| 費目 | 精算 |\n| --- | --- |\n| 新幹線 | 出張旅費として精算 |\n"
    assert check.unmatched_sentences(old, table) == []
    assert check.unmatched_sentences(old, "- 新幹線は出張旅費として精算\n") != []


def test_table_header_carries_the_kind_for_each_cell():
    """表の列名に「必須」とあれば、各セルで繰り返さなくてよい"""
    old = "IC カードの利用履歴を添付する必要があります。"
    head = "| 費目 | {} |\n| --- | --- |\n| 交通費 | IC カードの利用履歴 |\n"
    assert check.unmatched_sentences(old, head.format("必須の添付")) == []
    assert check.unmatched_sentences(old, head.format("添付")) == [
        (old, "「義務」の言葉が無い")
    ]


def test_marker_must_be_in_the_same_sentence_not_elsewhere_in_the_line():
    """同じ行の別の文や、親の箇条書きの別の文にある言葉では、対応したことにしない"""
    old = (
        "開発費は当初 1,200 万円の予定でしたが、300 万円の追加が必要になる見込みです。"
    )
    same_line = "- 予算: 当初 1,200 万円。300 万円の追加が必要な見込み\n"
    assert check.unmatched_sentences(old, same_line) == [
        (old, "「見込み」の言葉が無い")
    ]
    nested = (
        "- 予算: 開発費は当初 1,200 万円。300 万円の追加が必要な見込み\n"
        "  - 承認されない場合: 一部を次の版に回す\n"
    )
    assert check.unmatched_sentences(old, nested) == [(old, "「見込み」の言葉が無い")]


def test_nested_bullet_uses_parent_line_for_content():
    """子の箇条書きの内容は、親の行の語も合わせて探す (言葉の種類はその行から)"""
    old = "追加予算が承認されない場合は、決済機能の一部を次の版に回します。"
    new = (
        "- 予算: 300 万円の追加が必要\n"
        "  - 承認されない場合: 決済機能の一部を次の版に回す\n"
    )
    assert check.unmatched_sentences(old, new) == []


def test_owner_must_stay_with_the_task():
    """担当者を入れ替えた圧縮は、人の名前が文書のどこかに残っていても見つける"""
    old = "出席者: 伊藤さん、中村さん\n\n- 説明資料を作る (中村さん、期限は未定)\n"
    good = "出席: 伊藤さん、中村さん\n\n| 内容 | 担当 | 期限 |\n| --- | --- | --- |\n"
    assert (
        check.unmatched_sentences(old, good + "| 説明資料を作る | 中村さん | 未定 |\n")
        == []
    )
    swapped = good + "| 説明資料を作る | 伊藤さん | 未定 |\n"
    assert check.unmatched_sentences(old, swapped) == [
        ("説明資料を作る (中村さん、期限は未定)", "対応する行に 中村さん が無い")
    ]


def test_numbers_with_commas_are_not_split_into_clauses():
    old = "開発費は 1,200 万円の予定です。"
    assert check.unmatched_sentences(old, "- 開発費: 1,200 万円 (予定)\n") == []


def test_wrapped_paragraph_is_one_sentence():
    """段落を折り返した行と箇条書きの続きの行は、つなげて 1 行として見る"""
    text = (
        "マスキングされていない\nログは7日後に削除します。\n\n"
        "- 箇条書きは\n  続きの行も同じ項目\n- 次の項目\n\n"
        "Wrapped English\nline.\n\n## 見出し\n| 表 | の行 |\n"
    )
    assert [line for line in check.plain_lines(text) if line.strip()] == [
        "マスキングされていないログは7日後に削除します。",
        "- 箇条書きは続きの行も同じ項目",
        "- 次の項目",
        "Wrapped English line.",
        "## 見出し",
        "| 表 | の行 |",
    ]
    assert [s for s, _ in check.critical_sentences(text)] == [
        "マスキングされていないログは7日後に削除します。"
    ]


def test_sentence_without_kind_or_number_is_not_checked():
    """言葉の種類も数値も無い文 (誰が説明したか、など) は確かめない"""
    old = "まず、伊藤さんから前回の振り返りがありました。"
    assert check.critical_sentences(old) == []


# ---------------------------------------------------------------------------
# パッチの適用と結果
# ---------------------------------------------------------------------------


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "proj"
    (root / "docs").mkdir(parents=True)
    monkeypatch.chdir(root)
    return root


@needs_binary
def test_apply_replaces_file_and_reports(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "docs" / "log.md").write_text(ORIGINAL, encoding="utf-8")
    (project / "patch.txt").write_text(
        add_file_patch("docs/log.md", BAD), encoding="utf-8"
    )
    code = check.main(["-f", "patch.txt"])
    out = capsys.readouterr().out
    assert code == 0
    assert (project / "docs" / "log.md").read_text(encoding="utf-8") == BAD
    assert "Success. Updated the following files:" in out
    assert "## 圧縮の確認\n\n### docs/log.md\n" in out
    assert "  - 数値: `7日`" in out


@needs_binary
def test_apply_new_file_has_no_report(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "patch.txt").write_text(
        add_file_patch("docs/new.md", GOOD), encoding="utf-8"
    )
    assert check.main(["-f", "patch.txt"]) == 0
    assert "## 圧縮の確認" not in capsys.readouterr().out


@needs_binary
def test_failed_patch_keeps_file_and_has_no_report(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "docs" / "log.md").write_text(ORIGINAL, encoding="utf-8")
    patch = (
        "*** Begin Patch\n*** Update File: docs/log.md\n@@\n-存在しない行\n+新しい行\n"
        "*** End Patch\n"
    )
    (project / "patch.txt").write_text(patch, encoding="utf-8")
    assert check.main(["-f", "patch.txt"]) != 0
    assert (project / "docs" / "log.md").read_text(encoding="utf-8") == ORIGINAL
    assert "## 圧縮の確認" not in capsys.readouterr().out


def test_broken_patch_is_left_to_apply(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "patch.txt").write_text(
        "*** Begin Patch\n*** Add File: a.md\n+x\n", encoding="utf-8"
    )
    assert check.main(["-f", "patch.txt"]) == 1
    assert "End Patch" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# SKILL.md
# ---------------------------------------------------------------------------


def skill_body() -> str:
    _, body = ctx.parse_frontmatter(ctx.read_text(SKILL / "SKILL.md"))
    return body


def test_skill_uses_check_py_as_last_line():
    body = skill_body()
    assert "'@ | python ${CTX} run -- python ${SKILL_DIR}/check.py\n" in body
    assert "*** Add File: <元と同じパス>" in body


def test_skill_lists_what_must_be_kept():
    body = skill_body()
    for words in ["数値と単位", "条件・例外", "確かさの度合い", "1 文字も変えない"]:
        assert words in body, words
    assert "**否定は否定の形のまま書く**" in body


def test_skill_explains_the_check_results():
    """check.py が出す 2 つの欄と理由の読み方を、SKILL.md が説明している"""
    body = skill_body()
    for words in [
        "**消えた重要語**",
        "**要確認の文**",
        "「〈種類〉」の言葉が無い",
        "対応する行に 〈値〉 が無い",
        "対応する行が見つからない",
    ]:
        assert words in body, words


def test_skill_keeps_procedures_as_one_list():
    """手順は表にせず、番号付きリスト 1 本の中で対象ごとの違いを分ける"""
    assert "**手順は表にしない**" in skill_body()


def test_apply_patch_lets_other_skills_set_the_last_line():
    """apply-patch の「必ずこの形」より、compress-doc の最後の行 (check.py) が優先される"""
    _, body = ctx.parse_frontmatter(
        ctx.read_text(SKILL.parent / "apply-patch" / "SKILL.md")
    )
    assert "最後の行をそのスキルの形にします" in body


def test_skill_example_keeps_everything():
    """SKILL.md の例 (元の文 → 圧縮後) で、重要語が 1 つも消えていない"""
    body = skill_body()
    original = body.split("元の文 (一部):\n\n```text\n", 1)[1].split("```", 1)[0]
    compressed = body.split("圧縮後:\n\n```markdown\n", 1)[1].split("```", 1)[0]
    assert check.missing_keys(original, compressed) == {}
    assert check.unmatched_sentences(original, compressed) == []
    assert check.count_chars(compressed) < check.count_chars(original)


def test_skill_restructures_to_remove_duplication():
    """章をまたいだ重複は、構成を組み替えてなくし、移した先を一覧で示す"""
    body = skill_body()
    assert "### 構成を組み替えて重複をなくす" in body
    assert "元の章立てにはこだわりません" in body
    assert "**違いを消さない**" in body
    assert "**元の章がどこへ行ったかの一覧**" in body
    assert "元の見出しの構成は、必要がなければ保つ" not in body
