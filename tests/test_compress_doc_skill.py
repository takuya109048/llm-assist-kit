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
        ("領収書が無い申請", {"否定・禁止"}),
        ("受け付けず差し戻し", {"否定・禁止"}),  # 「〜ず」の後に漢字が続く
        ("3 万円を超えるなら部長の承認", {"条件"}),
        ("連絡があったら対応する", {"条件"}),
        ("並びに", set()),
        ("保全システムに登録しないといけません", {"義務"}),  # 否定ではなく義務
        ("提出しなくてはなりません", {"義務"}),
        ("期限までに申請しなければならない", {"義務"}),
        ("設備を止めるだけでなく、避難させる", set()),  # 「だけでなく」は限定ではない
        ("検討の結果、2 月 10 日に開催することに決定", set()),  # 検討を終えて決まった
        ("連絡が必要な場合は内線へ", {"条件"}),  # 「必要な場合」は義務ではない
        (
            "月 45 時間を超える残業は原則として認められません",
            {"条件", "限定・例外", "否定・禁止"},
        ),
        ("新規の見込み客は最大 30 名まで", {"限定・例外"}),
        ("招待客は約 150 名", {"おおよそ"}),
        ("会場はほぼ合意", {"おおよそ"}),
        ("退勤時にも打刻", {"条件"}),
        ("同時に送る", set()),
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
    assert f"## 圧縮の確認\n\n{check.NO_MAP}\n\n### docs/log.md\n" in out
    assert "  - 数値: `7日`" in out
    assert "申告された言い換え" not in out


@needs_binary
def test_apply_with_empty_map_says_nothing_declared(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "docs" / "log.md").write_text(ORIGINAL, encoding="utf-8")
    patch = add_file_patch("docs/log.md", BAD) + "*** Begin Map\n{}\n*** End Map\n"
    (project / "patch.txt").write_text(patch, encoding="utf-8")
    assert check.main(["-f", "patch.txt"]) == 0
    out = capsys.readouterr().out
    assert "## 圧縮の確認\n\n### docs/log.md\n" in out
    assert check.NO_MAP not in out
    assert "- 申告された言い換え: なし\n" in out


@needs_binary
def test_apply_with_map_uses_the_declarations(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "docs" / "a.md").write_text(DUP_OLD, encoding="utf-8")
    patch = add_file_patch("docs/a.md", DUP_NEW) + (
        "*** Begin Map\n"
        '{"same": {"7日": "1週間", "無い言葉": "x"},\n'
        ' "merged": [{"from": "申請が遅れると、その月の給与には反映されません",'
        ' "to": "当月の給与に反映せず"}]}\n'
        "*** End Map\n"
    )
    (project / "patch.txt").write_text(patch, encoding="utf-8")
    assert check.main(["-f", "patch.txt"]) == 0
    out = capsys.readouterr().out
    assert (project / "docs" / "a.md").read_text(encoding="utf-8") == DUP_NEW
    assert "- 要確認の文: なし" in out
    assert "- 申告された言い換え: 2 件\n" in out
    assert "### 使えなかった申告\n\n- 「無い言葉」が元の文書に無い (same)" in out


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
# 言い回しの違い・範囲の向き・別名の組
# ---------------------------------------------------------------------------


def test_katakana_long_vowel_is_the_same_word():
    old = "週末はサーバーにログインできません。"
    new = "- 週末のサーバへのログイン: 不可\n"
    assert check.missing_keys(old, new) == {}
    assert check.unmatched_sentences(old, new) == []


def test_reversed_range_is_flagged():
    old = "10万円以上の購入は稟議が必要です。"
    assert check.unmatched_sentences(old, "- 10万円以上の購入: 稟議が必要\n") == []
    assert check.unmatched_sentences(old, "- 10万円以下の購入: 稟議が必要\n") == [
        (old, "対応する行の以上・以下の向きが逆")
    ]
    # 上限と下限の両方を書いた行は逆ではない
    both = "- 10万円以上の購入: 稟議が必要。10万円未満は不要\n"
    assert check.unmatched_sentences(old, both) == []


