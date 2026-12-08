# llm-assist-kit

エージェントではない普通のチャット型 LLM (ChatGPT / Gemini など) で開発するためのツールです。

- **`ctx.py`**: プロジェクトを丸ごと 1 つのテキストにまとめてクリップボードへコピー。チャット欄に `Ctrl+V` するだけ。
  まとめる内容は次の 4 つ
  1. **冒頭プロンプト** (AGENTS.md などの指示文)
  2. **スキル** (このキットの `skills/` にある作業手順と補助スクリプトの説明。`SKILL.md` 形式)
  3. **ディレクトリツリー**
  4. **各ファイルの生ソースコード**
- **実行結果の貼り返し**: LLM はコマンドを実行できないので、スクリプトは自分で PowerShell から実行する。
  `python <キット>\ctx.py run -- <コマンド>` で実行すると、結果が LLM 向けの形でクリップボードに入る
- 標準ライブラリのみ (Python 3.11+)、`pip install` 不要
- クリップボード: Windows は Win32 API で直接書き込む (日本語も文字化けしない)。
  macOS は `pbcopy`、Linux は `wl-copy` / `xclip` / `xsel`、WSL は `clip.exe`
- Windows では HTML 形式も一緒にコピーするので、空行をまとめてしまう Web のチャット欄
  (リッチテキストの入力欄) に貼っても空行が消えない

## セットアップ

1. 配布用の `llm-assist-kit-<版>.zip` を、好きな場所に展開します (例: `C:\tools\llm-assist-kit`)。
   プロジェクトには何も置きません。
2. エクスプローラーで展開した `llm-assist-kit` フォルダを開き、フォルダの中の空いている所を右クリックして
   「ターミナルで開く」を選びます (Windows 10 では Shift を押しながら右クリックして
   「PowerShell ウィンドウをここで開く」)。
3. 開いたターミナルに次を入力して Enter を押します。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

4. 終わったら、ターミナル (PowerShell) を開き直します。どのフォルダからでも `ctx` などの関数が使えます。

```
C:\tools\llm-assist-kit\      ← キット (例。好きな場所でよい)
├── ctx.py
└── skills\                    ← スキル (どのプロジェクトでも使う)
    ├── apply-patch\SKILL.md, apply.py, apply_patch.zip
    ├── compress-doc\SKILL.md, check.py
    └── marp-slides\SKILL.md, build.py, editable_pptx.py, theme.css, marp.zip, assets\

my-project\                    ← 対象プロジェクト
├── AGENTS.md                  ← (任意) 冒頭プロンプト
├── .ctxignore                 ← (任意) 追加の除外パターン
└── src\ ...
```

`install.ps1` は、Python と VS Code の用意と PATH の設定をしたうえで、PowerShell のプロファイルに `ctx` などの関数を登録します。

- Python 3.11 以上を探し (py ランチャー、PATH の `python`、`%LOCALAPPDATA%\Programs\Python` など)、
  無ければ python.org の公式インストーラーで現在のユーザーだけに入れる (管理者の権限は不要。既定は 3.13 の最新。
  `-PythonVersion 3.12` などで変えられる。`-NoInstallPython` で入れない。`-Python <python.exe>` で使う Python を指定)
- その Python のフォルダと `Scripts` フォルダを、ユーザーの環境変数 `PATH` に足す (通っていれば何もしない)。
  新しく開いた PowerShell で `python` と打てるようになる
  (`-NoPathChange` で PATH を変えない)
- VS Code が無ければ、公式のインストーラーで現在のユーザーだけに入れる (管理者の権限は不要)。
  エクスプローラーの右クリックの「Code で開く」(ファイル・フォルダ・フォルダの中の空いている所)、
  ファイルの関連付け、`PATH` への追加 (ターミナルで `code .` と打てる) も有効にする。
  既に入っていれば入れ直さず、右クリックの「Code で開く」が無いときだけ足す。
  入っているかは「アプリと機能」への登録で判断する (アンインストールのあとに残ったフォルダは数えずに入れ直す)。
  右クリックの項目が、無くなった `Code.exe` を指しているときは書き直す。
  Windows 11 では右クリックの「その他のオプションを確認」の中に出る (`-NoVSCode` で VS Code の用意を省く)
