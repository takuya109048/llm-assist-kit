"""install.ps1 (Python を用意して PATH を通し、install.py を呼ぶ初期設定) のテスト

Python のダウンロードと PATH の書き換えは実際のユーザーの環境を変えるので試さない。
-Python で Python を指定するか、Python が見つからない環境を作って確かめる。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import install

SCRIPT = install.KIT / "install.ps1"
SHELLS = [ps for ps in install.POWERSHELLS if shutil.which(ps)]


def run_ps1(
    shell: str, *args: str, env: dict[str, str] | None = None
) -> tuple[int, str]:
    exe = shell if os.path.isabs(shell) else shutil.which(shell)
    assert exe
    r = subprocess.run(
        [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args],
        capture_output=True,
        env=env,
        timeout=120,
    )
    out = r.stdout.decode("utf-8", errors="replace")
    out += r.stderr.decode("utf-8", errors="replace")
    return r.returncode, out


def test_saved_as_utf8_with_bom():
    # Windows PowerShell 5.1 は BOM の無いスクリプトを ANSI として読み、日本語が化ける
    data = SCRIPT.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")


shells = pytest.mark.parametrize("shell", SHELLS or ["(none)"])


def need(shell: str) -> None:
    if shell == "(none)":
        pytest.skip("PowerShell が無い")


@shells
def test_parses_without_errors(shell: str):
    need(shell)
    command = (
        "$e = $null; $t = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseFile("
        f"{install.ps_quote(str(SCRIPT))}, [ref]$t, [ref]$e); "
        "$e | ForEach-Object { $_.ToString() }; exit $e.Count"
    )
    r = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
    )
    assert r.returncode == 0, r.stdout.decode("utf-8", errors="replace")


@shells
def test_print_with_given_python(shell: str):
    need(shell)
    code, out = run_ps1(shell, "-Print", "-Python", sys.executable)
    assert code == 0, out
    assert install.BEGIN_MARK in out
    assert "function ctx {" in out
    assert str(install.KIT / "ctx.py") in out


@shells
def test_install_and_uninstall_with_profile(shell: str, tmp_path: Path):
    need(shell)
    profile = tmp_path / "profile.ps1"
    code, out = run_ps1(shell, "-Python", sys.executable, "-ProfilePath", str(profile))
    assert code == 0, out
    assert "登録しました" in out
    text = profile.read_text(encoding="utf-8-sig")
    assert install.BEGIN_MARK in text
    assert "function ctx {" in text

    code, out = run_ps1(
        shell, "-Uninstall", "-Python", sys.executable, "-ProfilePath", str(profile)
    )
    assert code == 0, out
    assert install.BEGIN_MARK not in profile.read_text(encoding="utf-8-sig")


@shells
def test_finds_python_on_path(shell: str, tmp_path: Path):
    need(shell)
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), env.get("PATH", "")]
    )
    code, out = run_ps1(shell, "-Print", env=env)
    assert code == 0, out
    assert install.BEGIN_MARK in out


@shells
def test_rejects_unusable_python(shell: str, tmp_path: Path):
    need(shell)
    code, out = run_ps1(shell, "-Print", "-Python", str(tmp_path / "nope.exe"))
    assert code == 1
    assert "として実行できません" in out


@shells
def test_no_python_without_install(shell: str, tmp_path: Path):
    """Python が見つからず、入れないように指定したときはエラーで終わる"""
    need(shell)
    which = shutil.which(shell)
    assert which
    # /usr/bin/pwsh などはリンクで、そのフォルダには python もあるので、本体のフォルダを使う
    exe = os.path.realpath(which)
    folder = Path(exe).parent
    if any(
        (folder / n).exists()
        for n in ("py", "py.exe", "python", "python.exe", "python3")
    ):
        pytest.skip("PowerShell と同じフォルダに Python がある")
    env = dict(os.environ)
    # PowerShell 自身のフォルダだけを残し、Python を探す場所を空のフォルダにする
    env["PATH"] = str(folder)
    env["LOCALAPPDATA"] = str(tmp_path)
    env["PROGRAMFILES"] = str(tmp_path)
    # 万一 Python が見つかっても、本当のプロファイルには書かない
    profile = tmp_path / "profile.ps1"
    code, out = run_ps1(exe, "-NoInstallPython", "-ProfilePath", str(profile), env=env)
    assert code == 1, out
    assert "が見つかりません" in out
    assert not profile.exists()