def test_above_as_summary_is_not_a_range():
    assert check.directions("以上のように、3 台のサーバーがある") == set()
    assert check.directions("3 万円を超える場合") == {"以上"}
    assert check.directions("翌月 5 日までに申請") == {"以下"}


DEVICES = """\
塗装ロボット（R-03）は毎週点検する。第2乾燥炉 (D-12) は月1回清掃する。
点検記録は保全システム(PMS)に登録する。サーバーの版 (v2) と Python (3.11) は組にしない。
"""


def test_auto_pairs_finds_name_and_identifier():
    assert check.auto_pairs(DEVICES) == [
        ("塗装ロボット", "R-03"),
        ("第2乾燥炉", "D-12"),
        ("保全システム", "PMS"),
    ]


def test_pairs_must_both_remain_together():
    pairs = check.auto_pairs(DEVICES)
    table = (
        "| 装置 | 機番 | 作業 |\n| --- | --- | --- |\n"
        "| 塗装ロボット | R-03 | 毎週点検 |\n| 第2乾燥炉 | D-12 | 月1回清掃 |\n\n"
        "- 点検記録: 保全システム (PMS) に登録\n"
    )
    assert check.pair_problems(table, pairs) == []
    heading = (
        "## 塗装ロボット\n\n- 機番: R-03\n\n## 第2乾燥炉 (D-12)\n\n"
        "- 点検記録: 保全システム (PMS)\n"
    )
    assert check.pair_problems(heading, pairs) == []
    ids_only = "- R-03: 毎週点検\n- D-12: 月1回清掃\n- PMS に登録\n"
    assert check.pair_problems(ids_only, pairs) == [
        ("塗装ロボット", "R-03", "「塗装ロボット」が無い"),
        ("第2乾燥炉", "D-12", "「第2乾燥炉」が無い"),
        ("保全システム", "PMS", "「保全システム」が無い"),
    ]
    apart = "- 塗装ロボット: 毎週点検\n\n機番の一覧: R-03, D-12 (第2乾燥炉), 保全システム (PMS)\n"
    assert check.pair_problems(apart, pairs) == [
        ("塗装ロボット", "R-03", "同じ行 (見出し・親の行を含む) に並んでいない")
    ]


def test_report_shows_broken_pairs():
    text = check.report("a.md", DEVICES, "- R-03: 毎週点検\n")
    assert (
        "- 別名の組 (名前と機番・型番・略称など、両方残すもの): 3 組中 3 組が崩れた"
        in text
    )
    assert "  - 塗装ロボット / R-03 → 「塗装ロボット」が無い" in text
    good = check.report("a.md", DEVICES, DEVICES)
    assert "3 組とも残っている" in good
    assert "別名の組" not in check.report("a.md", ORIGINAL, GOOD)


def test_lost_range_is_flagged():
    old = "10万円以上の購入は稟議が必要です。"
    assert check.unmatched_sentences(old, "- 10万円の購入: 稟議が必要\n") == [
        (old, "「以上・以下」などの範囲の言葉が無い")
    ]
    # 「まで」は期限の形にしても意味が残るので、消えても指摘しない
    deadline = "翌月5日までに申請が必要です。"
    assert check.unmatched_sentences(deadline, "- 申請期限: 翌月5日 (必要)\n") == []


def test_swapped_owner_in_a_table_is_flagged():
    old = (
        "- 小林さん: 会場の見積もりを確認する (11月27日まで)\n"
        "- 山本さん: 部品の納期を確認する (11月27日まで)\n"
    )
    table = "| 担当 | 内容 | 期限 |\n| --- | --- | --- |\n| {} | 会場の見積もりを確認する | 11月27日 |\n| {} | 部品の納期を確認する | 11月27日 |\n"
    assert check.unmatched_sentences(old, table.format("小林さん", "山本さん")) == []
    assert check.unmatched_sentences(old, table.format("山本さん", "小林さん")) == [
        (
            "小林さん: 会場の見積もりを確認する (11月27日まで)",
            "対応する行に 小林さん が無い",
        ),
        (
            "山本さん: 部品の納期を確認する (11月27日まで)",
            "対応する行に 山本さん が無い",
        ),
    ]