- `-ExecutionPolicy Bypass` は、ダウンロードした zip から展開したスクリプトを実行するため (この実行だけ)
- 登録先: Windows PowerShell 5.1 と PowerShell 7 の両方のプロファイル (`$PROFILE.CurrentUserAllHosts`)
- 書き換えるのはプロファイルの `# >>> llm-assist-kit >>>` 〜 `# <<< llm-assist-kit <<<` の範囲だけ。
  何度実行しても同じ。キットのフォルダを移したら、移した先のフォルダで手順 2・3 をもう一度行う
- 実行ポリシーが `Restricted` だとプロファイルが読み込まれない。そのときは注意と、直すコマンドを表示する
  (`-SetExecutionPolicy` を付けると、現在のユーザーだけ `RemoteSigned` にもできる)
- 同じフォルダの別のプロファイル (`Microsoft.PowerShell_profile.ps1`・`Microsoft.VSCode_profile.ps1`) に
  同じ名前の関数やエイリアスが残っていると、後から読み込まれるそちらが優先される。見つけたら場所を表示するので、
  古い定義を消して PowerShell を開き直す
- `-Uninstall` で外す (Python・VS Code と PATH はそのまま)。`-Print` で書き込む内容だけ表示
- 関数を追加するときは、`install.ps1` の `$Functions` に 1 行足して `install.ps1` を実行し直す
  (関数の中身のスクリプトは `commands/` に置く)

| 関数 | 内容 |
| --- | --- |
| `ctx` | プロジェクトのコンテキストをクリップボードへ。`ctx run -- <コマンド>` で実行結果をコピー |
| `addcommit` | `git add -A` と `git commit -m` を一度に。`addcommit メッセージ` (空白で区切った語は 1 つのメッセージにつなげる)。メッセージを省くと、変更したファイル名から「更新: a.py, b.py」のように作る |
| `reset` | `git reset --hard HEAD` と `git clean -fd` で最後のコミットの状態に戻す。消える内容を表示し、確認してから実行 (`reset -y` で確認なし)。`.gitignore` で無視しているファイルは残る |
| `init` | 新しいプロジェクトのフォルダに `AGENTS.md` (冒頭プロンプトのひな形)・`.ctxignore`・`.gitignore` を作り、`git init` する (すでにあるファイルは上書きしない)。`init <フォルダ>` でフォルダを指定 (無ければ作る)、`init --no-git` で git init を省く。Box・OneDrive などで git が「dubious ownership」と言うフォルダは、git の `safe.directory` に登録して使えるようにする |
| `slideinit` | スライドのフォルダ (既定 `slides/`、`slideinit <フォルダ>` で指定) に、既定の画像 (表紙の背景 `assets/background.png`・ロゴ `assets/logo.png`)・テーマ (`assets/kit-slides.css`)・VS Code のプレビュー用の設定 (`.vscode/settings.json`) をそろえる (何度実行しても同じ。既にある画像は上書きしない) |
| `slidepdf` | スライドを PDF にする。`slidepdf slides/発表.md` (省くと `slides/` の `*.md` をすべて) |
| `slidepptx` | スライドを文字を編集できる PowerPoint (PPTX) にする。使い方は `slidepdf` と同じ |

関数を登録しない場合は、`ctx` を `python C:\tools\llm-assist-kit\ctx.py` に読み替えます。
`ctx.py` をプロジェクトにコピーして `python ctx.py` と実行しても同じように動きます
(そのときのスキルの場所は環境変数 `CTX_SKILLS_DIR` で指定)。

## ctx の使い方 (PowerShell、プロジェクトのフォルダで)

