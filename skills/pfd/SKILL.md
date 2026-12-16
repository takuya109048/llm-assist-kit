---
name: pfd
description: 化学プロセスの PFD (プロセスフロー図) / P&ID を頼まれたら、JSON の仕様を作り、同梱の pfd (Rust 版) で SVG / PNG / PDF / Excel に描き出すコマンドを示す
---
### いつ使うか

化学プロセス・プラント設備の PFD (プロセスフロー図) や P&ID の作成・修正・改訂を頼まれたとき、またはスライドに載せるプロセスフロー図を作るとき。
機器と配管のつながりを JSON に書けば、配置・配管・交差は同梱の `pfd` が自動で決めます (座標の計算や SVG の手書きはしません)。

### 作業の流れ

1. ユーザーの説明から、機器・流れ・ユーティリティ・計器を整理します。曖昧な点は推測で補い、作図の案内と一緒に解釈を短く伝えます (質問で止めるのは図が成り立たないときだけ)。
2. JSON の仕様ファイル (例: `pfd/process.json`) を、ほかのファイルと同じ方法 (apply-patch スキルがあればそのパッチ) で作成・更新します。
3. 続けて、図を描き出すコマンドをユーザーに示します。出力形式は `-o` の拡張子で決まります (`.svg` / `.png` / `.pdf` / `.xlsx`、既定は `pfd.svg`)。`.xlsx` は Excel の図形として編集できます。

```powershell
python ${CTX} run -- python ${SKILL_DIR}/run.py "pfd/process.json" -o "pfd/process.svg"
```

- 関数を登録済みの環境では、`pfd "pfd/process.json" -o "pfd/process.svg"` でも同じです (実行結果をチャットに貼り返してもらうときは `python ${CTX} run -- ...` を使います)。
- `pfd` 関数が見つからないと言われたら、キットのフォルダで `powershell -ExecutionPolicy Bypass -File .\install.ps1` を実行して PowerShell を開き直すか、上の `python ${SKILL_DIR}/run.py` を使うよう案内してください。
- ポート名やパラメータを確かめたいときは、次のコマンドの実行を依頼できます。

```powershell
python ${CTX} run -- python ${SKILL_DIR}/run.py --list-elements
python ${CTX} run -- python ${SKILL_DIR}/run.py --describe valve
```

4. エラー (`elements[3] (FV-201): ...` のように場所が出ます) や警告 (`warning: ...`) が貼られたら、JSON を直すパッチと再実行のコマンドを出します。

### JSON 仕様

```json
{
  "elements": [
    {"id": "TK-1", "type": "vertical_drum", "desc": "原料タンク"},
    {"id": "P-1", "type": "pump", "desc": "原料ポンプ"},
    {"id": "E-1", "type": "heat_exchanger", "desc": "原料加熱器"},
    {"id": "STM", "type": "utility", "params": {"text": "STM"}},
    {"id": "OUT", "type": "connector", "params": {"text": "反応工程へ"}},
    {"id": "FIC-1", "type": "instrument", "params": {"function": "FIC", "number": "1", "mount": "dcs"}}
  ],
  "connections": [
    {"from": "TK-1.bottom", "to": "P-1.in"},
    {"from": "P-1.out", "to": "E-1.tube_in", "inline": [{"type": "valve", "id": "FV-1", "params": {"kind": "control"}}]},
    {"from": "E-1.tube_out", "to": "OUT.tail"},
    {"from": "STM.out", "to": "E-1.shell_in"},
    {"from": "FIC-1.s", "to": "FV-1.signal", "type": "signal"}
  ]
}
```

- 接続は `"機器ID.ポート名"`。書き順は結果に影響しません (`"layout": "order"` にすると書いた順)。
- 要素のキー: `id`・`type`・`desc` (仕様欄。改行は `\n`)・`params`、任意で `level` (段)・`elevation`。`kind` などは必ず `params` の中に書きます。
- `id` は `P-101` の形式 (`_` で始まる `id` は自動生成用のため不可)。
- 接続の `type`: `pipe` (既定) / `utility` (蒸気・冷却水等) / `signal` (計装信号の破線) / `instrument` (計器への細線)。
- 還流・リサイクルには `"recycle": true` を付けます。
- 弁・オリフィス・ストレーナーなどは独立した機器にせず、配管の `inline` に書きます (`"valve"` または `{"type": "valve", "id": "...", "params": {...}}`)。`id` を付けたインライン機器は接続先にもできます。
- 1 つのポートに複数の配管をつなぐと分岐 (自動主管) が入ります。1 つのポートは出る側か入る側の一方にしか使えません。計器への線は配管のポートから計器へ向けて書きます (`{"from": "K-1.out", "to": "PI-1.s", "type": "instrument"}`)。
- 工程の入口・出口は `connector` (入口は `tip` から、出口は `tail` へ)。ユーティリティ供給は `utility` (`text` に `STM`・`N2`・`CWS` 等) の `out` から。

### 機器とポート

