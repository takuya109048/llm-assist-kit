"""schemdraw-pfd (pfd) を GitHub Releases から取得して skills/pfd/pfd.zip を作る

使い方 (git と Rust の cargo / rustc が必要。標準ライブラリのみ):
    python tools/build_pfd_zip.py                     # 最新のリリース、Windows 用のみ
    python tools/build_pfd_zip.py --version v0.5.0    # リリースを指定
    python tools/build_pfd_zip.py --targets windows-x86_64,linux-x86_64
    python tools/build_pfd_zip.py --licenses-only     # ライセンス文だけ作り直す

取得元は takuya109048/schemdraw-pfd の GitHub Releases のバイナリ
(pfd-<版>-x86_64-pc-windows-msvc.zip など)。GitHub が公開している SHA-256 と照合してから使う。
zip の中身は `<対象>/pfd(.exe)`、LICENSE (schemdraw-pfd)、THIRD_PARTY_LICENSES.txt、
BUILD_INFO.txt。
THIRD_PARTY_LICENSES.txt には、同じタグの Cargo.lock から cargo tree (通常の依存。
ビルド用・開発用・proc-macro を除く) でたどったクレートと、Rust 標準ライブラリの
ライセンス文を集める。--licenses-only は、実行ファイルはそのままにして、
BUILD_INFO.txt の版で THIRD_PARTY_LICENSES.txt だけ作り直す。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import third_party
from third_party import Component

KIT = Path(__file__).resolve().parent.parent
ZIP_PATH = KIT / "skills" / "pfd" / "pfd.zip"
REPO = "takuya109048/schemdraw-pfd"
API = f"https://api.github.com/repos/{REPO}"
PACKAGE = "schemdraw-pfd"
# 対象 → (Rust のターゲットトリプル, リリース資産の拡張子, 中の実行ファイル名)
TARGETS = {
    "windows-x86_64": ("x86_64-pc-windows-msvc", "zip", "pfd.exe"),
    "linux-x86_64": ("x86_64-unknown-linux-gnu", "tar.gz", "pfd"),
    "macos-aarch64": ("aarch64-apple-darwin", "tar.gz", "pfd"),
}
DEFAULT_TARGETS = ["windows-x86_64"]
CLONE_DIR = KIT / ".build" / "schemdraw-pfd"
USER_AGENT = "llm-assist-kit-build-pfd-zip"


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None) -> str:
    print("+", " ".join(cmd), flush=True)
    r = subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True, env=env
    )
    return r.stdout.strip()


def fetch(url: str, accept: str = "application/octet-stream") -> bytes:
    print(f"取得: {url}", flush=True)
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith(("https://api.github.com/", "https://github.com/")):
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=300) as res:
        return res.read()


def release_info(version: str | None) -> dict:
    path = f"/releases/tags/{version}" if version else "/releases/latest"
    try:
        return json.loads(fetch(API + path, "application/vnd.github+json"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403) and shutil.which("gh"):
            out = run(["gh", "api", f"repos/{REPO}{path}"])
            return json.loads(out)
        raise


def find_asset(release: dict, triple: str, ext: str) -> dict:
    name = f"pfd-{release['tag_name']}-{triple}.{ext}"
    for asset in release["assets"]:
        if asset["name"] == name:
            return asset
    raise SystemExit(f"リリース {release['tag_name']} に {name} がありません")


def download_asset(tag: str, asset: dict) -> bytes:
    try:
        return fetch(asset["browser_download_url"])
    except urllib.error.HTTPError as e:
        if e.code in (401, 403) and shutil.which("gh"):
            with tempfile.TemporaryDirectory() as tmp:
                run(
                    [
                        "gh",
                        "release",
                        "download",
                        tag,
                        "--repo",
                        REPO,
                        "--pattern",
                        asset["name"],
                        "-D",
                        tmp,
                    ]
                )
                return (Path(tmp) / asset["name"]).read_bytes()
        raise


def verify(data: bytes, asset: dict) -> str:
    """GitHub が公開している digest (sha256:...) と照合し、SHA-256 を返す"""
    actual = hashlib.sha256(data).hexdigest()
    digest = asset.get("digest") or ""
    if not digest.startswith("sha256:"):
        raise SystemExit(f"{asset['name']} の SHA-256 が公開されていません")
    if digest.removeprefix("sha256:") != actual:
        raise SystemExit(f"{asset['name']} の SHA-256 が一致しません")
    return actual


def extract_binary(archive: bytes, asset_name: str, exe: str) -> bytes:
    """リリースの資産 (zip / tar.gz) から実行ファイルを取り出す"""
    if asset_name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            for name in zf.namelist():
                if Path(name).name == exe:
                    return zf.read(name)
    else:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tf:
            for member in tf.getmembers():
                if member.isfile() and Path(member.name).name == exe:
                    f = tf.extractfile(member)
                    if f:
                        return f.read()
    raise SystemExit(f"{asset_name} の中に {exe} がありません")


def rustc_commit(binary: bytes) -> str | None:
    """実行ファイルに埋め込まれた rustc のコミットハッシュ (40 桁) を読む"""
    found = set(re.findall(rb"rustc[/\\]([0-9a-f]{40})", binary))
    if len(found) == 1:
        return found.pop().decode()
    return None


def clone_source(tag: str, directory: Path = CLONE_DIR) -> Path:
    if directory.exists():
        run(["git", "fetch", "--depth", "1", "origin", "tag", tag], cwd=directory)
        run(["git", "checkout", "--detach", tag], cwd=directory)
    else:
        directory.parent.mkdir(parents=True, exist_ok=True)
        run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                tag,
                f"https://github.com/{REPO}",
                str(directory),
            ]
        )
    return directory


def crate_ids(rust_dir: Path, triple: str, env: dict | None) -> set[tuple[str, str]]:
    """対象の実行ファイルに組み込まれる外部のクレート (名前, 版) を返す

    cargo tree で、通常の依存だけ (ビルド用・開発用・proc-macro を除く) をたどる。
    ワークスペース内 (schemdraw-pfd 自身) は除く。
    """
    out = run(
        [
            "cargo",
            "tree",
            "-q",
            "-p",
            PACKAGE,
            "-e",
            "normal,no-proc-macro",
            "--target",
            triple,
            "--prefix",
            "none",
            "--format",
            "{p}",
        ],
        cwd=rust_dir,
        env=env,
    )
    ids = set()
    for line in out.splitlines():
        m = re.match(r"^(\S+) v(\S+)(?: \((.*?)\))?(?: \(\*\))?$", line.strip())
        if not m:
            continue
        name, version, source = m.groups()
        if source and source.startswith("/"):
            continue  # パス指定のローカルクレート (schemdraw-pfd 自身)
        ids.add((name, version))
    return ids


def crate_components(
    rust_dir: Path, targets: list[str], env: dict | None
) -> list[Component]:
    meta = json.loads(
        run(["cargo", "metadata", "--format-version", "1"], cwd=rust_dir, env=env)
    )
    packages = {
        (p["name"], p["version"]): p for p in meta["packages"] if p.get("source")
    }
    ids: set[tuple[str, str]] = set()
    for key in targets:
        triple = TARGETS[key][0]
        ids |= crate_ids(rust_dir, triple, env)
    components = []
    for key in sorted(ids):
        p = packages.get(key)
        if p is None:
            sys.exit(f"cargo metadata にクレートがありません: {key[0]} {key[1]}")
        directory = Path(p["manifest_path"]).parent
        files = third_party.license_files(directory)
        extra = p.get("license_file")
        if extra and (directory / extra).is_file() and extra not in dict(files):
            files.append((extra, third_party.decode((directory / extra).read_bytes())))
        source = p.get("repository") or f"https://crates.io/crates/{p['name']}"
        components.append(
            Component(
                p["name"],
                p["version"],
                p.get("license") or "(記載なし)",
                source,
                [] if files else p.get("authors", []),
                files,
            )
        )
    return components


def html_text(path: Path) -> str:
    text = re.sub(r"<[^>]+>", "", path.read_text(encoding="utf-8"))
    text = html.unescape(text)
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def toolchain_components(env: dict | None) -> list[Component]:
    """Rust 標準ライブラリの著作権表示・ライセンス文"""
    rustc = run(["rustc", "--version"], env=env)
    sysroot = Path(run(["rustc", "--print", "sysroot"], env=env))
    library = sysroot / "share" / "doc" / "rust" / "COPYRIGHT-library.html"
    if not library.is_file():
        sys.exit(f"Rust 標準ライブラリの著作権表示がありません: {library}")
    version = rustc.split()[1]
    return [
        Component(
            "Rust standard library",
            version,
            "Apache-2.0 OR MIT",
            "https://github.com/rust-lang/rust",
            files=[("COPYRIGHT-library", html_text(library))],
        )
    ]


def cargo_dir(source_dir: Path) -> Path:
    """Cargo.toml のあるディレクトリ (v0.4.0 以降はルート、それ以前は rust/)"""
    if (source_dir / "Cargo.toml").is_file():
        return source_dir
    return source_dir / "rust"


def third_party_licenses(
    tag: str, targets: list[str], source_dir: Path, env: dict | None = None
) -> str:
    rust_dir = cargo_dir(source_dir)
    lock_rel = (rust_dir / "Cargo.lock").relative_to(source_dir).as_posix()
    has_license = (source_dir / "LICENSE").is_file()
    own_license = (
        "schemdraw-pfd 自身のライセンスは同じ zip の LICENSE にあります。\n"
        if has_license
        else ""
    )
    preface = (
        f"schemdraw-pfd ({tag}) の実行ファイル ({', '.join(targets)}) に組み込まれている、"
        "schemdraw-pfd 以外の部品のライセンス文です。\n"
        f"{own_license}"
        f"同じタグ ({tag}) の {lock_rel} から cargo tree で求めたクレートと、"
        "Rust 標準ライブラリのライセンス文を載せています。"
    )
    components = crate_components(rust_dir, targets, env) + toolchain_components(env)
    return third_party.render(
        "pfd (schemdraw-pfd) に組み込まれた他のソフトのライセンス",
        components,
        preface,
    )


def licenses_only(zip_path: Path) -> int:
    """実行ファイルはそのままにして、THIRD_PARTY_LICENSES.txt だけ作り直す"""
    info = third_party.read_zip_text(zip_path, "BUILD_INFO.txt")
    tag = third_party.build_info_value(info, "version").split()[0]
    with zipfile.ZipFile(zip_path) as zf:
        targets = sorted(
            {n.split("/")[0] for n in zf.namelist() if n.split("/")[0] in TARGETS}
        )
    source_dir = clone_source(tag)
    text = third_party_licenses(tag, targets, source_dir)
    updates: dict[str, bytes] = {third_party.FILE_NAME: text.encode("utf-8")}
    license_file = source_dir / "LICENSE"
    if license_file.is_file():
        updates["LICENSE"] = license_file.read_bytes()
    third_party.replace_in_zip(zip_path, updates)
    print(f"{zip_path} の {third_party.FILE_NAME} を作り直しました")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--version", help="リリースのタグ (例 v0.5.0。既定: 最新)")
    ap.add_argument(
        "--targets",
        default=",".join(DEFAULT_TARGETS),
        help=f"入れる対象 (カンマ区切り。{', '.join(TARGETS)})",
    )
    ap.add_argument("--output", type=Path, default=ZIP_PATH)
    ap.add_argument(
        "--licenses-only",
        action="store_true",
        help="取得し直さず、今の zip の THIRD_PARTY_LICENSES.txt だけ作り直す",
    )
    args = ap.parse_args()
    if args.licenses_only:
        return licenses_only(args.output)

    targets = [t.strip() for t in args.targets.split(",") if t.strip()]
    unknown = [t for t in targets if t not in TARGETS]
    if unknown:
        raise SystemExit(f"対象が分かりません: {', '.join(unknown)}")

    release = release_info(args.version)
    tag = release["tag_name"]
    binaries: dict[str, tuple[str, bytes]] = {}
    sources = []
    for key in targets:
        triple, ext, exe = TARGETS[key]
        asset = find_asset(release, triple, ext)
        archive = download_asset(tag, asset)
        sha = verify(archive, asset)
        binaries[key] = (exe, extract_binary(archive, asset["name"], exe))
        sources.append(f"  {key}: {asset['name']} (sha256 {sha})")

    source_dir = clone_source(tag)
    rustc = run(["rustc", "--version"])
    licenses = third_party_licenses(tag, targets, source_dir)
    embedded_commit = rustc_commit(next(iter(binaries.values()))[1])

    license_file = source_dir / "LICENSE"
    license_line = (
        f"license: MIT (LICENSE を参照。組み込まれた部品は {third_party.FILE_NAME})"
        if license_file.is_file()
        else f"license: 組み込まれた部品は {third_party.FILE_NAME}"
    )
    info_lines = [
        "schemdraw-pfd (pfd) の単体実行ファイル",
        f"source: https://github.com/{REPO}/releases/tag/{tag}",
        f"version: {tag} ({release.get('published_at', '')})",
        "assets:",
        *sources,
        *(
            [f"rustc_commit: {embedded_commit} (実行ファイルに記録された rustc)"]
            if embedded_commit
            else []
        ),
        f"license_toolchain: {rustc} (THIRD_PARTY_LICENSES.txt の生成に使用)",
        f"built: {datetime.date.today().isoformat()} by tools/build_pfd_zip.py",
        license_line,
        "",
    ]
    info = "\n".join(info_lines)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(args.output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for key, (exe, data) in binaries.items():
            zi = zipfile.ZipInfo(f"{key}/{exe}", date_time=(2020, 1, 1, 0, 0, 0))
            zi.external_attr = 0o755 << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, data)
        if license_file.is_file():
            zf.writestr(third_party.text_entry("LICENSE"), license_file.read_bytes())
        zf.writestr(third_party.text_entry(third_party.FILE_NAME), licenses)
        zf.writestr(third_party.text_entry("BUILD_INFO.txt"), info)
    size = args.output.stat().st_size / 1024 / 1024
    print(f"\n{args.output} を作りました ({size:.1f} MB)\n{info}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
