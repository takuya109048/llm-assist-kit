"""同梱の pfd (schemdraw-pfd の Rust 版) で JSON 仕様から PFD / P&ID を描く

使い方:
    python run.py spec.json -o out.svg           # SVG (既定は pfd.svg)
    python run.py spec.json -o out.png           # PNG
    python run.py spec.json -o out.pdf           # PDF
    python run.py spec.json -o out.xlsx          # Excel の図形
    python run.py spec.json --slide full -o slides/assets/flow.svg
    python run.py --list-elements
    python run.py --describe valve

実行ファイルは、同じフォルダの pfd.zip から今の OS 用のものを取り出して
.bin/ にキャッシュして使う。zip にこの OS 用が無ければ、PATH 上の `pfd` を探す。
"""

from __future__ import annotations

import io
import platform
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
ZIP_PATH = SKILL_DIR / "pfd.zip"  # tools/build_pfd_zip.py で作る
CACHE_DIR = SKILL_DIR / ".bin"  # zip から取り出した実行ファイルの置き場 (git 管理外)
OUTPUT_OPTIONS = {"-o", "--output", "--freeze", "--snapshot"}


def use_utf8_output() -> None:
    """日本語のパスやメッセージが化けたりエラーにならないように、出力を UTF-8 にする"""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            try:
                stream.reconfigure(encoding="utf-8")
            except ValueError:
                pass


def platform_key() -> str:
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}.get(
        machine, machine
    )
    if sys.platform == "win32":
        return "windows-x86_64"  # ARM 版 Windows も x64 エミュレーションで動く
    if sys.platform == "darwin":
        return f"macos-{arch}"
    return f"linux-{arch}"


def zip_binary() -> Path | None:
    """pfd.zip から今の OS 用の pfd を取り出して、そのパスを返す (無ければ None)

    取り出したものは .bin/<CRC>-<サイズ>/ に置き、2 回目からはそれを使う
    (zip を作り直すと別のフォルダになる)。
    """
    if not ZIP_PATH.is_file():
        return None
    exe = "pfd.exe" if sys.platform == "win32" else "pfd"
    with zipfile.ZipFile(ZIP_PATH) as zf:
        try:
            info = zf.getinfo(f"{platform_key()}/{exe}")
        except KeyError:
            return None
        target = CACHE_DIR / f"{info.CRC:08x}-{info.file_size}" / exe
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(exe + ".tmp")
            tmp.write_bytes(zf.read(info))
            tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            tmp.replace(target)
    return target


def pfd_command() -> list[str]:
    """pfd を起動するコマンド (pfd.zip のバイナリ、PATH の pfd の順)"""
    binary = zip_binary()
    if binary:
        return [str(binary)]
    pfd = shutil.which("pfd")
    if pfd:
        return [pfd]
    raise FileNotFoundError(
        f"pfd が見つかりません。pfd.zip にこの OS ({platform_key()}) 用が"
        "入っておらず、PATH にも `pfd` がありません。"
    )


def output_paths(argv: list[str]) -> list[Path]:
    """引数から出力先 (-o / --output / --freeze / --snapshot) のパスを取り出す"""
    paths: list[Path] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in OUTPUT_OPTIONS:
            if i + 1 < len(argv):
                paths.append(Path(argv[i + 1]))
                i += 2
                continue
        else:
            for opt in OUTPUT_OPTIONS:
                if opt.startswith("--") and arg.startswith(opt + "="):
                    value = arg.split("=", 1)[1]
                    if value:
                        paths.append(Path(value))
                    break
        i += 1
    return paths


def main(argv: list[str] | None = None) -> int:
    use_utf8_output()
    args = sys.argv[1:] if argv is None else argv
    try:
        command = pfd_command()
    except (OSError, zipfile.BadZipFile) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    for path in output_paths(args):
        if path.parent and str(path.parent) != ".":
            path.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.run([*command, *args]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
