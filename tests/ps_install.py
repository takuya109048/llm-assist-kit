"""テスト用: install.ps1 を PowerShell で動かす (PowerShell が無ければテストを飛ばす)"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

KIT = Path(__file__).resolve().parent.parent
SCRIPT = KIT / "install.ps1"
POWERSHELLS = ("powershell", "pwsh")  # Windows PowerShell 5.1 / PowerShell 7
SHELLS = [ps for ps in POWERSHELLS if shutil.which(ps)]

# PowerShell ごとに実行する (無ければ 1 回だけ飛ばす)
each_shell = pytest.mark.parametrize("shell", SHELLS or ["(none)"])


def need(shell: str) -> None:
    if shell == "(none)":
        pytest.skip("PowerShell が無い")


def any_shell() -> str:
    if not SHELLS:
        pytest.skip("PowerShell が無い")
    return SHELLS[0]


def ps_quote(text: str) -> str:
    """PowerShell の単一引用符の文字列にする (' は '' にする)"""
    return "'" + text.replace("'", "''") + "'"


def _result(r: subprocess.CompletedProcess[bytes]) -> tuple[int, str]:
    out = r.stdout.decode("utf-8", errors="replace")
    out += r.stderr.decode("utf-8", errors="replace")
    return r.returncode, out


def run_install(
    shell: str, *args: str, env: dict[str, str] | None = None
) -> tuple[int, str]:
    """install.ps1 を -File で実行する (shell は名前か実行ファイルのパス)

    VS Code を入れたり右クリックの設定を変えたりしないよう、いつも -NoVSCode を付ける。
    """
    exe = shell if Path(shell).is_absolute() else shutil.which(shell)
    assert exe
    r = subprocess.run(
        [
            exe,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SCRIPT),
            "-NoVSCode",
            *args,
        ],
        capture_output=True,
        env=env,
        timeout=180,
    )
    return _result(r)


def run_ps(shell: str, code: str, env: dict[str, str] | None = None) -> tuple[int, str]:
    """install.ps1 をドットソースしてから code を実行する (関数を差し替えて試すとき)

    引用符や日本語を確実に渡すため、UTF-8 (BOM 付き) の .ps1 に書いて -File で実行する。
    """
    exe = shutil.which(shell)
    assert exe
    body = (
        "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false\n"
        f". {ps_quote(str(SCRIPT))}\n"
        f"{code}\n"
    )
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "run.ps1"
        file.write_text(body, encoding="utf-8-sig")
        r = subprocess.run(
            [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(file)],
            capture_output=True,
            env=env,
            timeout=180,
        )
    return _result(r)


def functions(shell: str | None = None) -> list[dict[str, Any]]:
    """install.ps1 の $Functions (Name・Script・Description・Arguments)"""
    code, out = run_ps(
        shell or any_shell(),
        "ConvertTo-Json -InputObject @($Functions) -Depth 3 -Compress",
    )
    assert code == 0, out
    items = json.loads(out)
    for f in items:
        args = f.get("Arguments") or []
        f["Arguments"] = [args] if isinstance(args, str) else list(args)
    return items


def register(shell: str, profile: Path) -> None:
    """関数を profile に登録する (Python はテストを実行している Python)"""
    code, out = run_install(
        shell, "-Python", sys.executable, "-NoPathChange", "-ProfilePath", str(profile)
    )
    assert code == 0, out