```powershell
ctx                    # クリップボードへコピー (今いるフォルダが対象)
ctx --list             # 対象ファイルと推定トークン数を確認 (コピーしない)
ctx -i "src/**"        # src 以下だけ
ctx -i "*.py" -i "*.md" # 拡張子で絞り込み
ctx -x "tests/**"      # 除外を追加
ctx -n                 # 行番号付き
ctx -p review.md       # 別の冒頭プロンプトを使う
ctx --no-prompt        # 冒頭プロンプトなし
ctx -s apply-patch    # 入れるスキルを指定 (複数可。既定: すべて)
ctx --no-skills        # スキルを入れない
ctx -o context.md      # ファイルへ出力
ctx --stdout           # 標準出力へ
ctx C:\work\other     # 別のフォルダを対象にする
```

```
[ctx] クリップボードにコピーしました (Win32 API): 42 ファイル / 183,201 文字 / 推定 51,330 トークン
```

### 対象ファイル

| 仕組み | 内容 |
| --- | --- |
| `.gitignore` | git 管理下なら `git ls-files` で尊重 (未追跡ファイルも含む)。git が無ければ簡易パーサで解釈 |
| 既定の除外 | `node_modules` `.venv` `dist` `build` `__pycache__` などのディレクトリ、ロックファイル、`.env` / `*.pem` などの秘密情報、画像・アーカイブ等のバイナリ |
| `.ctxignore` | プロジェクト独自の除外 (`.gitignore` と同じ書式) |
| `-i` / `-x` | 実行時の絞り込み / 除外 |
| `--max-size` | 既定 200KB 超のファイルはスキップ |
| バイナリ判定 | NUL バイトを含む / UTF-8・CP932 として読めないファイルはスキップ |

`ctx.py` 自身・`.ctxignore`・`-p` で指定したプロンプトのファイルは本文に入りません。

### 冒頭プロンプト

ルート直下の `AGENTS.md` → `.ctxprompt.md` → `.ctxprompt` の順に探し、無ければ内蔵の日本語プロンプトを使います。
プロジェクトの概要・コーディング規約・回答形式などを書いておけば、毎回の指示を省けます。

- `init` が作る `AGENTS.md` には、次の決まりが入っている。プロジェクトの概要とコマンドだけ書き足す
  - 開発の流れ: `ctx` で貼る → LLM がパッチのコマンドを出す → `ctx run --` で結果を貼る → `addcommit` / `reset`
  - 進め方: 書く前に考える・シンプルに・必要な箇所だけ変える・ゴールを確かめる・原因を直す
  - 境界: 先に確認 / しない
- 同じ指摘を 2 回したら、そのルールを足していくのがコツ
- `<!-- ... -->` (HTML コメント) は、コピーするときに取り除かれる (コードブロックの中は残る)。人向けのメモを書ける
- 冒頭プロンプトのファイルは、ツリーと本文にもそのまま (コメントも含めて) 入る。
  LLM に「AGENTS.md を更新して」と頼めば、中身を貼り直さなくてもパッチを出せる

### 実行結果のコピー (`run`)

```powershell
ctx run -- python -m pytest -q                # 引数をそのまま実行
ctx run "Get-ChildItem src | Select Name"      # 1 つの文字列なら PowerShell で実行
ctx run --tail 50 -- python -m pytest -q      # 最後の 50 行だけ (既定 200、0 で全部)
```

実行中の出力はそのまま画面に流れ、終わると次の形でクリップボードに入ります (`-o FILE` / `--stdout` も可)。
終了コードは、実行したコマンドのものをそのまま返します。

````markdown
## 実行結果

```powershell
PS> python -m pytest -q
```

- 終了コード: 1 (失敗)

```text
(標準出力と標準エラーを合わせた出力。色の制御文字は除去)
```
````

### 出力形式

実際の取得例 (擬似プロジェクトと、取得したコンテキストそのもの) は [examples/](examples/) にあります。

````markdown
(冒頭プロンプト)

# プロジェクト: my-project

## ディレクトリツリー

