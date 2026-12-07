"""git add -A と git commit をまとめて行う (PowerShell の関数 addcommit から使う)

使い方:
    addcommit メッセージ            # git add -A のあと git commit -m "メッセージ"
    addcommit 修正 その2             # 空白で区切った語は 1 つのメッセージにつなげる
    addcommit                       # メッセージを省くと、変更したファイル名から作る
"""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path

import gitsafe  # commands/gitsafe.py (このスクリプトと同じフォルダ)


def use_utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            try:
                stream.reconfigure(encoding="utf-8")
            except ValueError:
                pass


# メッセージを省いたときに名前を並べるファイルの数
MAX_NAMES = 3


def auto_message() -> str:
    """ステージした変更のファイル名から、コミットメッセージを作る

    例: "更新: a.py, b.py"、4 つ以上なら "更新: a.py, b.py, c.py ほか 2 件"
    """
    r = subprocess.run(
        ["git", "-c", "core.quotepath=false", "diff", "--cached", "--name-only"],
        capture_output=True,
    )
    names = r.stdout.decode("utf-8", errors="replace").splitlines()
    if not names:
        return "更新"
    shown = ", ".join(names[:MAX_NAMES])
    rest = len(names) - MAX_NAMES
    return f"更新: {shown}" + (f" ほか {rest} 件" if rest > 0 else "")


def main(argv: list[str]) -> int:
    use_utf8_output()
    message = " ".join(argv).strip()
    if message in ("-h", "--help"):
        print("使い方: addcommit [コミットメッセージ]")
        print("  git add -A のあと、そのメッセージで git commit します。")
        print("  メッセージを省くと、変更したファイル名からメッセージを作ります。")
        return 0
    if not shutil.which("git"):
        print("エラー: git が見つかりません")
        return 1
    code, err = gitsafe.rev_parse(Path.cwd())
    if code != 0:
        print(gitsafe.HINT if gitsafe.is_dubious(err) else err.rstrip())
        return code
    code = subprocess.run(["git", "add", "-A"]).returncode
    if code != 0:
        return code
    if not message:
        message = auto_message()
    return subprocess.run(["git", "commit", "-m", message]).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
