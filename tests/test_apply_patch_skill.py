"""apply-patch スキル (skills/apply-patch/apply.py と同梱の apply_patch) のテスト"""

from __future__ import annotations

import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

SKILL = Path(__file__).resolve().parent.parent / "skills" / "apply-patch"


def load_apply() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "apply_patch_skill", SKILL / "apply.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


apply = load_apply()


def has_binary() -> bool:
    exe = "apply_patch.exe" if sys.platform == "win32" else "apply_patch"
    with zipfile.ZipFile(apply.ZIP_PATH) as zf:
        return f"{apply.platform_key()}/{exe}" in zf.namelist()


needs_binary = pytest.mark.skipif(
    not has_binary(), reason="この OS 用の apply_patch が zip に入っていない"
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.chdir(root)
    return root


def run_apply(
    capsys: pytest.CaptureFixture[str], patch_text: str, *args: str
) -> tuple[int, str]:
    """パッチをファイル経由で渡して apply.main を呼ぶ"""
    Path("patch.txt").write_text(patch_text, encoding="utf-8")
    try:
        capsys.readouterr()
        code = apply.main(["-f", "patch.txt", *args])
        return code, capsys.readouterr().out
    finally:
        Path("patch.txt").unlink()


# ---------------------------------------------------------------------------
# パッチの取り出し
# ---------------------------------------------------------------------------

PATCH = """*** Begin Patch
*** Add File: a.txt
+hello
*** End Patch
"""


def test_extract_from_llm_message():
    message = (
        "次のように修正します。\r\n\r\n```text\r\n"
        + PATCH.replace("\n", "\r\n")
        + "```\r\n\r\n適用してください。"
    )
    assert apply.extract_patches(message) == [PATCH]


def test_extract_multiple_and_none():
    second = PATCH.replace("a.txt", "b.txt")
    assert apply.extract_patches(PATCH + "\n間の文章\n" + second) == [PATCH, second]
    assert apply.extract_patches("パッチなし") == []


def test_extract_unclosed_is_error():
    with pytest.raises(ValueError, match="End Patch"):
        apply.extract_patches("*** Begin Patch\n*** Add File: a\n+x\n")


def test_extract_restarts_on_new_begin():
    text = "*** Begin Patch\n*** Add File: broken\n" + PATCH
    assert apply.extract_patches(text) == [PATCH]


def test_extract_strips_only_control_lines():
    text = (
        "  *** Begin Patch\n"
        "  *** Update File: a.md  \n"
        "@@\n"
        " *** 本文の区切り線 ***\n"
        "-  old\n"
        "+  new\n"
        "  *** End of File\n"
        "  *** End Patch  \n"
    )
    (patch,) = apply.extract_patches(text)
    assert patch == (
        "*** Begin Patch\n"
        "*** Update File: a.md\n"
        "@@\n"
        " *** 本文の区切り線 ***\n"
        "-  old\n"
        "+  new\n"
        "*** End of File\n"
        "*** End Patch\n"
    )


def test_summarize():
    patch = (
        "*** Begin Patch\n*** Add File: n.py\n+x\n*** Update File: a.py\n"
        "*** Move to: b.py\n@@\n-x\n+y\n*** Delete File: old.py\n*** End Patch\n"
    )
    assert apply.summarize(patch) == [
        ("Add File", "n.py"),
        ("Update File", "a.py"),
        ("Move to", "b.py"),
        ("Delete File", "old.py"),
    ]


@pytest.mark.parametrize(
    ("path", "unsafe"),
    [
        ("src/a.py", False),
        ("./a.py", False),
        ("a/../b.py", False),
        ("../a.py", True),
        ("a/../../b.py", True),
        ("/etc/passwd", True),
        ("C:\\Windows\\x.txt", True),
        ("C:x.txt", True),
        ("\\\\server\\share\\x", True),
        ("a\\..\\..\\b", True),
    ],
)
def test_unsafe_path(path: str, unsafe: bool):
    assert apply.unsafe_path(path) is unsafe


# ---------------------------------------------------------------------------
# main (apply_patch を実行しない部分)
# ---------------------------------------------------------------------------


def test_dry_run(project: Path, capsys: pytest.CaptureFixture[str]):
    patch = (
        "*** Begin Patch\n*** Add File: n.py\n+x\n*** Update File: a.py\n"
        "*** Move to: b.py\n@@\n-x\n+y\n*** Delete File: old.py\n*** End Patch\n"
    )
    code, out = run_apply(capsys, patch, "--dry-run")
    assert code == 0
    assert "  追加: n.py\n  更新: a.py\n    → 移動先: b.py\n  削除: old.py\n" in out
    assert "--dry-run のため適用していません" in out
    assert not (project / "n.py").exists()


def test_rejects_paths_outside_project(
    project: Path, capsys: pytest.CaptureFixture[str]
):
    code, out = run_apply(capsys, PATCH.replace("a.txt", "../evil.txt"))
    assert code == 1
    assert "プロジェクトの外を指すパス" in out
    assert "../evil.txt" in out
    assert not (project.parent / "evil.txt").exists()


def test_no_patch(project: Path, capsys: pytest.CaptureFixture[str]):
    code, out = run_apply(capsys, "ただの文章")
    assert code == 1
    assert "パッチが見つかりません" in out


def test_reads_clipboard_by_default(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(apply, "read_clipboard", lambda: "回答\n" + PATCH)
    assert apply.main(["--dry-run"]) == 0
    assert "追加: a.txt" in capsys.readouterr().out


def test_reads_stdin(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    stdin = io.TextIOWrapper(io.BytesIO(PATCH.encode("utf-8")), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", stdin)
    assert apply.main(["-f", "-", "--dry-run"]) == 0
    assert "追加: a.txt" in capsys.readouterr().out


def test_missing_platform_binary(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(apply, "platform_key", lambda: "plan9-mips")
    code, out = run_apply(capsys, PATCH)
    assert code == 1
    assert "この OS (plan9-mips) 用の apply_patch は zip に入っていません" in out
    assert not (project / "a.txt").exists()


def test_backup_restore(project: Path):
    (project / "keep.txt").write_text("before", encoding="utf-8")
    backup = apply.Backup(["keep.txt", "new.txt", "keep.txt"])
    (project / "keep.txt").write_text("after", encoding="utf-8")
    (project / "new.txt").write_text("created", encoding="utf-8")
    assert sorted(backup.restore()) == ["keep.txt", "new.txt"]
    assert (project / "keep.txt").read_text(encoding="utf-8") == "before"
    assert not (project / "new.txt").exists()
    assert backup.restore() == []  # 変化が無ければ何もしない


def test_zip_contents():
    with zipfile.ZipFile(apply.ZIP_PATH) as zf:
        names = set(zf.namelist())
        info = zf.read("BUILD_INFO.txt").decode("utf-8")
    assert {"LICENSE", "NOTICE", "BUILD_INFO.txt"} <= names
    assert {"linux-x86_64/apply_patch", "windows-x86_64/apply_patch.exe"} <= names
    assert "commit: " in info
    assert "github.com/openai/codex" in info


# ---------------------------------------------------------------------------
# 実際に apply_patch で適用する
# ---------------------------------------------------------------------------


@needs_binary
def test_add_update_move_delete(project: Path, capsys: pytest.CaptureFixture[str]):
    (project / "src").mkdir()
    (project / "src" / "app.py").write_text(
        "def greet():\n    print('Hi')\n\n\ndef main():\n    greet()\n",
        encoding="utf-8",
    )
    (project / "old.txt").write_text("old\n", encoding="utf-8")
    patch = """以下を適用してください。
```
*** Begin Patch
*** Add File: docs/日本語.md
+# 見出し
+
+本文
*** Update File: src/app.py
*** Move to: src/main.py
@@ def greet():
-    print('Hi')
+    print('こんにちは')
*** Delete File: old.txt
*** End Patch
```
"""
    code, out = run_apply(capsys, patch)
    assert code == 0, out
    assert "Success. Updated the following files:" in out
    assert (project / "docs" / "日本語.md").read_text(encoding="utf-8") == (
        "# 見出し\n\n本文\n"
    )
    assert not (project / "src" / "app.py").exists()
    assert (project / "src" / "main.py").read_text(encoding="utf-8") == (
        "def greet():\n    print('こんにちは')\n\n\ndef main():\n    greet()\n"
    )
    assert not (project / "old.txt").exists()


def test_split_by_file():
    first = (
        "*** Begin Patch\n"
        "*** Add File: a.txt\n+1\n"
        "*** Update File: b.txt\n*** Move to: c.txt\n@@\n-x\n+y\n"
        "*** Delete File: d.txt\n"
        "*** End Patch\n"
    )
    # 2 つ目のパッチ: 1 つ目で追加した a.txt と、移動先の c.txt を更新する
    second = (
        "*** Begin Patch\n"
        "*** Update File: ./a.txt\n@@\n-1\n+2\n"
        "*** Update File: c.txt\n@@\n-y\n+z\n"
        "*** End Patch\n"
    )
    units = apply.split_by_file([first, second])
    assert [paths for paths, _ in units] == [
        ["a.txt", "./a.txt"],
        ["b.txt", "c.txt"],
        ["d.txt"],
    ]
    assert units[0][1] == (
        "*** Begin Patch\n"
        "*** Add File: a.txt\n+1\n"
        "*** Update File: ./a.txt\n@@\n-1\n+2\n"
        "*** End Patch\n"
    )
    assert units[1][1] == (
        "*** Begin Patch\n"
        "*** Update File: b.txt\n*** Move to: c.txt\n@@\n-x\n+y\n"
        "*** Update File: c.txt\n@@\n-y\n+z\n"
        "*** End Patch\n"
    )
    assert units[2][1] == "*** Begin Patch\n*** Delete File: d.txt\n*** End Patch\n"


def test_split_by_file_merges_bridged_units():
    """後の操作が 2 つの単位にまたがるときは、両方を 1 つにまとめる"""
    patch = (
        "*** Begin Patch\n"
        "*** Add File: a.txt\n+1\n"
        "*** Add File: b.txt\n+2\n"
        "*** Update File: a.txt\n*** Move to: b.txt\n@@\n-1\n+3\n"
        "*** End Patch\n"
    )
    units = apply.split_by_file([patch])
    assert [paths for paths, _ in units] == [["a.txt", "b.txt"]]


@needs_binary
def test_failure_keeps_other_files(project: Path, capsys: pytest.CaptureFixture[str]):
    (project / "a.txt").write_text("one\n", encoding="utf-8")
    (project / "b.txt").write_text("keep\n", encoding="utf-8")
    (project / "c.txt").write_text("c1\n", encoding="utf-8")
    first = "*** Begin Patch\n*** Add File: first.txt\n+1\n*** End Patch\n"
    # 2 つ目のパッチ: b.txt の更新 (存在しない行) と、c.txt の追加後の更新 (失敗) 以外は成功する
    second = (
        "*** Begin Patch\n"
        "*** Delete File: a.txt\n"
        "*** Add File: new.txt\n+new\n"
        "*** Update File: b.txt\n@@\n-no such line\n+x\n"
        "*** Update File: c.txt\n@@\n-c1\n+c2\n"
        "*** Update File: c.txt\n@@\n-no such line\n+c3\n"
        "*** End Patch\n"
    )
    code, out = run_apply(capsys, first + second)
    assert code != 0
    assert "Success. Updated the following files:" in out
    assert "A first.txt" in out
    assert "D a.txt" in out
    assert "A new.txt" in out
    assert "失敗しました (終了コード 1): b.txt" in out
    assert "失敗しました (終了コード 1): c.txt" in out
    assert "2/5 件のファイル操作に失敗しました" in out
    assert "ほかのファイルの変更は適用済みです" in out
    # 成功したファイルは適用したまま
    assert (project / "first.txt").read_text(encoding="utf-8") == "1\n"
    assert not (project / "a.txt").exists()
    assert (project / "new.txt").read_text(encoding="utf-8") == "new\n"
    # 失敗したファイルは元のまま (c.txt は途中まで適用された状態も残さない)
    assert (project / "b.txt").read_text(encoding="utf-8") == "keep\n"
    assert (project / "c.txt").read_text(encoding="utf-8") == "c1\n"


@needs_binary
def test_all_failed(project: Path, capsys: pytest.CaptureFixture[str]):
    (project / "a.txt").write_text("one\n", encoding="utf-8")
    patch = "*** Begin Patch\n*** Update File: a.txt\n@@\n-two\n+x\n*** End Patch\n"
    code, out = run_apply(capsys, patch)
    assert code != 0
    assert "Success." not in out
    assert "1/1 件のファイル操作に失敗しました" in out
    assert "適用済み" not in out
    assert (project / "a.txt").read_text(encoding="utf-8") == "one\n"


@needs_binary
def test_through_ctx_run(project: Path):
    """実際の使い方: ctx.py run 経由で実行し、結果を LLM に貼る形にする"""
    (project / "patch.txt").write_text(PATCH, encoding="utf-8")
    ctx_py = SKILL.parent.parent / "ctx.py"
    r = subprocess.run(
        [
            sys.executable,
            str(ctx_py),
            "run",
            "--stdout",
            "--",
            sys.executable,
            str(SKILL / "apply.py"),
            "-f",
            "patch.txt",
        ],
        capture_output=True,
        cwd=project,
    )
    # Windows では標準出力の改行が \r\n になるのでそろえる
    out = r.stdout.decode("utf-8").replace("\r\n", "\n")
    assert r.returncode == 0, out + r.stderr.decode("utf-8", errors="replace")
    assert "- 終了コード: 0 (成功)" in out
    assert "追加: a.txt" in out
    assert "Success. Updated the following files:\nA a.txt" in out
    assert (project / "a.txt").read_text(encoding="utf-8") == "hello\n"


# ---------------------------------------------------------------------------
# PowerShell のコマンドとして実行する (SKILL.md で LLM に出させる形)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "text"),
    [
        ("日本語\n".encode(), "日本語\n"),
        ("﻿日本語\r\n".encode(), "日本語\r\n"),  # BOM 付き UTF-8
        ("日本語".encode("cp932"), "日本語"),
    ],
)
def test_decode_input(data: bytes, text: str):
    assert apply.decode_input(data) == text


def powershell_blocks() -> list[tuple[str, str]]:
    """SKILL.md の、パッチを適用する powershell コードブロック (雛形と例) を
    (囲みのバッククォート, 中身) で取り出す。囲みは ``` 以上の任意の長さ"""
    body = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    blocks = re.findall(r"(?m)^(`{3,})powershell\n(.*?)^\1$", body, re.S)
    return [(fence, b) for fence, b in blocks if "*** Begin Patch" in b]


def longest_backtick_run(text: str) -> int:
    return max((len(m) for m in re.findall(r"`+", text)), default=0)


def test_skill_md_command_form():
    """SKILL.md の雛形と例が、同じ形のコマンドになっている"""
    blocks = powershell_blocks()
    assert len(blocks) == 1 + len(EXAMPLES)  # 雛形と例
    for _, block in blocks:
        lines = block.rstrip("\n").split("\n")
        assert lines[0] == "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)"
        assert lines[1] == "@'"
        assert lines[2] == "*** Begin Patch"
        assert lines[-2] == "*** End Patch"
        assert lines[-1] == (
            "'@ | python ${CTX} run -- python ${SKILL_DIR}/apply.py -f -"
        )


def test_skill_md_fences_are_longer_than_contents():
    """コードブロックの囲みは、中にある最長のバッククォートの連続より長い

    (囲みが短いと、プラットフォームによってはコードブロックが途中で切れる)
    """
    blocks = powershell_blocks()
    assert any(longest_backtick_run(b) >= 3 for _, b in blocks), (
        "中に ``` を含む例 (Markdown の修正) が無い"
    )
    for fence, block in blocks:
        assert len(fence) > longest_backtick_run(block), block[:80]
    body = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "中にある最長の連続より 1 つ多く" in body


# SKILL.md の例ごとに: (適用前のファイル, 適用後に期待する内容 (None は削除))
EXAMPLES: list[tuple[dict[str, str], dict[str, str | None]]] = [
    (
        {
            "src/app.py": 'def greet(name):\n    print("Hi " + name)\n',
            "old.txt": "old\n",
        },
        {
            "src/app.py": 'def greet(name):\n    print(f"こんにちは、{name} さん")\n',
            "docs/usage.md": "# 使い方\n\n`python src/app.py` で起動します。\n",
            "old.txt": None,
        },
    ),
    (
        {"README.md": "# todo-cli\n\nToDo 管理ツールです。\n"},
        {
            "README.md": (
                "# todo-cli\n\n## インストール\n\n```bash\npip install -e .\n```\n"
                "\nToDo 管理ツールです。\n"
            ),
        },
    ),
]


def prepare(project: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text(content, encoding="utf-8")


def check(project: Path, expected: dict[str, str | None]) -> None:
    for rel, content in expected.items():
        if content is None:
            assert not (project / rel).exists(), rel
        else:
            assert (project / rel).read_text(encoding="utf-8") == content, rel


@needs_binary
@pytest.mark.parametrize("index", range(len(EXAMPLES)))
def test_skill_md_examples_apply(
    index: int, project: Path, capsys: pytest.CaptureFixture[str]
):
    """SKILL.md の例のパッチ (ヒアストリングの中身) が、そのまま適用できる"""
    before, after = EXAMPLES[index]
    prepare(project, before)
    _, block = powershell_blocks()[1 + index]
    code, out = run_apply(capsys, block)
    assert code == 0, out
    check(project, after)


@needs_binary
def test_stdin_pipe_utf8_with_bom(project: Path):
    """PowerShell が BOM 付き UTF-8・CRLF で渡しても適用できる"""
    patch = "*** Begin Patch\r\n*** Add File: 日本語.txt\r\n+こんにちは\r\n*** End Patch\r\n"
    r = subprocess.run(
        [sys.executable, str(SKILL / "apply.py"), "-f", "-"],
        input=b"\xef\xbb\xbf" + patch.encode("utf-8"),
        capture_output=True,
        cwd=project,
        # 英語版 Windows でパイプに出すときと同じ文字コード。日本語の出力で落ちないこと
        env=dict(os.environ, PYTHONIOENCODING="cp1252"),
    )
    assert r.returncode == 0, r.stdout.decode("utf-8", errors="replace")
    assert (project / "日本語.txt").read_text(encoding="utf-8") == "こんにちは\n"
    assert "追加: 日本語.txt" in r.stdout.decode("utf-8")


def available_powershells() -> list[str]:
    return [ps for ps in ("powershell", "pwsh") if shutil.which(ps)]


@needs_binary
@pytest.mark.parametrize("index", range(len(EXAMPLES)))
@pytest.mark.parametrize("shell", available_powershells() or ["(none)"])
def test_skill_md_example_in_powershell(
    shell: str, index: int, project: Path, tmp_path: Path
):
    """SKILL.md の例のコマンドを、実際の PowerShell に貼ったのと同じように実行する"""
    if shell == "(none)":
        pytest.skip("PowerShell が無い")
    if not shutil.which("python"):
        pytest.skip("python コマンドが無い")
    before, after = EXAMPLES[index]
    prepare(project, before)

    _, example = powershell_blocks()[1 + index]
    ctx_py = (SKILL.parent.parent / "ctx.py").as_posix()
    script = (
        example.replace(" run -- ", " run --stdout -- ")
        .replace("${CTX}", ctx_py)
        .replace("${SKILL_DIR}", SKILL.as_posix())
    )
    # コンソールに貼ったときと同じく、PowerShell に Unicode のまま読ませる
    ps1 = tmp_path / "paste.ps1"
    ps1.write_text(script, encoding="utf-8-sig")
    r = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        capture_output=True,
        cwd=project,
    )
    out = r.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
    assert r.returncode == 0, out + r.stderr.decode("utf-8", errors="replace")
    assert "- 終了コード: 0 (成功)" in out
    assert "Success. Updated the following files:" in out
    check(project, after)