```text
my-project/
├── src/
│   └── main.py
└── README.md
```

## ソースコード (2 ファイル)

### README.md

```markdown
...
```

### src/main.py

```python
...
```
````

Markdown 内に ``` を含むファイルは、より長いフェンス (````) で囲むので崩れません。

## スキル

キットの `skills/<名前>/SKILL.md` を読み込み、冒頭プロンプトの後に「# スキル」欄として入れます。
スキルはプロジェクトに置かず、キットで管理してどのプロジェクトでも使います。

| スキル | 内容 |
| --- | --- |
| [`apply-patch`](skills/apply-patch/SKILL.md) | LLM が出したパッチで、ファイルの修正・新規作成・削除・移動をまとめて行う |
| [`compress-doc`](skills/compress-doc/SKILL.md) | 長い文書を、情報を落とさずに要点が見える形 (箇条書き・表) へ圧縮して置き換える。文書・スライドを新しく書くときも同じ決まりで書き、資料と照らし合わせる |
| [`marp-slides`](skills/marp-slides/SKILL.md) | Marp でスライドを作り、PDF / HTML / PPTX に書き出す (表紙 + ヘッダー/フッター付きの決まった形) |

スキルを追加するには、`skills/<名前>/` に `SKILL.md` (とスクリプト) を置きます。

````markdown
---
name: my-skill
description: (このスキルを使う場面を 1 行で)
---
(LLM への指示。スクリプトを使う場合は、実行するコマンドをユーザーに依頼させる)

```powershell
python ${CTX} run -- python ${SKILL_DIR}/my_script.py
```
````

- `name` / `description` は省略可 (`name` の既定はフォルダ名)
- 本文の次の言葉は実際のパスに置き換わるので、LLM はそのまま実行できるコマンドを示せる
  - `${SKILL_DIR}`: スキルフォルダ (例 `C:/tools/llm-assist-kit/skills/apply-patch`)
  - `${SKILLS_DIR}`: スキルを並べたフォルダ (例 `C:/tools/llm-assist-kit/skills`)。
    ほかのスキルのスクリプトを `${SKILLS_DIR}/apply-patch/apply.py` のように指すときに使う
  - `${CTX}`: ctx.py
- スキル欄の先頭には「あなたはコマンドを実行できない。実行はユーザーに `python <ctx.py> run -- ...` で依頼し、
  貼られた結果を待つこと」という説明が自動で付く
- スキルの場所は `--skills-dir DIR` (複数可) か環境変数 `CTX_SKILLS_DIR` (`;` 区切り) で変える
- スキルのスクリプトも、ctx.py と同じく標準ライブラリだけで書く

### apply-patch: ファイルの変更をパッチで適用する

LLM にファイル全体を書き直させる代わりに、[codex](https://github.com/openai/codex) の
`apply_patch` 形式のパッチを出させ、まとめて適用します。
[SKILL.md](skills/apply-patch/SKILL.md) で、「ファイルへのあらゆる変更 (修正・新規作成・追記・削除・移動) は、
パッチを埋め込んだ PowerShell コマンドとして、1 つのコードブロックに 1 つのコマンドで、省略せず最後まで出す」
ように指示しています。LLM は毎回次の形のブロックを出します。

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@'
*** Begin Patch
*** Update File: src/app.py
@@ def greet(name):
-    print("Hi " + name)
+    print(f"こんにちは、{name} さん")
*** Add File: docs/usage.md
+# 使い方
*** Delete File: old.txt
*** End Patch
'@ | python C:/tools/llm-assist-kit/ctx.py run -- python C:/tools/llm-assist-kit/skills/apply-patch/apply.py -f -
```

1. そのブロックをコピーして、プロジェクトのフォルダの PowerShell に貼って実行する
2. パッチが適用され、結果 (`Success. Updated the following files: ...` かエラー) がクリップボードに入る
3. チャットに貼り返す

- 1 行目は、Windows PowerShell 5.1 でパッチ中の日本語が化けないための設定
  (外部コマンドへのパイプが既定で ASCII になるため)