- `pump` / `compressor` / `blower`: `in`, `out`。`centrifuge`: `in`, `out`, `solids`。
- `valve`: `kind` = `gate` / `globe` / `ball` / `butterfly` / `three_way` / `control` / `check`。`in`, `out` (`three_way` は `branch`、`control` は `signal` も)。
- inline 用: `strainer` / `steam_trap` / `static_mixer` / `orifice` (`tap` は計器へ): `in`, `out`。`safety_valve`: `in` (下), `out`。`ejector`: `motive`, `suction`, `out`。
- `vertical_drum` (槽) / `column` (充填塔。`beds` で充填層数): `top`, `bottom`, 上鏡板 `n0..`, 下鏡板 `s0..` (左から), 側面 `w0..`・`e0..` (下から), `w_high` / `w_mid` / `w_low` 等。大きさは `width`, `height`。
- `reactor` (撹拌槽) / `tank` (貯槽): 槽と同じポート (`reactor` は `top` なし。`jacket: true` で `jacket_in`, `jacket_out`)。
- `horizontal_drum`: `w`, `e`, `n0..`, `s0..`, `n_mid`, `s_mid`。大きさは `length`, `diameter`。
- `cyclone`: `in`, `gas_out`, `solids`。`furnace` (加熱炉): `in`, `out`, `fuel`, `flue`。
- `heat_exchanger`: `tube_in`, `tube_out`, `shell_in`, `shell_out` (`shell_in_s`, `shell_out_n` も)。`orientation: "vertical"` で縦置き。
- `plate_heat_exchanger`: `in1` → `out1`, `in2` → `out2`。`air_cooler`: `in`, `out`。
- `filter_housing`: `in`, `out`, `vent`, `drain`。
- `instrument`: `function` (`FIC`, `PI`, `LIC` 等), `number`, `mount` (`field` / `dcs`)。ポートは `n`, `s`, `e`, `w`。
- `tee`: 配管の分岐点 (`"arms": "auto"` または `arms` 省略で `in` / `out` / `p` につなぐと 4 向き・十字・主管を自動最適化。向き指定は `"wen"` 等)。`connector`: `text`, `point` (`right` / `left`)、ポートは `tip`, `tail`。`utility`: `text`, `point`, `lead`、ポートは `out`。`header`: 主管と枝管 (`branches`, `branch_elements`)。
- 全機器共通パラメータ: `rotation` (`0` / `90` / `180` / `270`), `mirror` (`true` / `false`)。
- 標準にない機器は `custom_elements` で定義できます: `{"name", "width", "height", "shapes": [{"type": "polyline", "points": [[x, y], ...], "closed": true} | {"type": "ellipse", "cx", "cy", "rx", "ry"} | {"type": "rect", "x0", "y0", "x1", "y1"}], "ports": {"in": {"side": "W", "offset": 1}}}` (整数グリッド、原点左下、`offset` は N/S なら左端から・E/W なら下端から)。

### 改訂と凍結

- 既存の図の配置を保って変更するときは、`elements` / `connections` を書き換えず `revisions` に足します: `[{"id": "R1", "note": "説明", "remove": ["V-1", {"from": "A.out", "to": "B.in"}], "change": [{"id": "V-2", "params": {"kind": "globe"}}], "elements": [...], "connections": [...]}]`。
- 比較や色分けのオプション: `--revision base` / `--revision R1`、`--highlight all | latest | none`、`--since R2`。
- 確定した配置を固定するときは `--freeze <同じJSON>` で凍結します。

### スライドに貼る (marp-slides スキルとの連携)

スライド用の PFD を作るときは、SVG を手書きせず **`--slide` モードで `slides/assets/<図の名前>.svg` へ書き出して** スライドに貼ります。

- レイアウトに合わせてモードを選びます:
  - 全面 (`<!-- _class: image -->`): `--slide full` (12.3 × 5.3 in)
  - テキストの横 (`<!-- _class: image-right -->` / `image-left`): `--slide half` (6.0 × 5.3 in)
- 枠・仕様欄 (`desc`)・改訂凡例は自動で省かれ、機器もスライド向けに詰めて配置されます。書き出した SVG は `slidepptx` で PowerPoint の図形グループになり、そのまま編集できます。
- スライドの Markdown と PFD の JSON をパッチで作り、同じブロックの最後または直後のコマンドで SVG を生成してから `slidepdf` / `slidepptx` で書き出します。

```powershell
python ${CTX} run -- python ${SKILL_DIR}/run.py "slides/assets/process.json" --slide full -o "slides/assets/process.svg"
```

- `slide: ... shrunk to ... pt` の警告が出て文字が小さくなりすぎるときは、`--slide full` に広げる、図を工程ごとに分ける、または `--fontsize` を調整する案を伝えます。

### 図の質と時間

- 機器が多い (20 以上) と時間がかかります。長引くときは主要機器に `level` (`0` = 最下段、ポンプは `0`) を書いて段を固定します。
- 曲がりや交差が多いときは、ノズルの位置・`recycle`・`level` を見直します。
