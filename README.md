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
   プロキシを通してインターネットにつなぐ環境では、このフォルダに `proxy.txt` を作り、プロキシを 1 行で
   書いておきます (例: `http://proxy.example.co.jp:8080`。認証が要るなら `http://ユーザー:パスワード@proxy.example.co.jp:8080`)。
   手順 3 で pip に設定されます。
3. 開いたターミナルに次を入力して Enter を押します。

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```

4. 終わったら、ターミナル (PowerShell) を開き直します。どのフォルダからでも `ctx` などの関数が使えます。
5. VS Code を日本語にし、スライドのプレビューに使う拡張機能を入れます (VS Code は手順 3 で入ります)。
   1. VS Code を開き、左の拡張機能のアイコン (または `Ctrl+Shift+X`) を押します。
   2. 検索欄に `Japanese Language Pack` と入れ、「Japanese Language Pack for Visual Studio Code」
      (Microsoft) の「Install」を押します。右下に出る「Change Language and Restart」を押すと、
      VS Code が日本語で開き直します。
   3. 同じように `Marp for VS Code` を検索して「インストール」を押します。
      [marp-slides](skills/marp-slides/README.md) のスライドを、VS Code でプレビューできるようになります
      (`.md` を開いて右上のプレビューのボタン)。

置き場所の例:

```
C:\tools\llm-assist-kit\      ← キット (例。好きな場所でよい)
├── ctx.py
├── proxy.txt                  ← (任意) pip に設定するプロキシ
└── skills\                    ← スキル (どのプロジェクトでも使う)
    ├── apply-patch\README.md, SKILL.md, apply.py, apply_patch.zip
    ├── compress-doc\README.md, SKILL.md, check.py
    ├── marp-slides\README.md, SKILL.md, build.py, editable_pptx.py, theme.css, marp.zip, assets\
    └── pfd\README.md, SKILL.md, run.py, pfd.zip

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
  ファイルの関連付け、`PATH` への追加 (ターミナルで `code .` と打てる)、デスクトップのショートカットも有効にする。
  既に入っていれば入れ直さず、右クリックの「Code で開く」が無いときだけ足す。
  入っているかは「アプリと機能」への登録で判断する (アンインストールのあとに残ったフォルダは数えずに入れ直す)。
  右クリックの項目が、無くなった `Code.exe` を指しているときは書き直す。
  Windows 11 では右クリックの「その他のオプションを確認」の中に出る (`-NoVSCode` で VS Code の用意を省く)
- タスクバーへのピン留めはしない (Windows にプログラムから留める方法が無い)。留めたいときは、スタートメニューで
  Visual Studio Code を右クリックして「タスクバーにピン留めする」を選ぶ
- キットのフォルダに `proxy.txt` があれば、そのプロキシを pip のユーザー設定
  (`%APPDATA%\pip\pip.ini` の `[global]` の `proxy`) に書く (`python -m pip config --user set global.proxy` を使う)。
  既に書いてあれば上書きし、ほかの設定はそのまま。`#` で始まる行と空行は飛ばす。
  表示するときはパスワードを `***` にする。`proxy.txt` は配布用の zip には入っていないので各自が作る。
  使うのは pip だけで、Python や VS Code のダウンロードは Windows のプロキシの設定のまま
- `-ExecutionPolicy Bypass` は、ダウンロードした zip から展開したスクリプトを実行するため (この実行だけ)
- 登録先: Windows PowerShell 5.1 と PowerShell 7 の両方のプロファイル (`$PROFILE.CurrentUserAllHosts`)
- 書き換えるのはプロファイルの `# >>> llm-assist-kit >>>` 〜 `# <<< llm-assist-kit <<<` の範囲だけ。
  何度実行しても同じ。キットのフォルダを移したら、移した先のフォルダで手順 2・3 をもう一度行う
- 実行ポリシーが `Restricted` だとプロファイルが読み込まれない。そのときは注意と、直すコマンドを表示する
  (`-SetExecutionPolicy` を付けると、現在のユーザーだけ `RemoteSigned` にもできる)
- 同じフォルダの別のプロファイル (`Microsoft.PowerShell_profile.ps1`・`Microsoft.VSCode_profile.ps1`) に
  同じ名前の関数やエイリアスが残っていると、後から読み込まれるそちらが優先される。見つけたら場所を表示するので、
  古い定義を消して PowerShell を開き直す
- `-Uninstall` で外す (Python・VS Code・PATH と pip のプロキシの設定はそのまま)。`-Print` で書き込む内容だけ表示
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
| `pfd` | JSON の仕様から PFD / P&ID (SVG / PNG / PDF / Excel) を描く。`pfd pfd/process.json -o pfd/process.svg` (スライド用は `--slide full` / `--slide half`) |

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
| [`apply-patch`](skills/apply-patch/README.md) | LLM が出したパッチで、ファイルの修正・新規作成・削除・移動をまとめて行う |
| [`compress-doc`](skills/compress-doc/README.md) | 長い文書を、情報を落とさずに要点が見える形 (箇条書き・表) へ圧縮して置き換える。文書・スライドを新しく書くときも同じ決まりで書き、資料と照らし合わせる |
| [`marp-slides`](skills/marp-slides/README.md) | Marp でスライドを作り、PDF / HTML / PPTX に書き出す (表紙 + ヘッダー/フッター付きの決まった形) |
| [`pfd`](skills/pfd/README.md) | JSON の仕様から化学プロセスの PFD / P&ID を SVG / PNG / PDF / Excel に描き出す (スライド用の `--slide` モードにも対応) |

使い方の詳しい説明は、表のスキル名のリンク (各スキルのフォルダの `README.md`) にあります。
LLM への指示はそれぞれの `SKILL.md` です。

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

## ライセンス

このキットは [MIT ライセンス](LICENSE) です。同梱している実行ファイルは、それぞれのライセンスに従います。
次の 3 つの zip には、実行ファイルが入っています。
zip を配るときは、中のライセンス文も一緒に配ってください (zip ごと配れば満たせます)。

| zip | 中身 | ライセンス | zip に入れているライセンス文 |
| --- | --- | --- | --- |
| [`apply_patch.zip`](skills/apply-patch/apply_patch.zip) | [openai/codex](https://github.com/openai/codex) の `apply_patch` をビルドしたもの | Apache-2.0 | `LICENSE`・`NOTICE` (codex)、`THIRD_PARTY_LICENSES.txt` (組み込まれた Rust のクレート、Rust 標準ライブラリ、Windows 版の mingw-w64 の CRT と winpthreads) |
| [`marp.zip`](skills/marp-slides/marp.zip) | [Marp CLI](https://github.com/marp-team/marp-cli) の公式の単体版 | MIT | `LICENSE` (Marp CLI)、`THIRD_PARTY_LICENSES.txt` (組み込まれた Node.js と npm パッケージ) |
| [`pfd.zip`](skills/pfd/pfd.zip) | schemdraw-pfd の単体実行ファイル | MIT | `LICENSE` (schemdraw-pfd)、`THIRD_PARTY_LICENSES.txt` (組み込まれた Rust のクレート、Rust 標準ライブラリ) |

- どの zip にも、入手先・版・SHA-256 などを書いた `BUILD_INFO.txt` がある
- apply_patch はビルドのために codex の `Cargo.toml` を絞っているので、そのことも `modifications:` に書いている
  (Apache-2.0 の第 4 条 b。ソースは変更していない)