- 適用前に、追加・更新・削除するファイルの一覧を表示する
- プロジェクトの外を指すパス (絶対パスや `..`) を含むパッチは適用しない
- ファイルごとに適用する。失敗したファイルだけを元に戻し (中途半端な状態を残さない)、ほかのファイルの変更は残す。
  LLM は失敗したファイルの分だけを出し直せばよい
- `apply.py` は単体でも使える: 引数なしでクリップボード (LLM の回答をまるごとコピーしたもの) から
  パッチ部分だけを取り出して適用、`-f patch.txt` でファイルから、`--dry-run` で変更されるファイルの一覧だけ表示
- 適用は [`apply_patch.zip`](skills/apply-patch/apply_patch.zip) に入っている codex-rs の `apply_patch`
  (Windows x64 / Linux x64 用にビルドしたもの。Apache-2.0) で行う。初回に `skills/apply-patch/.bin/` に取り出して使う

### compress-doc: 文書を圧縮する・最初から圧縮した形で書く

文書が長いと感じたら、「`docs/設計.md` を圧縮して」のように頼みます。LLM が文書を書き換え、ファイルを置き換えるパッチのコマンドを出します。
LLM が文書やスライドを新しく書く・書き足すときも、同じ決まりで最初から圧縮した後の形で書くので、
後から「圧縮して」と頼む必要はありません。

| 決まり | 内容 |
| --- | --- |
| 落とさないもの | 結論・決定事項、数値・日付、固有名詞、条件・例外、「予定」「検討中」などの確かさ、手順の順番、URL・コード (これらは 1 文字も変えない)、別名の組 (装置名と機番、製品名と型番、正式名と略称など。同じ物を指していても、それぞれで探す人がいるので両方残す) |
| 削るもの | 重複 (言葉が違っても同じ事実なら重複)、前置き・挨拶、冗長な言い回し、自明な説明 |
| 言い換えの重複 | 同じ事実を別の言葉で書いた文は 1 か所にまとめ、どれか 1 つの文にしか無い条件・否定・数値もまとめた行に残す。「締め切り」と「期限」のような言葉の揺れは 1 つにそろえる |
| 構成の組み替え | 章をまたいだ重複 (散らばった話題、繰り返される前提、同じ形の章、何度も出る用語の説明) は、章の統合・並べ替え・表への集約でなくす。元の章がどこへ移ったかの一覧を添える |
| 見やすさ | 結論を先に置き、段落を見出し・箇条書き・表・番号付きリストに組み替え、体言止め・常体で短く書く |
| 縮める量 | LLM が決める (落とさないものを残せる範囲で、できるだけ短く)。「半分に」「1,000 文字以内」のように指定もできる |
| 資料から書くとき | 議事録・仕様・メモなどの資料の条件・否定・確かさの言葉・数値・名前・別名の組を落とさず、資料に無い数値・期限・担当を推測で足さない (分からないところは `(要確認)` と書く) |

コマンドは apply-patch と同じ形で、最後の行だけ [`check.py`](skills/compress-doc/check.py) を使います。
パッチを適用したうえで次を実行結果に付け、LLM はこれを見て、情報が落ちていれば直すパッチを出し、
意図して削ったものならその旨を説明します。

- 圧縮の前後の文字数 (空白と Markdown の記号を除く)
- 消えた重要語: 元の文書にあって圧縮後に無い、数値 (単位と組。`15 分` と `15 秒` は別)・人や組織の名前・
  URL・コード・英字の語・かぎかっこの語・カタカナ語
- 要確認の文: 否定・禁止・条件・例外・義務・確かさの言葉か数値を含む元の文のうち、圧縮後に
  「内容が同じで、同じ種類の言葉と同じ数値・人の名前がある行」が見つからないもの
  - 見つけるもの: 禁止が消えた、「検討中」が言い切りになった、ただし書きが消えた、別の対象の値と入れ替わった、
    「以上」が「以下」に入れ替わった・範囲の言葉が消えた、担当者やエラーコードが別の行と入れ替わった、
    「約」「ほぼ」「原則」「最大」が消えた、など
  - 見出し・表の列名・親の箇条書きも合わせて読み、表の行と「条件: 結果」の行は条件の形とみなす
