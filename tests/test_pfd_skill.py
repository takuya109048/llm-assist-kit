"""pfd スキル (skills/pfd/run.py・pfd.zip・commands/pfd.py) のテスト"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest
from ps_install import any_shell, functions, ps_quote, run_ps

KIT = Path(__file__).resolve().parent.parent
SKILL = KIT / "skills" / "pfd"
COMMAND = KIT / "commands" / "pfd.py"


def load_run() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pfd_skill_run", SKILL / "run.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


run_mod = load_run()


def fake_pfd_zip(path: Path, key: str, data: bytes = b"fake pfd") -> Path:
    exe = "pfd.exe" if sys.platform == "win32" else "pfd"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{key}/{exe}", data)
    return path


def test_pfd_zip_contains_windows_binary():
    with zipfile.ZipFile(SKILL / "pfd.zip") as zf:
        names = set(zf.namelist())
        assert "windows-x86_64/pfd.exe" in names
        assert "LICENSE" in names
        assert "BUILD_INFO.txt" in names
        assert "THIRD_PARTY_LICENSES.txt" in names
        assert zf.read("windows-x86_64/pfd.exe").startswith(b"MZ")


def test_zip_binary_extracts_and_caches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    key = run_mod.platform_key()
    zip_path = fake_pfd_zip(tmp_path / "pfd.zip", key, b"binary-v1")
    cache = tmp_path / ".bin"
    monkeypatch.setattr(run_mod, "ZIP_PATH", zip_path)
    monkeypatch.setattr(run_mod, "CACHE_DIR", cache)

    extracted = run_mod.zip_binary()
    assert extracted is not None
    assert extracted.is_file()
    assert extracted.read_bytes() == b"binary-v1"
    if sys.platform != "win32":
        assert extracted.stat().st_mode & stat.S_IXUSR
    assert run_mod.zip_binary() == extracted

    # zip を差し替えると別のキャッシュフォルダになる
    fake_pfd_zip(zip_path, key, b"binary-v2")
    extracted2 = run_mod.zip_binary()
    assert extracted2 is not None
    assert extracted2 != extracted
    assert extracted2.read_bytes() == b"binary-v2"


def test_zip_binary_returns_none_when_missing_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    zip_path = fake_pfd_zip(tmp_path / "pfd.zip", "other-arch")
    monkeypatch.setattr(run_mod, "ZIP_PATH", zip_path)
    monkeypatch.setattr(run_mod, "CACHE_DIR", tmp_path / ".bin")
    assert run_mod.zip_binary() is None


def test_pfd_command_falls_back_to_path_or_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(run_mod, "ZIP_PATH", tmp_path / "missing.zip")
    monkeypatch.setattr(run_mod.shutil, "which", lambda name: "/usr/bin/pfd")
    assert run_mod.pfd_command() == ["/usr/bin/pfd"]

    monkeypatch.setattr(run_mod.shutil, "which", lambda name: None)
    with pytest.raises(FileNotFoundError, match="pfd が見つかりません"):
        run_mod.pfd_command()


def test_output_paths_parses_all_output_flags():
    paths = run_mod.output_paths(
        [
            "spec.json",
            "-o",
            "out/a.svg",
            "--output=nested/b.png",
            "--freeze",
            "state/frozen.json",
            "--snapshot=snap/s.json",
        ]
    )
    assert paths == [
        Path("out/a.svg"),
        Path("nested/b.png"),
        Path("state/frozen.json"),
        Path("snap/s.json"),
    ]


def test_main_creates_output_parent_and_forwards_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    called: list[list[str]] = []

    def fake_run(cmd: list[str]) -> subprocess.CompletedProcess[bytes]:
        called.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(run_mod, "pfd_command", lambda: ["/fake/pfd"])
    monkeypatch.setattr(run_mod.subprocess, "run", fake_run)

    out_svg = tmp_path / "slides" / "assets" / "flow.svg"
    rc = run_mod.main(["spec.json", "--slide", "full", "-o", str(out_svg)])
    assert rc == 0
    assert out_svg.parent.is_dir()
    assert called == [["/fake/pfd", "spec.json", "--slide", "full", "-o", str(out_svg)]]


def test_main_returns_error_when_binary_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setattr(run_mod, "ZIP_PATH", tmp_path / "missing.zip")
    monkeypatch.setattr(run_mod.shutil, "which", lambda name: None)
    rc = run_mod.main(["--list-elements"])
    assert rc == 1
    assert "pfd が見つかりません" in capsys.readouterr().err


def test_registered_in_install():
    f = next(f for f in functions() if f["Name"] == "pfd")
    assert (f["Script"], tuple(f["Arguments"])) == ("commands/pfd.py", ())
    code, out = run_ps(
        any_shell(),
        f"Write-Host (Format-Block @($Functions | Where-Object {{ $_.Name -eq "
        f"{ps_quote('pfd')} }}) 'python' 'C:\\kit')",
    )
    assert code == 0, out
    script = "C:\\kit" + os.sep + "commands" + os.sep + "pfd.py"
    assert f"function pfd {{ & 'python' '{script}' @args }}" in out


def test_command_delegates_to_skill_run(monkeypatch: pytest.MonkeyPatch):
    import pfd as pfd_command  # commands/pfd.py

    seen: list[list[str]] = []
    fake = ModuleType("fake_run")
    setattr(fake, "main", lambda argv: seen.append(argv) or 0)
    monkeypatch.setattr(pfd_command, "load_run", lambda: fake)
    assert pfd_command.main(["spec.json", "-o", "out.svg"]) == 0
    assert seen == [["spec.json", "-o", "out.svg"]]


def test_skill_and_marp_slides_cross_reference():
    pfd_skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "--slide full" in pfd_skill
    assert "--slide half" in pfd_skill
    assert "--list-elements" in pfd_skill
    assert "--describe" in pfd_skill
    assert "revisions" in pfd_skill

    marp_skill = (KIT / "skills" / "marp-slides" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "${SKILLS_DIR}/pfd/run.py" in marp_skill
    assert "--slide full" in marp_skill
    assert "--slide half" in marp_skill


def test_bundled_pfd_binary_runs_on_supported_platform(tmp_path: Path):
    """この OS 用の pfd が zip に入っていれば、実際に SVG を描き出せる"""
    exe = "pfd.exe" if sys.platform == "win32" else "pfd"
    with zipfile.ZipFile(SKILL / "pfd.zip") as zf:
        if f"{run_mod.platform_key()}/{exe}" not in zf.namelist():
            pytest.skip("この OS 用の pfd が zip に入っていない")
    spec = tmp_path / "feed.json"
    spec.write_text(
        json.dumps(
            {
                "elements": [
                    {"id": "TK-1", "type": "vertical_drum", "desc": "原料タンク"},
                    {"id": "P-1", "type": "pump", "desc": "原料ポンプ"},
                ],
                "connections": [{"from": "TK-1.bottom", "to": "P-1.in"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out_svg = tmp_path / "out" / "slide.svg"
    r = subprocess.run(
        [
            sys.executable,
            str(COMMAND),
            str(spec),
            "--slide",
            "full",
            "-o",
            str(out_svg),
        ],
        capture_output=True,
    )
    assert r.returncode == 0, (r.stdout + r.stderr).decode("utf-8", errors="replace")
    svg = out_svg.read_text(encoding="utf-8")
    assert "<svg" in svg and "TK-1" in svg