def test_swapped_code_and_message_is_flagged():
    old = (
        "E1002 のメッセージ「アカウントがロックされています」が出たときは、30分待つ。\n"
    )
    row = "| {} | アカウントがロックされています | 30分待つ |\n| {} | 認証に失敗しました | 確認する |\n"
    head = "| コード | メッセージ | 対処 |\n| --- | --- | --- |\n"
    assert check.unmatched_sentences(old, head + row.format("E1002", "E1001")) == []
    assert check.unmatched_sentences(old, head + row.format("E1001", "E1002")) != []


def test_identifier_digits_are_not_numbers():
    assert check.number_keys("塗装ロボット (R-03)、2026-12-08") == {"2026", "12", "08"}
    assert check.fact_keys("E1001 が出たとき") == {"E1001"}


def test_heading_numbers_are_not_keys():
    old = "## 議題1: 日程\n\n開催は2月10日。\n\n## 第2章 会場\n\n会場は本社。\n"
    assert check.missing_keys(old, "- 開催: 2月10日\n- 会場: 本社\n") == {}


def test_suffix_kanji_keeps_similar_words_apart():
    old = "退勤時にも打刻が必要です。"
    assert check.unmatched_sentences(old, "- 打刻: 出勤時と退勤時に必要\n") == []
    assert check.unmatched_sentences(old, "- 打刻: 出勤時に必要\n") == [
        (old, "対応する行が見つからない")
    ]


def test_plain_text_titles_are_not_joined():
    """テキストの文書の「1. 見出し」「■ 見出し」の次の行は、見出しにつなげない"""
    text = "1. 休業期間\n12月29日から休業。\n■ 連絡先\n内線 3300 へ。\n- 箇条書き\n  の続き\n"
    assert [line for line in check.plain_lines(text) if line.strip()] == [
        "1. 休業期間",
        "12月29日から休業。",
        "■ 連絡先",
        "内線 3300 へ。",
        "- 箇条書きの続き",
    ]
    # 「■ 見出し」は、その下の行の見出しとして読む
    old = "休業前に、経費を精算する。\n"
    assert (
        check.unmatched_sentences(old, "■ 休業前に済ませること\n経費を精算。\n") == []
    )


# ---------------------------------------------------------------------------
# 言い換えの申告 (マップ)
# ---------------------------------------------------------------------------

DUP_OLD = """\
# 経費精算

## 概要

翌月5日までに精算を申請してください。申請が遅れると、その月の給与には反映されません。

## 申請のしかた

締め切りは翌月の5日です。ログは7日後に削除します。
"""

DUP_NEW = """\
# 経費精算

- 期限: 翌月5日。過ぎた申請は当月の給与に反映せず、翌々月の支給
- ログ: 1週間後に削除
"""


def declare(**data: object) -> object:
    import json

    return check.parse_map(json.dumps(data, ensure_ascii=False))


def test_without_map_paraphrases_are_flagged():
    assert check.missing_keys(DUP_OLD, DUP_NEW) == {"numbers": ["7日"]}
    assert check.unmatched_sentences(DUP_OLD, DUP_NEW) == [
        ("ログは7日後に削除します。", "対応する行に 7日 が無い")
    ]
    # 否定を肯定に言い換えてまとめると、申告が無ければ対応する行が見つからない
    positive = DUP_NEW.replace("当月の給与に反映せず、", "")
    assert check.unmatched_sentences(DUP_OLD, positive)[0] == (
        "申請が遅れると、その月の給与には反映されません。",
        "対応する行が見つからない",
    )


def test_map_makes_declared_paraphrases_match():
    declarations = declare(
        same={"7日": "1週間"},
        merged=[
            {
                "from": "申請が遅れると、その月の給与には反映されません",
                "to": "過ぎた申請は当月の給与に反映せず",
            }
        ],
    )
    text = check.report("a.md", DUP_OLD, DUP_NEW, declarations)
    assert "- 消えた重要語: なし" in text
    assert "- 要確認の文: なし" in text
    assert "- 申告された言い換え: 2 件\n" in text
    assert "  - 言い換え: 「7日」→「1週間」 (数値が変わる)" in text
    assert "  - まとめた: 「申請が遅れると、その月の給与には反映されません」→" in text
    assert check.unused_declarations(declarations) == []


