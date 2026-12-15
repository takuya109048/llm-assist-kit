# marp-slides: スライドを作る

「〇〇の発表資料を作って」と頼むと、LLM が [Marp](https://marp.app/) の Markdown を決まった形で作り、
書き出しのコマンドを示します。

```powershell
slideinit                     # slides/ に既定の画像・テーマ・VS Code の設定をそろえる (最初の 1 回)
slidepdf slides/発表.md        # PDF
slidepptx slides/発表.md       # 文字を編集できる PowerPoint
```

- 文章: compress-doc の決まりで、要点だけを短く書く。議事録などの資料ファイルから作るときは、
  スライドを資料と照らし合わせた結果が実行結果に付く ([compress-doc](../compress-doc/README.md))
- 形:
  - 1 枚目は表紙: 背景画像の上、中央の横線の上にタイトル、下に部署名と日付 (左寄せ)
  - 2 枚目以降: ヘッダー (スライドのタイトル) とフッター (左にページ数 / 総ページ数、右にロゴ) を線で本文と区切る
  - 本文のレイアウトは 1 カラムのほか、`<!-- _class: ... -->` で `cols` (テキストの 2 カラム)、
    `image-right` (右に画像)、`image-left` (左に画像)、`table` (真ん中に大きな表)、
    `image` (真ん中に大きな画像)、`center` (ど真ん中に大きめのテキスト) を選べる
  - 見た目はテーマ [`theme.css`](theme.css) (`theme: kit-slides`) で決める。
    フォントは半角英数が Segoe UI、全角 (日本語) がメイリオ
- 文字の色分け: Markdown の中に `<span class="red">言葉</span>` と書く (`red`・`blue`・`green`・`orange`・`gray`)。
  Marp CLI には `--html` を付けて書き出し、VS Code のプレビューも `markdown.marp.enableHtml` を有効にする (`slideinit` が設定する)
- 図 (流れ・分岐・循環・階層・構成・時間・量など): ユーザーが求めたとき、または図のほうが伝わると LLM が判断したときに、
  LLM が SVG ファイル (`slides/assets/<名前>.svg`) をスライドと同じパッチで作り、
  画像のレイアウト (`image` / `image-right` / `image-left`) に貼る
  - 図の形は決まった型ではなく、内容の関係に合わせて選ぶ。形の選び方・見た目の原則 (文字は水平に書くなど)・
    使える要素は [SKILL.md](SKILL.md) に、書き方の参考は
    [`example-flow.svg`](assets/example-flow.svg) にある
  - `slidepptx` の PowerPoint では、箱・矢印・文字・画像の図形のグループになり、そのまま編集できる。
    回転・斜めの変形、`<use>`、`<style>` の class、グラデーション、影、点線の形、縦書きなども図形のまま再現する
    (`<foreignObject>`・`mask`・模様の塗りなど、図形にできないものを含む図は SVG の画像のまま入る)
  - 化学プロセスの PFD / P&ID は、[pfd](../pfd/README.md) スキルの `--slide full` / `--slide half` で
    `slides/assets/` に SVG を書き出して貼れる (`slidepptx` で図形グループになる)
- 全パターンを使った見本: [`example.md`](example.md) (11 枚) と、
  それを書き出した、文字を編集できる PowerPoint [`examples/marp-slides-example.pptx`](../../examples/marp-slides-example.pptx)
- スライドを新しく作るとき、LLM はパッチと同じコードブロックに `slideinit` を入れる
  (1 回貼れば、フォルダの準備とスライドの作成がまとめて済む)
- 関数を使わない場合は `python C:/tools/llm-assist-kit/skills/marp-slides/build.py slides/発表.md` (PowerPoint は `--pptx` を付ける)

## PowerPoint の書き出し (`--pptx`)

Marp CLI を使わず、[`editable_pptx.py`](editable_pptx.py) (標準ライブラリだけ) が
Markdown から直接 PPTX を作ります。Chrome / Edge / LibreOffice も不要です。

- 文字は PowerPoint の段落、箇条書きと番号付きリストは PowerPoint の箇条書き、表は PowerPoint の表、
  画像・線・ロゴは個別の図形になり、そのまま編集できる。ページ番号はスライド番号のフィールド
- 位置と大きさは `theme.css` (と Marp の default テーマ) の寸法をそのまま写す (1px = 1/96 インチ)。
  行の高さは固定値、箱の内側の余白は 0 にして、ブラウザと同じ位置に行が並ぶようにしている。
  見本の各段落・表・画像の位置は、Chromium で描いた Marp の HTML と一致することをテストで確かめている
- 文字の折り返しと表の列幅だけは文字の幅を見積もって決めるので、PDF と 1 文字ほど違うことがある
- 対象は SKILL.md の書き方 (表紙、本文のレイアウト、見出し・段落・箇条書き・表・画像・太字・斜体など)。
  `<style>` や HTML で決めた見た目は再現しない
- 図形にできない SVG の図と仮の画像は SVG のまま埋め込むので、そのときは PowerPoint 2016 以降で開く
- 各スライドを画像にした (文字を編集できない) PPTX は作らない。以前の `--pptx-editable` は `--pptx` と同じ

## 本文が入りきらないとき

本文 (1 カラム、`cols` の各カラム、`image-right` / `image-left` のテキスト) がヘッダーとフッターの間に
入りきらないときは、入るまで文字・余白・図を小さくします (`cols` は入りきらないカラムだけ。1% 刻みで 50% まで)。

- 倍率は `editable_pptx.py` が PPTX と同じ配置の計算で決める。PDF / HTML では、その倍率の CSS (`zoom`) を
  スライドに足した一時ファイルを Marp に渡す
- 50% でも入らなければ、そのまま上から詰めて (下ははみ出す)、書き出しのときに警告を出す
- VS Code のプレビューは Marp がそのまま描くので、小さくならず、入りきらない部分は下にはみ出して見える
  (`cols` も 2 つのカラムのまま下にはみ出す。スライドの下端より先は見えない)

## Marp CLI・画像・VS Code

- Marp CLI は [`marp.zip`](marp.zip) に入っている公式の単体版 (Windows x64 用。MIT) を
  初回に `skills/marp-slides/.bin/` に取り出して使うので、Node.js は不要。PDF の書き出しには Edge か Chrome を使う
- zip にその OS 用が無ければ、`marp` コマンド、`npx @marp-team/marp-cli` (Node.js が必要) の順に使う
- スライドと同じフォルダの `assets/` に `background.png` (表紙の背景)・`logo.png` (ロゴ) が無ければ、既定の画像をコピーする。
  `placeholder.svg` (画像のレイアウト用の仮の画像) は、スライドが使っているときだけ書き出しのときにコピーする。
  既にあれば上書きしないので、同じ名前のファイルを置けば差し替えられる
- VS Code でスライドをプレビューするには、拡張機能「Marp for VS Code」を入れる
  (入れ方はキットの [README](../../README.md) のセットアップ)
- VS Code (Marp for VS Code) のプレビューでも `kit-slides` テーマを使えるように、`build.py` を実行すると
  テーマをスライドの `assets/kit-slides.css` にコピーし、ワークスペースの `.vscode/settings.json` の
  `markdown.marp.themes` に登録する (拡張機能はワークスペースの中のテーマしか使えないため)
  - ワークスペースは、スライドの上のフォルダで `.vscode` があるところ。無ければ今のフォルダ
  - `settings.json` にコメントがあって読めないときは書き換えず、追加する値を表示する

LLM への指示は [SKILL.md](SKILL.md) にあります。キット全体の説明は [README](../../README.md) を見てください。