- 別名の組: 元の文書の `塗装ロボット (R-03)` のような名前と識別子の組のうち、圧縮後に片方が消えたもの・
  1 か所も並んで書かれていないもの
- 申告された言い換え: LLM がパッチの後ろに付けた言い換えの申告 (下記) をどう扱ったか
- 申告が付いていない: パッチの後ろに申告 (下記) が無いとき、結果の最初に出る

```text
## 圧縮の確認

### docs/経費精算.md

- 文字数: 682 → 429 (元の 63%、253 字減)
- 行数 (空行を除く): 13 → 16
- 消えた重要語: なし
- 要確認の文 (否定・条件・例外・確かさなどの言葉か数値を含む元の文で、圧縮後に対応する行が見つからないもの): 3 件
  - IC カードの利用履歴を添付する必要があります。 → 「義務」の言葉が無い
  - 参加者の氏名と会社名も入力する必要があります。 → 「義務」の言葉が無い
  - ただし、出張が長引いた場合などは、経理部に相談してください。 → 「限定・例外」の言葉が無い
```

機械的な確認なので、言い換え方によっては、情報が残っていても要確認の文に出ることがあります。
そこで LLM は、言い換えた言葉・まとめた文・別名の組を、パッチの後ろ (`*** End Patch` の次の行) に
`*** Begin Map` 〜 `*** End Map` で JSON として申告します (毎回付け、言い換えが無ければ `{}`)。`check.py` は申告を使って照合し、使った申告を一覧で出します。
ただし、否定・条件などの言葉の種類や以上・以下の向きが変わる言い換え、別名の組の片方を消す言い換え、
文書に実在しない言葉の申告は認めません。

```text
*** End Patch
*** Begin Map
{"same": {"締め切り": "期限"},
 "merged": [{"from": "申請が遅れると、その月の給与には反映されません", "to": "当月の給与に反映せず"}],
 "pairs": [["塗装ロボット", "R-03"]]}
*** End Map
'@ | python ${CTX} run -- python ${SKILL_DIR}/check.py
```

