# 開発者向けメモ

キットを開発・リリースする人向けです。配布用の zip には入れません
(`tools/build_release.py` の `DEV_ONLY`)。

## 開発の準備とチェック

開発ルールは [CLAUDE.md](CLAUDE.md) を参照 (pip + venv、pytest、ruff、pyrefly)。

```powershell
python -m venv .venv
.venv\Scripts\activate          # macOS / Linux: source .venv/bin/activate
pip install -e ".[dev]"
ruff check . ; ruff format --check . ; pyrefly check ; pytest
```

GitHub Actions で Windows / macOS / Linux × Python 3.11 / 3.13 を実行します。
Windows では実際のクリップボードへ書き込み、読み戻して日本語・絵文字が化けないことを確認します。

## 同梱の実行ファイル (zip) の作り直し

- `skills/apply-patch/apply_patch.zip`: `python tools/build_apply_patch.py` (Linux で、Rust と mingw-w64 が必要。
  ビルド元のコミットは zip の `BUILD_INFO.txt` に記録されます)
- `skills/marp-slides/marp.zip`: `python tools/build_marp_zip.py` (`--version v4.5.1` で版を指定、
  `--targets windows-x86_64,linux-x86_64` で対象を追加。取得したファイルは公開されている SHA-256 と照合します)
- `skills/pfd/pfd.zip`: `python tools/build_pfd_zip.py` (`--version v0.5.0` で版を指定、
  `--targets windows-x86_64,linux-x86_64` で対象を追加。取得したファイルは公開されている SHA-256 と照合します。
  git と Rust が必要)
- どれも、ライセンス文だけを作り直すときは `--licenses-only` を付けます (下記)

## 同梱しているソフトのライセンス文

- `THIRD_PARTY_LICENSES.txt` は `tools/build_apply_patch.py`・`tools/build_marp_zip.py`・
  `tools/build_pfd_zip.py` が作ります。
  組み込まれた部品を、apply_patch と pfd は `cargo tree` (通常の依存。ビルド用・開発用・proc-macro を除く) で、
  Marp CLI は同じ版の `package-lock.json` (実行時の依存と、rollup で取り込まれる依存) でたどり、
  各部品に入っているライセンスファイルを集めます。ライセンスファイルが無い部品は、末尾の付録に
  SPDX のライセンスの原文を載せます
- 実行ファイルを変えずにライセンス文だけ作り直す: `python tools/build_apply_patch.py --licenses-only`
  (`BUILD_INFO.txt` のコミットと Rust の版を使う。Linux で mingw-w64 が必要)、
  `python tools/build_marp_zip.py --licenses-only` (`BUILD_INFO.txt` の版を使う)、
  `python tools/build_pfd_zip.py --licenses-only` (`BUILD_INFO.txt` の版を使う。Rust が必要)。
  どれも git が必要です

## スライドの見本

- 見本の PPTX (`examples/marp-slides-example.pptx`) は、元 (`example.md`・テーマ・画像・書き出しのスクリプト) を
  変えたら `python tools/build_examples.py` で作り直します。元の SHA-256 を
  `examples/marp-slides-example.inputs` に記録し、見本が古いとテストが失敗します
- 編集できる PPTX の各段落・表・画像の位置と、入りきらない本文を小さくしたときの位置は、
  Chromium で描いた Marp の HTML と一致することをテストで確かめています

## SVG の図の見本と見比べ

- `examples/svg/` に、いろいろな書き方の SVG の図 (分岐の流れ図・構成図・循環図・ベン図・放射図・
  タイムライン・ガントチャート・マトリクス・組織図・棒グラフ・ピラミッド・影付きのカード・斜めの層・
  矢羽根・円グラフ・シーケンス図) を置いています。どれも `editable_pptx.py` で画像ではなく図形に
  なることを `tests/test_marp_svg_features.py` で確かめています
- `examples/skill-examples/` に、SKILL.md の決まりに沿って LLM が作る想定で書いた 3 つの資料と 22 枚の図
  (内容の関係ごとに違う形) を置いています。PPTX にしたとき警告が出ないこと、図が SKILL.md の見た目の原則
  (文字は水平、大きさは 18 以上、枠の大きさ) を守っていることを `tests/test_marp_skill_examples.py` で確かめています
- 見本だけに合わせた変換にならないよう、ほかのツールが書き出した SVG (`tests/svg_corpus/`。matplotlib・Mermaid の
  本物の出力と、Inkscape・Figma・draw.io・Illustrator の書き出しの癖をまねたもの) と、`tools/svg_fuzz.py` が
  乱数で組み合わせて作る SVG でも確かめています (`tests/test_marp_svg_corpus.py`・`tests/test_marp_svg_features.py`)。
  `python tools/svg_fuzz.py -n 40` で `.build/fuzz/` に作り、下の見比べのツールに渡せます
- 変換を変えたら `python tools/svg_pptx_preview.py` (ファイルを指定することもできる) で、ブラウザ (Chromium) で
  描いた SVG と、PPTX を LibreOffice で描いたものを並べた画像を `.build/svg/` に作り、目で見比べます。
  ぼかした 2 つの画像の違いも数で出します (LibreOffice・pdftoppm・ImageMagick・Node.js の Playwright が必要)

## リリース

1. `pyproject.toml` の `version` を上げ、[CHANGELOG.md](CHANGELOG.md) のいちばん上にその版の節
   (`## v<版> (<日付>)`) を書いて main に入れる。この節がリリースの説明になります
2. GitHub の Actions で **Release** を選び、**Run workflow** で版 (例 `v0.1.0`) を入れて実行する。
   main の最新のコミットにタグを付け、`tools/build_release.py` が作った配布用の zip と
   CHANGELOG のその版の節を説明にしてリリースを作ります
   (手元で zip だけ作るときは `python tools/build_release.py v0.1.0`。`dist/` にできます)
3. 既にあるリリースの zip を作り直すときは、**Run workflow** で版を入れ、**rebuild** に印を付けます。
   その版のタグのファイルから zip を作り直して置き換えます (zip に入れないものは今の決まりに従います)
4. 古い版のリリースを消すときは、**delete_releases** に版をカンマ区切りで書きます (例 `v0.1.0,v0.2.0`)。
   リリースの後に消します。タグは残ります

配布用の zip には、開発用のもの (`tests/`・`tools/`・`.github/`・`examples/`・`CLAUDE.md`・
`DEVELOPMENT.md`・`.gitignore`) を入れません。