def test_merged_target_must_keep_the_kind_of_words():
    new = DUP_NEW.replace("当月の給与に反映せず、", "")
    declarations = declare(
        merged=[
            {
                "from": "申請が遅れると、その月の給与には反映されません",
                "to": "翌々月の支給",
            }
        ]
    )
    assert (
        "  - 申請が遅れると、その月の給与には反映されません。 → "
        "まとめた先の行に「否定・禁止」の言葉が無い"
    ) in check.report("a.md", DUP_OLD, new, declarations)


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("受け付けられません", "差し戻し", "「否定・禁止」の言葉が消える"),
        ("提出する", "提出しない", "「否定・禁止」の言葉が増える"),
        ("以上", "以下", "以上・以下の向きが変わる"),
        ("塗装ロボット", "R-03", "別名の組 (塗装ロボット / R-03) の片方を消す"),
    ],
)
def test_map_refuses_paraphrases_that_change_meaning(old: str, new: str, reason: str):
    doc = f"塗装ロボット (R-03) は{old}。10万円以上。受け付けられません。提出する。\n"
    declarations = declare(same={old: new})
    text = check.report("a.md", doc, f"- {new}\n", declarations)
    assert f"  - 認めない: 「{old}」→「{new}」 ({reason})" in text
    assert "(うち認めない・無効 1 件)" in text


def test_refused_paraphrase_is_not_used_for_matching():
    old = "本番のデータは置けません。"
    new = "- 本番のデータ: 置ける\n"
    declarations = declare(same={"置けません": "置ける"})
    assert check.report("a.md", old, new, declarations).count("否定・禁止") == 2


def test_map_entries_must_exist_in_the_documents():
    declarations = declare(
        same={"締め切り": "締切日", "存在しない言葉": "x"}, pairs=[["A 装置", "A-1"]]
    )
    text = check.report("a.md", DUP_OLD, DUP_NEW, declarations)
    assert "  - 無効: 「締め切り」→「締切日」 (圧縮後の文書に「締切日」が無い)" in text
    assert check.unused_declarations(declarations) == [
        "「存在しない言葉」が元の文書に無い (same)",
        "別名の組「A 装置」「A-1」が元の文書に無い",
    ]


def test_declared_pairs_are_checked():
    old = "| 装置 | 機番 |\n| --- | --- |\n| 塗装ロボット | R-03 |\n"
    declarations = declare(pairs=[["塗装ロボット", "R-03"]])
    text = check.report("a.md", old, "- R-03\n", declarations)
    assert "  - 塗装ロボット / R-03 → 「塗装ロボット」が無い" in text
    assert "  - 別名の組: 「塗装ロボット」と「R-03」" in text


def test_parse_map_reports_broken_input():
    assert check.parse_map("{").errors[0].startswith("マップの JSON を読めません")
    assert check.parse_map("[]").errors == [
        "マップは {...} (オブジェクト) で書いてください"
    ]
    broken = check.parse_map('{"same": [["a"]], "merged": [1], "extra": {}}')
    assert broken.items == []
    assert broken.errors[-1] == "知らない項目です: extra"
    listed = check.parse_map('{"same": [["a", "b"]], "merged": [["c", "d"]]}')
    assert [(d.kind, d.old, d.new) for d in listed.items] == [
        ("same", "a", "b"),
        ("merged", "c", "d"),
    ]


def test_split_map_takes_only_the_block_after_the_patch():
    patch = add_file_patch("a.md", "*** Begin Map\n本文")
    text = patch + '*** Begin Map\n{"same": {}}\n*** End Map\n'
    rest, body = check.split_map(text)
    assert rest == patch
    assert body == '{"same": {}}\n'
    assert check.split_map(patch) == (patch, None)


