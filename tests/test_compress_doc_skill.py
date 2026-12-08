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
| 個人情報を含むログ | マスキングして保存。マスキング前のログは7日後に自動削除 |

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
    assert {"3", "30", "90", "7", "12", "1", "15"} <= keys.numbers
    assert keys.urls == {"https://example.com/logging"}
    assert keys.code == {"config/fluent-bit.conf"}
    assert {"Fluent", "Bit", "OpenSearch"} <= keys.words
    assert "マスキング" in keys.katakana
    # よく使うカタカナ語は数えない
    assert "ドキュメント" not in keys.katakana
    assert "システム" not in keys.katakana


def test_numbers_after_japanese_are_found():
    """直前が日本語の数値も取り出す (日本語の文字は \\w に入るので、それで弾かない)"""
    assert check.extract_keys("ログは7日後に削除").numbers == {"7"}


def test_list_numbers_and_heading_numbers_are_ignored():
    keys = check.extract_keys("## 2. 方針\n\n1. 検証する\n2) 導入する\n")
    assert keys.numbers == set()


def test_numbers_are_normalized():
    keys = check.extract_keys("費用は１０,０００円、率は2.5%")
    assert keys.numbers == {"10000", "2.5"}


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
    assert lost["numbers"] == ["7"]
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
    assert "  - 数値: `7`" in text
    assert "  - URL: `https://example.com/logging`" in text
    assert "- 消えた重要語: なし" in check.report("a.md", ORIGINAL, GOOD)


def test_report_limits_each_kind():
    old = " ".join(str(n) for n in range(100, 130))
    text = check.report("a.md", old, "なし")
    assert f"ほか {30 - check.SHOW_LIMIT} 件" in text


def test_compare_option(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    (tmp_path / "old.md").write_text(ORIGINAL, encoding="utf-8")
    (tmp_path / "new.md").write_text(BAD, encoding="utf-8")
    code = check.main(["--compare", str(tmp_path / "old.md"), str(tmp_path / "new.md")])
    assert code == 0
    assert "  - 数値: `7`" in capsys.readouterr().out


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
    assert "  - 数値: `7`" in out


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


def test_skill_example_keeps_everything():
    """SKILL.md の例 (元の文 → 圧縮後) で、重要語が 1 つも消えていない"""
    body = skill_body()
    original = body.split("元の文 (一部):\n\n```text\n", 1)[1].split("```", 1)[0]
    compressed = body.split("圧縮後:\n\n```markdown\n", 1)[1].split("```", 1)[0]
    assert check.missing_keys(original, compressed) == {}
    assert check.count_chars(compressed) < check.count_chars(original)


def test_skill_restructures_to_remove_duplication():
    """章をまたいだ重複は、構成を組み替えてなくし、移した先を一覧で示す"""
    body = skill_body()
    assert "### 構成を組み替えて重複をなくす" in body
    assert "元の章立てにはこだわりません" in body
    assert "**違いを消さない**" in body
    assert "**元の章がどこへ行ったかの一覧**" in body
    assert "元の見出しの構成は、必要がなければ保つ" not in body
