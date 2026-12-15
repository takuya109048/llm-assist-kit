# pfd: JSON から PFD / P&ID を描く

「〇〇工程の PFD を描いて」と頼むと、LLM が機器と配管のつながりを JSON の仕様として作り、
同梱の `pfd` (schemdraw-pfd の Rust 版) で図に書き出すコマンドを示します。
並び順・段・配管ルートは自動で決まります。

```powershell
pfd pfd/process.json -o pfd/process.svg    # SVG (既定は pfd.svg)
pfd pfd/process.json -o pfd/process.png    # PNG
pfd pfd/process.json -o pfd/process.pdf    # PDF (ベクトル)
pfd pfd/process.json -o pfd/process.xlsx   # Excel の図形として編集できるブック
```

- 関数を使わない場合は `python C:/tools/llm-assist-kit/skills/pfd/run.py pfd/process.json -o pfd/process.svg`
- 使える機器の一覧とポート・バージョンの確認:
  - `pfd --list-elements`
  - `pfd --describe valve`
  - `pfd --version`
- 改訂 (`revisions`): 既存の図の配置を保ったまま、追加 (色付き)・撤去 (破線)・変更を重ねられる。
  `--revision base` / `--revision R1`、`--highlight latest`、`--since R2`、`--freeze` に対応
- スライドモード (`--slide full` / `--slide half`): 16:9 のスライドの全面・片側に合う大きさで SVG を書き出せる。
  [marp-slides](../marp-slides/README.md) の `slides/assets/<図の名前>.svg` に出力してスライドに貼ると、
  `slidepptx` で PowerPoint の図形グループとして編集できる
- 実行ファイルは [`pfd.zip`](pfd.zip) に入っている単体バイナリ (Windows x64 用。MIT) を
  初回に `skills/pfd/.bin/` に取り出して使うので、Python パッケージの追加インストールは不要。
  zip にその OS 用が無い場合は、PATH 上の `pfd` コマンドを使う

LLM への指示は [SKILL.md](SKILL.md) にあります。キット全体の説明は [README](../../README.md) を見てください。