def test_compare_with_map_option(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    (tmp_path / "old.md").write_text(DUP_OLD, encoding="utf-8")
    (tmp_path / "new.md").write_text(DUP_NEW, encoding="utf-8")
    (tmp_path / "map.json").write_text(
        '{"same": {"7日": "1週間", "無い言葉": "x"}}', encoding="utf-8"
    )
    old, new, mapping = (str(tmp_path / n) for n in ("old.md", "new.md", "map.json"))
    assert check.main(["--compare", old, new, "--map", mapping]) == 0
    out = capsys.readouterr().out
    assert "  - 言い換え: 「7日」→「1週間」 (数値が変わる)" in out
    assert "### 使えなかった申告\n\n- 「無い言葉」が元の文書に無い (same)" in out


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


def test_skill_merges_paraphrased_duplicates_but_keeps_aliases():
    body = skill_body()
    assert "### 言い換えの重複をまとめる" in body
    assert "**主語・対象・条件・数値が 1 つでも違う文はまとめない**" in body
    assert "**言葉の揺れは 1 つにそろえる**" in body
    assert "**別名の組はそろえない**" in body
    assert "- **別名の組**: 同じ物を指す名前と識別子" in body


def test_skill_explains_the_map():
    """申告の例が check.py で読め、出力するコマンドの例にマップがある"""
    import json

    body = skill_body()
    assert "### 言い換えの申告" in body
    example = body.split("```json\n", 1)[1].split("```", 1)[0]
    declarations = check.parse_map(example)
    assert declarations.errors == []
    assert {d.kind for d in declarations.items} == {"same", "merged", "pairs"}
    assert json.loads(example)
    command = body.split("```powershell\n", 2)[2].split("```", 1)[0]
    rest, mapping = check.split_map(command)
    assert mapping is not None and check.parse_map(mapping).errors == []
    assert rest.rstrip().endswith(
        "'@ | python ${CTX} run -- python ${SKILL_DIR}/check.py"
    )
    for words in [
        "**別名の組**",
        "**申告された言い換え**",
        "使えなかった申告",
        "向きが逆",
    ]:
        assert words in body, words


def test_skill_example_of_merged_line_matches():
    """SKILL.md の「否定の形を残す」まとめ方の例が、申告どおりに照合される"""
    body = skill_body()
    line = body.split("(例 `", 1)[1].split("`", 1)[0]
    assert line in DUP_NEW


def test_skill_has_the_rules_found_in_testing():
    """試験で見つかった落としやすいもの (件数・必要・おおよそ・別の数値の同じ決まり)"""
    body = skill_body()
    for words in [
        "一覧の数 (「対象は次の4台」「3つのシステム」) も残す",
        "「〜が必要」は体言止めにしても「必要」「必須」を残す",
        "「約」「ほぼ」「おおむね」「程度」",
        "「90日ごと」と「3か月に1回」",
        "前の文を受けた条件",
        "言葉を変えた言い換え・まとめは、すべて書く",
        "`「以上・以下」などの範囲の言葉が無い`",
    ]:
        assert words in body, words


# ---------------------------------------------------------------------------
# 資料から新しく書いた文書・スライドの照合 (--source)
# ---------------------------------------------------------------------------

NOTES = """\
# 定例会議 議事録 (11月20日)

出席: 田中部長、佐藤さん、鈴木さん

## 新勤怠システムの導入

新しい勤怠システム「TimeCard」を来年4月1日から導入する予定です。費用は年間120万円の見込みです。
まずは開発部と営業部の2部署で、2月から試験運用を行います。試験運用の担当は佐藤さんです。

## 打刻のルール

出勤と退勤の打刻は必ず必要です。打刻を忘れた場合は、3日以内に上長に申請してください。

## 課題

- スマホからの打刻は、セキュリティの確認が終わるまで使えません。
- 乾燥炉の温度が設定に対して±5℃以内であることを確認します。
- 温度が±5℃を超えてずれている場合は、運転を止めて班長に連絡してください。
"""

SLIDES_GOOD = """\
---
marp: true
theme: kit-slides
paginate: true
---

<!-- _class: cover -->

# 新勤怠システム TimeCard の導入

---

## 導入の概要

- 来年4月1日から導入 (予定)
- 費用: 年間120万円 (見込み)
- 2月から開発部・営業部で試験運用 (担当: 佐藤さん)

---

<!-- _class: center -->

## 打刻のルール

- 出勤・退勤の打刻は必須
- 打刻を忘れたら、3日以内に上長に申請
- スマホからの打刻: セキュリティの確認が終わるまで使えない
- 温度が±5℃を超えてずれている場合は、運転を止めて班長に連絡
"""


def test_is_slides_reads_front_matter():
    assert check.is_slides(SLIDES_GOOD)
    assert not check.is_slides(NOTES)
    assert not check.is_slides("# marp: true\n")


@pytest.mark.parametrize(
    ("old", "new", "from_source", "kind"),
    [
        (NOTES, SLIDES_GOOD, True, check.SLIDES),
        (NOTES, SLIDES_GOOD, False, check.SLIDES),  # --compare で資料とスライドを比べる
        (SLIDES_GOOD, SLIDES_GOOD, False, check.COMPRESS),  # スライドの圧縮
        (NOTES, GOOD, True, check.SOURCE),
        (NOTES, GOOD, False, check.COMPRESS),
    ],
)
def test_check_kind(old: str, new: str, from_source: bool, kind: str):
    assert check.check_kind(old, new, from_source) == kind


def test_slides_report_only_wrong_lines():
    """スライドに載せていない説明の文は出さず、載せていない値は一覧にする"""
    out = check.report("s.md", NOTES, SLIDES_GOOD, kind=check.SLIDES)
    assert out.startswith("### s.md (スライド)\n\n- 文字数: 資料 ")
    assert "- 要確認の文: なし" in out
    assert "- スライドに載せていない値 (" in out
    assert "  - 人・組織: `田中部長`, `鈴木さん`" in out
    assert "TimeCard" not in out  # 説明の語 (英字・かぎかっこの語) は確かめない


@pytest.mark.parametrize(
    ("before", "after", "reason"),
    [
        ("担当: 佐藤さん", "担当: 鈴木さん", "対応する行に 佐藤さん が無い"),
        (
            "スマホからの打刻: セキュリティの確認が終わるまで使えない",
            "スマホからの打刻はできる",
            "「否定・禁止」の言葉が無い",
        ),
        ("導入 (予定)", "導入", "「見込み」の言葉が無い"),
        ("3日以内に", "3日を過ぎたら", "「以上・以下」などの範囲の言葉が無い"),
        ("3日以内に", "3日以上たってから", "以上・以下の向きが逆"),
    ],
)
def test_slides_find_wrong_lines(before: str, after: str, reason: str):
    bad = SLIDES_GOOD.replace(before, after)
    assert bad != SLIDES_GOOD
    found = check.unmatched_sentences(NOTES, bad, brief=True)
    assert [r for _, r in found if r.endswith(reason)], found


def test_slides_keep_condition_of_kept_line():
    """「不在のときは、保全課に連絡」の条件だけが消えた行を、残った節から見つける"""
    old = "班長が不在のときは、保全課(内線 2345)に連絡します。"
    good = (
        "---\nmarp: true\n---\n\n## 異常時\n\n- 不在のときは保全課 (内線 2345) に連絡\n"
    )
    bad = "---\nmarp: true\n---\n\n## 異常時\n\n- 保全課 (内線 2345) に連絡\n"
    assert check.unmatched_sentences(old, good, brief=True) == []
    assert check.unmatched_sentences(old, bad, brief=True) == [
        (old, "「条件」の言葉が無い")
    ]


def test_slides_do_not_match_lines_of_other_sentences():
    """「±5℃以内を確認」を、別の文 (「±5℃を超えたら止める」) の行と比べて逆とは言わない"""
    found = check.unmatched_sentences(NOTES, SLIDES_GOOD, brief=True)
    assert [r for _, r in found if r != check.NOT_FOUND] == []


def test_slides_ignore_both_missing_pairs():
    old = "塗装ロボット (R-03) は毎週月曜日に点検します。乾燥炉 (D-11) は月1回です。"
    new = "---\nmarp: true\n---\n\n## 点検\n\n- 塗装ロボット (R-03): 毎週月曜日\n"
    out = check.report("s.md", old, new, kind=check.SLIDES)
    assert "1 組とも残っている" in out  # 載せなかった D-11 の組は数えない
    half = new.replace(" (R-03)", "")
    assert "  - 塗装ロボット / R-03 → 「R-03」が無い" in check.report(
        "s.md", old, half, kind=check.SLIDES
    )


def test_source_report_labels():
    out = check.report("d.md", NOTES, GOOD, kind=check.SOURCE)
    assert out.startswith("### d.md\n\n- 文字数: 資料 ")
    assert "- 資料にあって文書に無い重要語 (" in out


def test_directive_comments_are_not_content():
    """Marp のディレクティブ (`<!-- _class: table -->`) は行として数えない"""
    lines = check.plain_lines("<!-- _class: table -->\n\n## 予定\n")
    assert all("_class" not in line for line in lines)


def test_unit_after_number_is_not_a_word():
    """「15分程度」「3日以内」の単位の漢字を、後ろの語とつなげない"""
    assert "分程" not in check.content_tokens("デモは15分程度")
    assert "日以" not in check.content_tokens("3日以内に申請")


@pytest.mark.parametrize("text", ["見積もり確認の後", "毎日の始業前)"])
def test_before_after_at_end_is_a_condition(text: str):
    assert "条件" in check.marker_groups(text)


@needs_binary
def test_apply_with_source_reports_new_file(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "docs" / "notes.md").write_text(NOTES, encoding="utf-8")
    bad = SLIDES_GOOD.replace("担当: 佐藤さん", "担当: 鈴木さん")
    (project / "patch.txt").write_text(
        add_file_patch("slides/a.md", bad), encoding="utf-8"
    )
    assert check.main(["-f", "patch.txt", "--source", "docs/notes.md"]) == 0
    out = capsys.readouterr().out
    assert (project / "slides" / "a.md").read_text(encoding="utf-8") == bad
    assert (
        f"## 元の資料との照合\n\n{check.NO_MAP}\n\n### slides/a.md (スライド)\n" in out
    )
    assert "試験運用の担当は佐藤さんです。 → 対応する行に 佐藤さん が無い" in out


@needs_binary
def test_apply_with_missing_source_still_applies(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    (project / "patch.txt").write_text(
        add_file_patch("docs/a.md", GOOD), encoding="utf-8"
    )
    assert check.main(["-f", "patch.txt", "--source", "docs/無い.md"]) == 0
    out = capsys.readouterr().out
    assert (project / "docs" / "a.md").is_file()
    assert "- 資料を読めません (パスを確かめる): `docs/無い.md`" in out


def test_skill_covers_writing_new_documents():
    body = skill_body()
    for words in [
        "**新しく書く**",
        "### 新しく書くとき",
        "**資料に無いことを足さない**",
        "**スライドは要点だけ**",
        'check.py --source "docs/議事録_1120.md"\n',
        "## 元の資料との照合",
        "**スライドに載せていない値**",
        "**申告 (`*** Begin Map` 〜 `*** End Map`) は毎回付けます**",
        "- 申告は毎回付ける。言い換え・まとめ・別名の組が無ければ `{}`",
    ]:
        assert words in body, words
    meta, _ = ctx.parse_frontmatter(ctx.read_text(SKILL / "SKILL.md"))
    assert "新しく書く" in meta["description"]


def test_marp_slides_follow_compress_doc():
    _, body = ctx.parse_frontmatter(
        ctx.read_text(SKILL.parent / "marp-slides" / "SKILL.md")
    )
    assert "compress-doc スキル" in body
    assert "${SKILLS_DIR}/compress-doc/check.py --source" in body
    assert (
        "`*** Begin Map` 〜 `*** End Map`、言い換えが無ければ `{}`) を必ず付けます"
        in body
    )


# ---------------------------------------------------------------------------
# スライドの圧縮 (枚数・消えた画像・形の崩れ・入りきらないスライド)
# ---------------------------------------------------------------------------

DECK_HEAD = """\
---
marp: true
theme: kit-slides
paginate: true
---

<!-- _class: cover -->

![bg](assets/background.png)

# 検証環境の見直し

インフラ課
2026年12月8日
"""

DECK = (
    DECK_HEAD
    + """
---

## サーバー A について

- サーバー A は Web サーバーです
- 担当者は田中さんです

---

## サーバー B について

- サーバー B は DB サーバーです
- 担当者は佐藤さんです

---

<!-- _class: image -->

## 今後の進め方

![](assets/flow.svg)
"""
)

DECK_GOOD = (
    DECK_HEAD
    + """
---

<!-- _class: table -->

## サーバー

| サーバー | 用途 | 担当 |
| --- | --- | --- |
| A | Web サーバー | 田中さん |
| B | DB サーバー | 佐藤さん |

---

<!-- _class: image -->

## 今後の進め方

![](assets/flow.svg)
"""
)

needs_marp = pytest.mark.skipif(
    check.load_marp() is None, reason="marp-slides スキルが無い"
)


@pytest.fixture
def deck_dir(tmp_path: Path) -> Path:
    assets = tmp_path / "assets"
    assets.mkdir()
    marp_assets = SKILL.parent / "marp-slides" / "assets"
    for name in ("background.png", "logo.png"):
        (assets / name).write_bytes((marp_assets / name).read_bytes())
    (assets / "flow.svg").write_bytes((marp_assets / "example-flow.svg").read_bytes())
    return tmp_path


def slide_report(deck_dir: Path, new: str, old: str = DECK) -> str:
    path = deck_dir / "deck.md"
    path.write_text(new, encoding="utf-8")
    return check.report("deck.md", old, new, new_path=path)


@needs_marp
def test_compressed_slides_report(deck_dir: Path):
    out = slide_report(deck_dir, DECK_GOOD)
    assert "- スライドの枚数: 4 → 3" in out
    assert "消えた画像" not in out
    assert "- スライドの形の崩れ: なし" in out
    assert "- 入りきらないスライド: なし" in out
    assert "- 要確認の文: なし" in out


@needs_marp
def test_slides_lost_image(deck_dir: Path):
    without = DECK_GOOD.split("\n---\n\n<!-- _class: image -->")[0] + "\n"
    out = slide_report(deck_dir, without)
    assert (
        "- 消えた画像・図 (元のスライドにあって、圧縮後に無いもの): `assets/flow.svg`"
        in out
    )


@needs_marp
@pytest.mark.parametrize(
    ("before", "after", "problem"),
    [
        (
            "<!-- _class: cover -->\n",
            "",
            "1 枚目が表紙 (`<!-- _class: cover -->`) ではない",
        ),
        (
            "## サーバー\n",
            "## サーバー\n\n## 補足\n",
            "`## タイトル` が 2 個 (1 個にする)",
        ),
        ("<!-- _class: table -->", "<!-- _class: cols -->", "cols の `###` が 0 個"),
        ("## サーバー\n", "# サーバー\n", "`#` の見出しは表紙だけ"),
    ],
)
def test_slides_broken_structure(deck_dir: Path, before: str, after: str, problem: str):
    bad = DECK_GOOD.replace(before, after, 1)
    assert bad != DECK_GOOD
    out = slide_report(deck_dir, bad)
    assert "- スライドの形の崩れ (marp-slides の決まりと違うもの): " in out
    assert problem in out


@needs_marp
def test_slides_that_do_not_fit(deck_dir: Path):
    many = "\n".join(
        f"- 項目 {i}: サーバーごとの詳しい説明を、ひとつのスライドにまとめてしまった例です"
        for i in range(16)
    )
    bad = DECK_GOOD.replace(
        "| B | DB サーバー | 佐藤さん |\n",
        "| B | DB サーバー | 佐藤さん |\n\n" + many + "\n",
    )
    bad = bad.replace("<!-- _class: table -->\n\n", "")
    out = slide_report(deck_dir, bad)
    assert (
        "- 入りきらないスライド (書き出しで文字が小さくなる。まとめすぎなら分ける・削る): 1 枚"
        in out
    )
    assert "  - 2 枚目「サーバー」: " in out and "% に縮小" in out


def test_slide_checks_are_skipped_for_documents():
    out = check.report("a.md", ORIGINAL, GOOD)
    assert "スライド" not in out


def test_skill_covers_compressing_slides():
    body = skill_body()
    for words in [
        "### スライドを圧縮する",
        "**入りきらないならまとめない**",
        "**アジェンダ・まとめのスライドは残す**",
        "**図・画像を落とさない**",
        "`table` レイアウトの 1 枚の表にする",
        "**入りきらないスライド**",
    ]:
        assert words in body, words
    _, marp_body = ctx.parse_frontmatter(
        ctx.read_text(SKILL.parent / "marp-slides" / "SKILL.md")
    )
    assert "「スライドを圧縮する」" in marp_body
