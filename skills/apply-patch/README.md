# apply-patch: ファイルの変更をパッチで適用する

LLM にファイル全体を書き直させる代わりに、[codex](https://github.com/openai/codex) の
`apply_patch` 形式のパッチを出させ、まとめて適用します。
[SKILL.md](SKILL.md) で、「ファイルへのあらゆる変更 (修正・新規作成・追記・削除・移動) は、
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
- 適用は [`apply_patch.zip`](apply_patch.zip) に入っている codex-rs の `apply_patch`
  (Windows x64 / Linux x64 用にビルドしたもの。Apache-2.0) で行う。初回に `skills/apply-patch/.bin/` に取り出して使う

LLM への指示は [SKILL.md](SKILL.md) にあります。キット全体の説明は [README](../../README.md) を見てください。
