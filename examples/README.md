# 取得例

`ctx.py` で擬似プロジェクトを取得した実例です。スキルはキットの [`skills/`](../skills/) (プロジェクトの外) にあるものを使い、
キットは `C:/tools/llm-assist-kit` に置いたものとして表しています (実際の場所はマシンごとに違う)。

| パス | 内容 |
| --- | --- |
| [`sample-project/`](sample-project/) | 取得元の擬似プロジェクト(Python の ToDo CLI + 簡易 Web ビューア) |
| [`sample-context.md`](sample-context.md) | 実際に取得したコンテキスト(クリップボードに入る内容そのもの) |
| [`sample-llm-answer.md`](sample-llm-answer.md) | LLM の回答の例(apply-patch スキルに従った、パッチを適用する PowerShell コマンド入り) |
| [`sample-run-result.md`](sample-run-result.md) | その回答のパッチを `ctx.py run` 経由で `--dry-run` した結果(LLM に貼り返す内容そのもの) |
| [`marp-slides-example.pptx`](marp-slides-example.pptx) | marp-slides スキルの見本 [`example.md`](../skills/marp-slides/example.md) (表紙と全レイアウト) を、文字・表・図を PowerPoint で編集できる形で書き出した PPTX |

## 取得コマンド

```powershell
cd examples/sample-project
python C:\tools\llm-assist-kit\ctx.py          # (関数を登録していれば ctx だけ)
```

## 対象ファイルの確認 (`--list`)

```text
PS> ctx --list
       9 tok  .gitignore
     270 tok  AGENTS.md
      23 tok  config/stage/prod.local.toml
      19 tok  docs/draft10.md
      22 tok  docs/TODO.md
      20 tok  keep.bak
      80 tok  pyproject.toml
      75 tok  README.md
      19 tok  src/todo/__init__.py
     293 tok  src/todo/cli.py
     156 tok  src/todo/models.py
      19 tok  src/todo/scratch_a.py
     300 tok  src/todo/storage.py
      33 tok  tests/fixtures/tmp
     180 tok  tests/test_storage.py
     100 tok  web/app.js
      49 tok  web/index.html
       skill  apply-patch  (C:/tools/llm-assist-kit/skills/apply-patch/SKILL.md)
       skill  compress-doc  (C:/tools/llm-assist-kit/skills/compress-doc/SKILL.md)
       skill  marp-slides  (C:/tools/llm-assist-kit/skills/marp-slides/SKILL.md)
       skill  pfd  (C:/tools/llm-assist-kit/skills/pfd/SKILL.md)

17 ファイル / スキル 4 / 推定 25,984 トークン
```

## `.ctxignore` の全パターン

[`sample-project/.ctxignore`](sample-project/.ctxignore) は、使えるパターンをすべて 1 回ずつ使い、
各パターンに「除外されるファイル」と「似ているが出力に入るファイル」を用意しています。

| # | パターン | 意味 | 除外される | 出力に入る |
| --- | --- | --- | --- | --- |
| 1 | `*.bak` | ベース名へのグロブ(どの階層にもマッチ) | `src/todo/cli.py.bak` | |
| 2 | `!keep.bak` | 否定: 除外したものを含め直す | | `keep.bak` |
| 3 | `tmp/` | 末尾 `/` はディレクトリだけ(どの階層でも) | `web/tmp/cache.js` | `tests/fixtures/tmp`(ファイル) |
| 4 | `/TODO.md` | 先頭 `/` はルート直下だけ | `TODO.md` | `docs/TODO.md` |
| 5 | `config/*.local.toml` | 途中に `/` があるとルートからのパス。`*` は `/` をまたがない | `config/dev.local.toml` | `config/stage/prod.local.toml` |
| 6 | `docs/internal/` | パス指定のディレクトリ | `docs/internal/meeting-notes.md` | |
| 7 | `!docs/internal/public.md` | 除外したディレクトリの中は `!` でも含め直せない(git と同じ) | `docs/internal/public.md` | |
| 8 | `web/**/generated.js` | `**` は 0 個以上のディレクトリ | `web/generated.js`<br>`web/lib/generated.js` | |
| 9 | `docs/draft?.md` | `?` は任意の 1 文字 | `docs/draft1.md` | `docs/draft10.md` |
| 10 | `scratch[0-9].py` | `[...]` は文字クラス(`[!...]` で否定) | `src/todo/scratch1.py` | `src/todo/scratch_a.py` |
| 11 | `\#memo.txt` | `\` で先頭の `#` や `!` を文字として扱う | `#memo.txt` | |
| | `# ...` / 空行 | コメントと空行は無視 | | |

`.ctxignore` 以外の理由で本文に入らないファイル:

| ファイル | 理由 |
| --- | --- |
| `.ctxignore` | 設定ファイル |
| `.env.example` | 既定の秘密情報パターン `.env.*` |
| `assets/logo.png` | 既定の画像パターン `*.png` |

効くのは取得するフォルダ直下の `.ctxignore` だけです (サブフォルダの `.ctxignore` は読みません)。

## スキルとスクリプト実行の流れ

[`sample-context.md`](sample-context.md) の「# スキル」欄に、キットのスキル (`apply-patch`・`compress-doc`・`marp-slides`) の
`SKILL.md` が入っています。`${SKILL_DIR}` と `${CTX}` は実際のパス (`C:/tools/llm-assist-kit/...`) に置き換わっているので、
LLM はそのまま実行できるコマンドを示せます。スキルのスクリプトはプロジェクトの外にあるので、ツリーやソースコード欄には入りません。

チャットでのやり取り:

1. ユーザー: `ctx` でコピーしたコンテキストを貼り、「TaskStore にタスクを削除する機能を追加して」と依頼
2. LLM: apply-patch スキルに従い、パッチを埋め込んだ PowerShell コマンドを 1 つのコードブロックで出す
   (回答の実例: [`sample-llm-answer.md`](sample-llm-answer.md))
3. ユーザー: そのブロックをプロジェクトのフォルダの PowerShell に貼って実行 → パッチが適用され、結果がクリップボードに入る
4. ユーザー: 結果をチャットに貼るか、そのまま次の依頼をする (貼らなければ、LLM は適用済みとして続ける)

[`sample-run-result.md`](sample-run-result.md) は、擬似プロジェクトを書き換えないように、その回答のパッチを
`--dry-run` で確かめた結果です。

```powershell
cd examples/sample-project
python C:\tools\llm-assist-kit\ctx.py run -- python C:/tools/llm-assist-kit/skills/apply-patch/apply.py -f ../sample-llm-answer.md --dry-run
```

## 例の更新

`tests/test_example.py` で次を確かめています。

- `sample-context.md` / `sample-run-result.md` / 上の `--list` の例が、実際の出力と一致する
- 上の表のとおりに含まれる / 除外される。`.ctxignore` の全パターンにテストケースがある
- 回答のパッチを擬似プロジェクトのコピーに実際に適用すると、擬似プロジェクトのテストが通る

出力形式を意図して変えたときは、次で作り直してください。

```bash
CTX_UPDATE_EXAMPLE=1 pytest tests/test_example.py
```
