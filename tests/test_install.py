"""install.ps1 (Python を用意して PATH を通し、PowerShell のプロファイルに関数を登録する初期設定) のテスト

PowerShell が無い環境では飛ばす (CI の Windows・macOS・Linux には pwsh がある)。
Python のダウンロードと PATH の書き換えは実際のユーザーの環境を変えるので試さない
(-Python で Python を指定し、-NoPathChange を付ける)。
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from ps_install import (
    KIT,
    SCRIPT,
    any_shell,
    each_shell,
    functions,
    need,
    ps_quote,
    register,
    run_install,
    run_ps,
)

BEGIN_MARK = "# >>> llm-assist-kit >>>"
END_MARK = "# <<< llm-assist-kit <<<"
PYTHON = "C:\\Python\\python.exe"
KIT_DIR = "C:\\tools\\llm-assist-kit"


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def ps_string(text: str) -> str:
    """任意の文字列を PowerShell の式にする (改行や引用符をそのまま渡す)"""
    return (
        f"([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64(text)}')))"
    )


def ps_result(shell: str, expression: str, setup: str = "") -> str:
    """PowerShell の式の値 (文字列) を、化けないよう Base64 で受け取る"""
    code, out = run_ps(
        shell,
        setup + "\nWrite-Host ('RESULT:' + [Convert]::ToBase64String("
        f"[Text.Encoding]::UTF8.GetBytes([string]({expression}))))",
    )
    assert code == 0, out
    line = next(ln for ln in out.splitlines() if ln.startswith("RESULT:"))
    return base64.b64decode(line.removeprefix("RESULT:")).decode("utf-8")


def install(*args: str) -> tuple[int, str]:
    return run_install(any_shell(), "-NoPathChange", *args)


def installed_block() -> str:
    return ps_result(
        any_shell(),
        f"Format-Block $Functions {ps_quote(PYTHON)} {ps_quote(str(KIT))}",
    )


# ---------------------------------------------------------------------------
# スクリプトそのもの
# ---------------------------------------------------------------------------


def test_saved_as_utf8_with_bom():
    # Windows PowerShell 5.1 は BOM の無いスクリプトを ANSI として読み、日本語が化ける
    data = SCRIPT.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")


@each_shell
def test_parses_without_errors(shell: str):
    need(shell)
    command = (
        "$e = $null; $t = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseFile("
        f"{ps_quote(str(SCRIPT))}, [ref]$t, [ref]$e); "
        "$e | ForEach-Object { $_.ToString() }; exit $e.Count"
    )
    r = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
    )
    assert r.returncode == 0, r.stdout.decode("utf-8", errors="replace")


def test_dot_source_runs_nothing():
    code, out = run_ps(any_shell(), "Write-Host ('COUNT:' + @($Functions).Count)")
    assert code == 0, out
    assert out.strip().splitlines()[-1].startswith("COUNT:")
    assert "登録しました" not in out


# ---------------------------------------------------------------------------
# 書き込む内容
# ---------------------------------------------------------------------------


def test_functions_registry():
    items = functions()
    names = [f["Name"] for f in items]
    assert "ctx" in names
    assert len(names) == len(set(names))
    for f in items:
        assert (KIT / str(f["Script"])).is_file(), f["Script"]
        assert f["Description"]


def test_render_block():
    lines = ps_result(
        any_shell(), f"Format-Block $Functions {ps_quote(PYTHON)} {ps_quote(KIT_DIR)}"
    ).splitlines()
    assert lines[0].startswith(BEGIN_MARK)
    assert lines[-1] == END_MARK
    ctx_py = KIT_DIR + os.sep + "ctx.py"
    assert f"function ctx {{ & '{PYTHON}' '{ctx_py}' @args }}" in lines
    addcommit = KIT_DIR + os.sep + "commands" + os.sep + "addcommit.py"
    assert f"function addcommit {{ & '{PYTHON}' '{addcommit}' @args }}" in lines


def test_ps_quote_escapes_single_quote():
    got = ps_result(any_shell(), "ConvertTo-PSQuote " + ps_quote("C:\\O'Brien\\x"))
    assert got == "'C:\\O''Brien\\x'"


# ---------------------------------------------------------------------------
# 管理範囲の差し替え
# ---------------------------------------------------------------------------


def update_blocks(cases: list[tuple[str, str | None]]) -> list[str]:
    """Update-Block をまとめて試す (PowerShell の起動を 1 回にする)"""
    data = json.dumps([{"text": t, "block": b} for t, b in cases])
    code, out = run_ps(
        any_shell(),
        f"$cases = {ps_string(data)} | ConvertFrom-Json\n"
        "$out = @(foreach ($c in $cases) { Update-Block ([string]$c.text) $c.block })\n"
        "Write-Host ('RESULT:' + [Convert]::ToBase64String([Text.Encoding]::UTF8"
        ".GetBytes((ConvertTo-Json -InputObject $out -Compress))))",
    )
    assert code == 0, out
    line = next(ln for ln in out.splitlines() if ln.startswith("RESULT:"))
    result = json.loads(base64.b64decode(line.removeprefix("RESULT:")))
    return [result] if isinstance(result, str) else result


def test_update_block():
    block = installed_block()
    other = block.replace("C:\\Python\\python.exe", "python")
    assert other != block
    original = "Set-Alias ll Get-ChildItem\n"
    around = "# before\n" + "\n" + block + "# after\n"
    middle = "# a\n\n" + block + "# b\n"
    broken = "# x\n" + BEGIN_MARK + "\n"
    cases: list[tuple[tuple[str, str | None], str]] = [
        # 空・既存の内容のあと・末尾に改行が無いプロファイル
        (("", block), block),
        ((original, block), original + "\n" + block),
        (("x", block), "x\n\n" + block),
        # 何度実行しても同じ。別の内容ならその場で置き換える
        ((around, block), around),
        ((around, other), "# before\n\n" + other + "# after\n"),
        # 取り除くと元に戻る
        ((original + "\n" + block, None), original),
        ((block, None), ""),
        ((middle, None), "# a\n# b\n"),
    ]
    got = update_blocks([c for c, _ in cases] + [(broken, block)])
    for (case, want), result in zip(cases, got):
        assert result == want, case
    # 終わりの印が無い壊れた範囲は、末尾に足す
    assert got[-1].endswith(block)


# ---------------------------------------------------------------------------
# 文字コード
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "encoding"),
    [
        ("\ufeff# 日本語\r\n".encode(), "utf-8-sig"),
        ("# 日本語\r\n".encode("utf-16-le"), "utf-16le"),
        ("# 日本語\r\n".encode("cp932"), "cp932"),
        (b"# ascii\n", "utf-8"),
    ],
)
def test_read_profile_detects_encoding(tmp_path: Path, raw: bytes, encoding: str):
    if encoding == "utf-16le":
        raw = b"\xff\xfe" + raw
    p = tmp_path / "profile.ps1"
    p.write_bytes(raw)
    got = ps_result(
        any_shell(),
        "$i.Encoding + '|' + $i.Text.Contains([string][char]13)",
        setup=f"$i = Read-ProfileText {ps_quote(str(p))}",
    )
    assert got == f"{encoding}|False"


def test_install_keeps_encoding_and_newlines(tmp_path: Path):
    p = tmp_path / "profile.ps1"
    p.write_bytes("# 日本語\r\n".encode("cp932"))
    code, out = install("-Python", sys.executable, "-ProfilePath", str(p))
    assert code == 0, out
    data = p.read_bytes()
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    text = data.decode("cp932")
    assert text.startswith("# 日本語\r\n\r\n" + BEGIN_MARK)


def test_utf8_without_bom_gets_bom(tmp_path: Path):
    """Windows PowerShell 5.1 は BOM の無いファイルを ANSI として読むので BOM を付ける"""
    p = tmp_path / "profile.ps1"
    p.write_bytes(b"# ascii\n")
    code, out = install("-Python", sys.executable, "-ProfilePath", str(p))
    assert code == 0, out
    data = p.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf# ascii\n\n" + BEGIN_MARK.encode())


def test_utf16_is_kept(tmp_path: Path):
    p = tmp_path / "profile.ps1"
    p.write_bytes(b"\xff\xfe" + "# 日本語\r\n".encode("utf-16-le"))
    code, out = install("-Python", sys.executable, "-ProfilePath", str(p))
    assert code == 0, out
    data = p.read_bytes()
    assert data.startswith(b"\xff\xfe")
    assert BEGIN_MARK in data[2:].decode("utf-16-le")


def test_cp932_falls_back_to_utf8_for_unencodable(tmp_path: Path):
    p = tmp_path / "profile.ps1"
    code, out = run_ps(
        any_shell(),
        f"Write-ProfileText {ps_quote(str(p))} "
        "('# ' + [char]::ConvertFromUtf32(0x1F389) + \"`n\") 'cp932' \"`n\"",
    )
    assert code == 0, out
    assert p.read_bytes() == "\ufeff# \U0001f389\n".encode()


def test_new_profile_is_utf8_with_bom(tmp_path: Path):
    p = tmp_path / "sub" / "profile.ps1"
    code, out = install("-Python", sys.executable, "-ProfilePath", str(p))
    assert code == 0, out
    assert p.read_bytes().startswith(b"\xef\xbb\xbf" + BEGIN_MARK.encode())


# ---------------------------------------------------------------------------
# 実行 (登録・解除・表示)
# ---------------------------------------------------------------------------


@each_shell
def test_install_and_uninstall(shell: str, tmp_path: Path):
    need(shell)
    p = tmp_path / "profile.ps1"
    original = "\ufeffSet-Alias ll Get-ChildItem\n".encode()
    p.write_bytes(original)
    args = ("-NoPathChange", "-Python", sys.executable, "-ProfilePath", str(p))

    code, out = run_install(shell, *args)
    assert code == 0, out
    assert f"[(指定)] {p}: 登録しました" in out
    assert "ctx" in out and "PowerShell を開き直すと使えます" in out
    text = p.read_text(encoding="utf-8-sig")
    assert text.count(BEGIN_MARK) == 1
    assert f"function ctx {{ & '{sys.executable}' '{KIT / 'ctx.py'}' @args }}" in text

    code, out = run_install(shell, *args)
    assert code == 0, out
    assert "変更なし" in out

    # 外すときは Python が要らない
    code, out = run_install(shell, "-Uninstall", "-ProfilePath", str(p))
    assert code == 0, out
    assert "外しました" in out
    assert p.read_bytes() == original


def test_print_only(tmp_path: Path):
    p = tmp_path / "profile.ps1"
    code, out = install("-Print", "-Python", sys.executable, "-ProfilePath", str(p))
    assert code == 0, out
    assert out.startswith(BEGIN_MARK)
    assert "function ctx {" in out
    assert not p.exists()


# 本物の PowerShell に聞く代わりに使う関数 (プロファイルの場所と実行ポリシー)
FAKE_POWERSHELL = """
function Add-PythonToPath { }
function Test-ShellAvailable($Exe) { $true }
$global:calls = @()
function Invoke-PowerShellQuery($Exe, $Command) {
    $global:calls += "$Exe|$Command"
    if ($Command -eq '$PROFILE.CurrentUserAllHosts') {
        if ($Exe -eq 'powershell') { return (Join-Path $TMP 'WindowsPowerShell/profile.ps1') }
        return (Join-Path $TMP 'PowerShell/profile.ps1')
    }
    if ($Command -eq 'Get-ExecutionPolicy') {
        if ($Exe -eq 'powershell') { return 'Restricted' }
        return 'RemoteSigned'
    }
    return $null
}
"""


def run_with_fake_powershell(tmp_path: Path, *args: str) -> tuple[int, str]:
    code, out = run_ps(
        any_shell(),
        f"$TMP = {ps_quote(str(tmp_path))}\n"
        + FAKE_POWERSHELL
        + f"$code = Invoke-Install -NoVSCode -Python {ps_quote(sys.executable)} {' '.join(args)}\n"
        '$global:calls | ForEach-Object { Write-Host "CALL:$_" }\n'
        "exit $code",
    )
    return code, out


def test_installs_into_both_powershells_and_warns_policy(tmp_path: Path):
    code, out = run_with_fake_powershell(tmp_path)
    assert code == 0, out
    for sub in ("WindowsPowerShell", "PowerShell"):
        assert BEGIN_MARK in (tmp_path / sub / "profile.ps1").read_text(
            encoding="utf-8-sig"
        )
    assert "注意 [powershell]: 実行ポリシーが Restricted" in out
    assert "Set-ExecutionPolicy -Scope CurrentUser" in out
    assert "注意 [pwsh]" not in out
    # 頼まれなければ実行ポリシーは変えない
    assert "Set-ExecutionPolicy" not in "".join(
        ln for ln in out.splitlines() if ln.startswith("CALL:")
    )


def test_set_execution_policy_only_when_asked(tmp_path: Path):
    code, out = run_with_fake_powershell(tmp_path, "-SetExecutionPolicy")
    assert code == 0, out
    calls = [ln for ln in out.splitlines() if "Set-ExecutionPolicy" in ln]
    assert calls == [
        "CALL:powershell|Set-ExecutionPolicy -Scope CurrentUser "
        "-ExecutionPolicy RemoteSigned -Force"
    ]
    assert "RemoteSigned (現在のユーザー) にしました" in out


def test_no_powershell():
    code, out = run_ps(
        any_shell(),
        "function Test-ShellAvailable($Exe) { $false }\n"
        f"exit (Invoke-Install -NoPathChange -NoVSCode -Python {ps_quote(sys.executable)})",
    )
    assert code == 1
    assert "PowerShell (powershell / pwsh) が見つかりません" in out


def test_same_profile_is_written_once():
    """powershell と pwsh が同じプロファイルを指す環境 (macOS の CI など) では 1 回だけ"""
    got = ps_result(
        any_shell(),
        "(Find-Profiles | ForEach-Object { $_.Shell + '=' + $_.Path }) -join ';'",
        setup="function Test-ShellAvailable($Exe) { $true }\n"
        "function Invoke-PowerShellQuery($Exe, $Command) { '/home/u/profile.ps1' }",
    )
    assert got == "powershell=/home/u/profile.ps1"


# ---------------------------------------------------------------------------
# 実際の PowerShell で
# ---------------------------------------------------------------------------


@each_shell
def test_ctx_function_works_in_powershell(shell: str, tmp_path: Path):
    need(shell)
    profile = tmp_path / "profile.ps1"
    register(shell, profile)
    project = tmp_path / "proj"
    project.mkdir()
    (project / "a.py").write_text("print('hi')\n", encoding="utf-8")
    command = (
        f". {ps_quote(str(profile))}; "
        f"Set-Location {ps_quote(str(project))}; "
        "ctx --stdout --no-git --no-prompt --no-skills"
    )
    r = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
    )
    out = r.stdout.decode("utf-8", errors="replace")
    assert r.returncode == 0, out + r.stderr.decode("utf-8", errors="replace")
    assert "### a.py" in out
    assert "print('hi')" in out


@each_shell
def test_find_profiles_with_real_powershell(shell: str):
    need(shell)
    r = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$PROFILE.CurrentUserAllHosts",
        ],
        capture_output=True,
    )
    expected = r.stdout.decode("utf-8").strip()
    got = ps_result(shell, "(Find-Profiles | ForEach-Object { $_.Path }) -join '|'")
    # powershell と pwsh が同じプロファイルなら 1 つにまとまるので、名前ではなくパスで確認する
    paths = got.split("|")
    assert expected in paths, (expected, paths)
    assert len(paths) == len(set(paths))


# ---------------------------------------------------------------------------
# 同じ名前の古い定義の警告
# ---------------------------------------------------------------------------


def test_find_conflicts_in_sibling_profiles(tmp_path: Path):
    block = installed_block()
    profile = tmp_path / "profile.ps1"
    profile.write_text(
        "function ctx-old { }\n" + block + "Set-Alias -Name 'Reset' Foo\n",
        encoding="utf-8-sig",
    )
    host = tmp_path / "Microsoft.PowerShell_profile.ps1"
    host.write_text(
        "# function ctx { } (コメント)\n"
        "function ctx { python C:\\old\\ctx.py @args }\n"
        "function global:addcommit{ git add -A }\n"
        "function ctxx { }\n",
        encoding="cp932",
    )
    (tmp_path / "other.ps1").write_text("function ctx { }\n", encoding="utf-8")

    got = ps_result(
        any_shell(),
        f"(Find-Conflicts {ps_quote(str(profile))} @($Functions | ForEach-Object "
        "{ $_.Name }) | ForEach-Object { (Split-Path -Leaf $_.Path) + ',' + "
        "$_.LineNo + ',' + $_.Name + ',' + $_.Alias }) -join ';'",
    )
    end = len(block.splitlines()) + 2
    assert got.split(";") == [
        f"profile.ps1,{end},reset,True",
        "Microsoft.PowerShell_profile.ps1,2,ctx,False",
        "Microsoft.PowerShell_profile.ps1,3,addcommit,False",
    ]


def test_install_warns_about_conflicts(tmp_path: Path):
    p = tmp_path / "profile.ps1"
    old = tmp_path / "Microsoft.VSCode_profile.ps1"
    old.write_text("function ctx { python C:\\old\\ctx.py @args }\n", encoding="utf-8")

    code, out = install("-Python", sys.executable, "-ProfilePath", str(p))
    assert code == 0, out
    assert "同じ名前の古い定義が残っています" in out
    assert f"{old}:1: ctx (関数)" in out

    old.unlink()
    code, out = install("-Python", sys.executable, "-ProfilePath", str(p))
    assert "古い定義" not in out


# ---------------------------------------------------------------------------
# VS Code
# ---------------------------------------------------------------------------

# VS Code の用意を、本物のダウンロードやレジストリの代わりに記録だけする関数で試す
FAKE_VSCODE = """
$OnWindows = $true
function Add-PythonToPath { }
$global:log = @()
$global:found = @(%s)
function Find-VSCode {
    $r = $global:found[0]
    if ($global:found.Count -gt 1) { $global:found = @($global:found[1..($global:found.Count - 1)]) }
    return $r
}
function Install-VSCode { $global:log += 'install'; %s }
function Add-VSCodeContextMenu($CodeExe) { $global:log += "menu:$CodeExe"; @('フォルダ') }
function Add-VSCodeTaskbarPin($CodeExe) { $global:log += "pin:$CodeExe"; '%s' }
"""


def run_with_fake_vscode(
    tmp_path: Path, found: str, install: str = "", *args: str, pin: str = "added"
) -> tuple[int, str, list[str]]:
    code, out = run_ps(
        any_shell(),
        FAKE_VSCODE
        % (found, install, pin)
        + f"$code = Invoke-Install -Python {ps_quote(sys.executable)} "
        f"-ProfilePath {ps_quote(str(tmp_path / 'profile.ps1'))} {' '.join(args)}\n"
        '$global:log | ForEach-Object { Write-Host "LOG:$_" }\n'
        "exit $code",
    )
    log = [ln.removeprefix("LOG:") for ln in out.splitlines() if ln.startswith("LOG:")]
    return code, out, log


def test_installs_vscode_when_missing(tmp_path: Path):
    code, out, log = run_with_fake_vscode(tmp_path, "$null, 'C:\\VS\\Code.exe'")
    assert code == 0, out
    assert log == ["install", "menu:C:\\VS\\Code.exe", "pin:C:\\VS\\Code.exe"]
    assert "VS Code を入れました" in out
    assert "タスクバーにピン留めしました" in out
    assert "右クリックに「Code で開く」を足しました (フォルダ)" in out
    assert (tmp_path / "profile.ps1").exists()


def test_existing_vscode_only_gets_context_menu(tmp_path: Path):
    code, out, log = run_with_fake_vscode(tmp_path, "'C:\\VS\\Code.exe'", pin="pinned")
    assert code == 0, out
    assert log == ["menu:C:\\VS\\Code.exe", "pin:C:\\VS\\Code.exe"]
    # 既にピン留めされていれば何も言わない
    assert "ピン留め" not in out


def test_taskbar_pin_failure_shows_how_to_pin(tmp_path: Path):
    code, out, log = run_with_fake_vscode(tmp_path, "'C:\\VS\\Code.exe'", pin="failed")
    assert code == 0, out
    assert "タスクバーにピン留めできませんでした" in out
    assert "「タスクバーにピン留めする」を選んでください" in out


def test_new_install_adds_desktop_shortcut():
    """新しく入れるときだけ、インストーラーの設定でデスクトップにショートカットを作る"""
    text = SCRIPT.read_text(encoding="utf-8-sig")
    tasks = next(ln for ln in text.splitlines() if "/MERGETASKS=" in ln)
    assert "desktopicon" in tasks and "!runcode" in tasks


@pytest.mark.skipif(sys.platform != "win32", reason="ショートカットは Windows だけ")
def test_taskbar_pinned_check(tmp_path: Path):
    exe = make_code(tmp_path / "VS Code")
    folder = tmp_path / "TaskBar"
    folder.mkdir()
    lnk = folder / "Visual Studio Code.lnk"
    code, out = run_ps(
        any_shell(),
        f"$f = {ps_quote(str(folder))}; $e = {ps_quote(str(exe))}\n"
        "Write-Host ('BEFORE:' + (Test-TaskbarPinned $e $f))\n"
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({ps_quote(str(lnk))})\n"
        "$s.TargetPath = $e; $s.Save()\n"
        "Write-Host ('AFTER:' + (Test-TaskbarPinned $e $f))\n"
        "Write-Host ('OTHER:' + (Test-TaskbarPinned 'C:\\other\\Code.exe' $f))",
    )
    assert code == 0, out
    assert "BEFORE:False" in out
    assert "AFTER:True" in out
    assert "OTHER:False" in out


def test_no_vscode_option(tmp_path: Path):
    code, out, log = run_with_fake_vscode(tmp_path, "$null", "", "-NoVSCode")
    assert code == 0, out
    assert log == []
    assert "VS Code:" not in out and "VS Code を" not in out


def test_vscode_failure_does_not_stop_install(tmp_path: Path):
    code, out, log = run_with_fake_vscode(
        tmp_path, "$null", "throw 'ネットワークにつながりません'"
    )
    assert code == 0, out
    assert "VS Code を用意できませんでした: ネットワークにつながりません" in out
    assert "登録しました" in out


def find_vscode(tmp_path: Path, entries: str) -> str:
    """アンインストール情報を entries (PowerShell の式) に差し替えて Find-VSCode を呼ぶ"""
    return ps_result(
        any_shell(),
        "[string](Find-VSCode)",
        setup=f"$env:LOCALAPPDATA = {ps_quote(str(tmp_path))}\n"
        f"function Get-VSCodeUninstallEntries {{ {entries} }}",
    )


def entry(name: str, location: str = "", icon: str = "") -> str:
    return (
        f"[pscustomobject]@{{ DisplayName = {ps_quote(name)}; "
        f"InstallLocation = {ps_quote(location)}; DisplayIcon = {ps_quote(icon)} }}"
    )


def make_code(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "Code.exe"
    exe.write_bytes(b"")
    return exe


def test_vscode_leftover_folder_is_not_installed(tmp_path: Path):
    """アンインストールしたあとに残ったフォルダ (Code.exe を含む) は、入っているとみなさない"""
    make_code(tmp_path / "Programs" / "Microsoft VS Code")
    assert find_vscode(tmp_path, "@()") == ""


def test_vscode_found_from_uninstall_entry(tmp_path: Path):
    exe = make_code(tmp_path / "VS Code")
    location = str(exe.parent) + os.sep
    got = find_vscode(
        tmp_path, entry("Microsoft Visual Studio Code (User)", location=location)
    )
    assert got == str(exe)
    # InstallLocation が無くても DisplayIcon からたどる
    got = find_vscode(
        tmp_path, entry("Microsoft Visual Studio Code", icon=f'"{exe}",0')
    )
    assert got == str(exe)


def test_vscode_entry_without_exe_or_insiders_is_ignored(tmp_path: Path):
    missing = str(tmp_path / "gone") + os.sep
    exe = make_code(tmp_path / "insiders")
    entries = ", ".join(
        [
            entry("Microsoft Visual Studio Code (User)", location=missing),
            entry(
                "Microsoft Visual Studio Code - Insiders (User)",
                location=str(exe.parent),
            ),
        ]
    )
    assert find_vscode(tmp_path, f"@({entries})") == ""


def test_get_command_exe():
    got = ps_result(
        any_shell(),
        '@(Get-CommandExe \'"C:\\VS Code\\Code.exe" "%1"\'; '
        "Get-CommandExe '\"C:\\VS\\Code.exe\",0'; "
        "Get-CommandExe 'C:\\VS\\Code.exe,0') -join '|'",
    )
    assert got == "C:\\VS Code\\Code.exe|C:\\VS\\Code.exe|C:\\VS\\Code.exe"


@pytest.mark.skipif(sys.platform != "win32", reason="レジストリは Windows だけ")
def test_vscode_context_menu_rewrites_stale_entries(tmp_path: Path):
    """アンインストールのあとに残った、無い Code.exe を指す右クリックの項目は書き直す"""
    exe = make_code(tmp_path / "VS Code")
    base = "Software\\llm-assist-kit-test2\\Classes"
    commands = {
        "*\\shell\\VSCode": f'"{exe}" "%1"',  # ある Code.exe を指す: そのまま
        "Directory\\shell\\VSCode": '"C:\\gone\\Code.exe" "%V"',  # 無い: 書き直す
    }  # フォルダの中の空いている所: 項目が無い: 足す
    table = "; ".join(f"{ps_quote(k)} = {ps_quote(v)}" for k, v in commands.items())
    code, out = run_ps(
        any_shell(),
        f"$commands = @{{ {table} }}\n"
        "function Get-ContextMenuCommand($Key) { $commands[$Key] }\n"
        "try {\n"
        f"$added = Add-VSCodeContextMenu {ps_quote(str(exe))} {ps_quote(base)}\n"
        "Write-Host ('ADDED:' + ($added -join ','))\n"
        "} finally {\n"
        "  Remove-Item -LiteralPath 'HKCU:\\Software\\llm-assist-kit-test2' "
        "-Recurse -Force -ErrorAction SilentlyContinue\n"
        "}",
    )
    assert code == 0, out
    assert "ADDED:フォルダ,フォルダの中の空いている所" in out


@pytest.mark.skipif(sys.platform != "win32", reason="レジストリは Windows だけ")
def test_vscode_context_menu_registry():
    base = "Software\\llm-assist-kit-test\\Classes"
    code, out = run_ps(
        any_shell(),
        "try {\n"
        "$added = Add-VSCodeContextMenu 'C:\\VS Code\\Code.exe' "
        f"{ps_quote(base)} -Force\n"
        "Write-Host ('ADDED:' + ($added -join ','))\n"
        "foreach ($k in @('*\\shell\\VSCode', 'Directory\\shell\\VSCode', "
        "'Directory\\Background\\shell\\VSCode')) {\n"
        f"  $key = 'HKCU:\\' + {ps_quote(base)} + '\\' + $k\n"
        "  $label = (Get-Item -LiteralPath $key).GetValue('')\n"
        "  $command = (Get-Item -LiteralPath ($key + '\\command')).GetValue('')\n"
        "  Write-Host ('KEY:' + $k + '|' + $label + '|' + $command)\n"
        "}\n"
        "} finally {\n"
        "  Remove-Item -LiteralPath 'HKCU:\\Software\\llm-assist-kit-test' "
        "-Recurse -Force -ErrorAction SilentlyContinue\n"
        "}",
    )
    assert code == 0, out
    assert "ADDED:ファイル,フォルダ,フォルダの中の空いている所" in out
    keys = [ln.removeprefix("KEY:") for ln in out.splitlines() if ln.startswith("KEY:")]
    exe = '"C:\\VS Code\\Code.exe"'
    assert keys == [
        f'*\\shell\\VSCode|Code で開く|{exe} "%1"',
        f'Directory\\shell\\VSCode|Code で開く|{exe} "%V"',
        f'Directory\\Background\\shell\\VSCode|Code で開く|{exe} "%V"',
    ]


# ---------------------------------------------------------------------------
# Python を探す
# ---------------------------------------------------------------------------


@each_shell
def test_finds_python_on_path(shell: str, tmp_path: Path):
    need(shell)
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [str(Path(sys.executable).parent), env.get("PATH", "")]
    )
    code, out = run_install(shell, "-Print", env=env)
    assert code == 0, out
    assert BEGIN_MARK in out


def test_rejects_unusable_python(tmp_path: Path):
    code, out = install("-Print", "-Python", str(tmp_path / "nope.exe"))
    assert code == 1
    assert "として実行できません" in out


@each_shell
def test_no_python_without_install(shell: str, tmp_path: Path):
    """Python が見つからず、入れないように指定したときはエラーで終わる"""
    need(shell)
    which = shutil.which(shell)
    assert which
    # /usr/bin/pwsh などはリンクで、そのフォルダには python もあるので、本体のフォルダを使う
    exe = os.path.realpath(which)
    folder = Path(exe).parent
    names = ("py", "py.exe", "python", "python.exe", "python3")
    if any((folder / n).exists() for n in names):
        pytest.skip("PowerShell と同じフォルダに Python がある")
    env = dict(os.environ)
    # PowerShell 自身のフォルダだけを残し、Python を探す場所を空のフォルダにする
    env["PATH"] = str(folder)
    env["LOCALAPPDATA"] = str(tmp_path)
    env["PROGRAMFILES"] = str(tmp_path)
    # 万一 Python が見つかっても、本当のプロファイルや PATH は変えない
    profile = tmp_path / "profile.ps1"
    code, out = run_install(
        exe, "-NoInstallPython", "-NoPathChange", "-ProfilePath", str(profile), env=env
    )
    assert code == 1, out
    assert "が見つかりません" in out
    assert not profile.exists()