資料がファイルのときは、最後の行が `check.py --source "<資料のパス>"` になり、書いた文書を資料と照らし合わせた結果
(「## 元の資料との照合」) が付きます。書いたファイルが Marp のスライド (`marp: true`) なら、要点だけを載せるものとして
確かめる項目を絞ります: 資料の説明の文が載っていないことは指摘せず、載せていない数値・名前の一覧と、載せた行の誤り
(「否定」「予定」「約」「最大」が消えた、以上・以下が逆、担当者・期限が入れ替わった、別名の組の片方だけ) を出します。

```text
## 元の資料との照合

### slides/勤怠システム.md (スライド)

- 文字数: 資料 323 → 174 (資料の 54%)
- スライドに載せていない値 (資料の数値・人や組織の名前。載せなかったなら説明に書く): 8 件
  - 数値: `11月`, `2`, `20日`, `5年`, `12月`, `15日`
  - 人・組織: `田中部長`, `佐藤さん`
- 要確認の文 (資料の文に対応するスライドの行で、否定・条件・確かさなどの言葉か数値・名前が違うもの): 2 件
  - 試験運用の担当は佐藤さんです。 → 対応する行に 佐藤さん が無い
  - スマホからの打刻は、セキュリティの確認が終わるまで使えません。 → 「否定・禁止」の言葉が無い
```

marp-slides で作ったスライドも圧縮できます。1 枚の中を短くするだけでなく、散らばった話題を 1 枚に、
同じ形のスライドを 1 枚の表に、対になる内容の少ないスライドを `cols` の 2 カラムにまとめます。
ただし、まとめると入りきらない (書き出しで文字が小さくなる) スライドはまとめず、アジェンダ・まとめのスライドは
短くして残し、図のあるスライドどうしはまとめません。`check.py` は、スライドの枚数、消えた画像・図、
形の崩れ (表紙・`## タイトル`・`cols` の `###` など)、入りきらないスライドとその倍率も出します。

2 つのファイルを比べるだけなら `python C:/tools/llm-assist-kit/skills/compress-doc/check.py --compare 元.md 新.md`
(申告のファイルを使うときは `--map 申告.json` を付ける)。

### marp-slides: スライドを作る

「〇〇の発表資料を作って」と頼むと、LLM が [Marp](https://marp.app/) の Markdown を決まった形で作り、
書き出しのコマンドを示します。

```powershell
slideinit                     # slides/ に既定の画像・テーマ・VS Code の設定をそろえる (最初の 1 回)
slidepdf slides/発表.md        # PDF
slidepptx slides/発表.md       # 文字を編集できる PowerPoint
```

- 文章: compress-doc の決まりで、要点だけを短く書く。議事録などの資料ファイルから作るときは、
  スライドを資料と照らし合わせた結果が実行結果に付く (上の compress-doc)
- 形:
  - 1 枚目は表紙: 背景画像の上、中央の横線の上にタイトル、下に部署名と日付 (左寄せ)
  - 2 枚目以降: ヘッダー (スライドのタイトル) とフッター (左にページ数 / 総ページ数、右にロゴ) を線で本文と区切る
  - 本文のレイアウトは 1 カラムのほか、`<!-- _class: ... -->` で `cols` (テキストの 2 カラム)、
    `image-right` (右に画像)、`image-left` (左に画像)、`table` (真ん中に大きな表)、
    `image` (真ん中に大きな画像)、`center` (ど真ん中に大きめのテキスト) を選べる
  - 見た目はテーマ [`theme.css`](skills/marp-slides/theme.css) (`theme: kit-slides`) で決める。
    フォントは半角英数が Segoe UI、全角 (日本語) がメイリオ
- 文字の色分け: Markdown の中に `<span class="red">言葉</span>` と書く (`red`・`blue`・`green`・`orange`・`gray`)。
  Marp CLI には `--html` を付けて書き出し、VS Code のプレビューも `markdown.marp.enableHtml` を有効にする (`slideinit` が設定する)
- 図 (流れ・分岐・循環・階層・構成・時間・量など): ユーザーが求めたとき、または図のほうが伝わると LLM が判断したときに、
  LLM が SVG ファイル (`slides/assets/<名前>.svg`) をスライドと同じパッチで作り、
  画像のレイアウト (`image` / `image-right` / `image-left`) に貼る
  - 図の形は決まった型ではなく、内容の関係に合わせて選ぶ。形の選び方・見た目の原則 (文字は水平に書くなど)・
    使える要素は [SKILL.md](skills/marp-slides/SKILL.md) に、書き方の参考は
    [`example-flow.svg`](skills/marp-slides/assets/example-flow.svg) にある
  - `slidepptx` の PowerPoint では、箱・矢印・文字・画像の図形のグループになり、そのまま編集できる。
    回転・斜めの変形、`<use>`、`<style>` の class、グラデーション、影、点線の形、縦書きなども図形のまま再現する
    (`<foreignObject>`・`mask`・模様の塗りなど、図形にできないものを含む図は SVG の画像のまま入る)
- 全パターンを使った見本: [`example.md`](skills/marp-slides/example.md) (11 枚) と、
  それを書き出した、文字を編集できる PowerPoint [`examples/marp-slides-example.pptx`](examples/marp-slides-example.pptx)
- スライドを新しく作るとき、LLM はパッチと同じコードブロックに `slideinit` を入れる
  (1 回貼れば、フォルダの準備とスライドの作成がまとめて済む)
- 関数を使わない場合は `python C:/tools/llm-assist-kit/skills/marp-slides/build.py slides/発表.md` (PowerPoint は `--pptx` を付ける)

#### PowerPoint の書き出し (`--pptx`)

Marp CLI を使わず、[`editable_pptx.py`](skills/marp-slides/editable_pptx.py) (標準ライブラリだけ) が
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

#### 本文が入りきらないとき

本文 (1 カラム、`cols` の各カラム、`image-right` / `image-left` のテキスト) がヘッダーとフッターの間に
入りきらないときは、入るまで文字・余白・図を小さくします (`cols` は入りきらないカラムだけ。1% 刻みで 50% まで)。

- 倍率は `editable_pptx.py` が PPTX と同じ配置の計算で決める。PDF / HTML では、その倍率の CSS (`zoom`) を
  スライドに足した一時ファイルを Marp に渡す
- 50% でも入らなければ、そのまま上から詰めて (下ははみ出す)、書き出しのときに警告を出す
- VS Code のプレビューは Marp がそのまま描くので、小さくならず、入りきらない部分は下にはみ出して見える
  (`cols` も 2 つのカラムのまま下にはみ出す。スライドの下端より先は見えない)

#### Marp CLI・画像・VS Code

- Marp CLI は [`marp.zip`](skills/marp-slides/marp.zip) に入っている公式の単体版 (Windows x64 用。MIT) を
  初回に `skills/marp-slides/.bin/` に取り出して使うので、Node.js は不要。PDF の書き出しには Edge か Chrome を使う
- zip にその OS 用が無ければ、`marp` コマンド、`npx @marp-team/marp-cli` (Node.js が必要) の順に使う
- スライドと同じフォルダの `assets/` に `background.png` (表紙の背景)・`logo.png` (ロゴ) が無ければ、既定の画像をコピーする。
  `placeholder.svg` (画像のレイアウト用の仮の画像) は、スライドが使っているときだけ書き出しのときにコピーする。
  既にあれば上書きしないので、同じ名前のファイルを置けば差し替えられる
- VS Code (Marp for VS Code) のプレビューでも `kit-slides` テーマを使えるように、`build.py` を実行すると
  テーマをスライドの `assets/kit-slides.css` にコピーし、ワークスペースの `.vscode/settings.json` の
  `markdown.marp.themes` に登録する (拡張機能はワークスペースの中のテーマしか使えないため)
  - ワークスペースは、スライドの上のフォルダで `.vscode` があるところ。無ければ今のフォルダ
  - `settings.json` にコメントがあって読めないときは書き換えず、追加する値を表示する

## ライセンス

このキットは [MIT ライセンス](LICENSE) です。同梱している実行ファイルは、それぞれのライセンスに従います。
次の 2 つの zip には、他の人が作ったソフトの実行ファイルが入っています。
zip を配るときは、中のライセンス文も一緒に配ってください (zip ごと配れば満たせます)。

| zip | 中身 | ライセンス | zip に入れているライセンス文 |
| --- | --- | --- | --- |
| [`apply_patch.zip`](skills/apply-patch/apply_patch.zip) | [openai/codex](https://github.com/openai/codex) の `apply_patch` をビルドしたもの | Apache-2.0 | `LICENSE`・`NOTICE` (codex)、`THIRD_PARTY_LICENSES.txt` (組み込まれた Rust のクレート、Rust 標準ライブラリ、Windows 版の mingw-w64 の CRT と winpthreads) |
| [`marp.zip`](skills/marp-slides/marp.zip) | [Marp CLI](https://github.com/marp-team/marp-cli) の公式の単体版 | MIT | `LICENSE` (Marp CLI)、`THIRD_PARTY_LICENSES.txt` (組み込まれた Node.js と npm パッケージ) |

- どちらの zip にも、入手先・版・SHA-256 などを書いた `BUILD_INFO.txt` がある
- apply_patch はビルドのために codex の `Cargo.toml` を絞っているので、そのことも `modifications:` に書いている
  (Apache-2.0 の第 4 条 b。ソースは変更していない)
