# ほかのツールが書き出した SVG

`editable_pptx.py` が、このキットの見本 (`examples/svg/`) の書き方だけでなく、ほかのツールが
書き出す SVG の癖にも対応できるかを確かめるための SVG です
(`tests/test_marp_svg_corpus.py` で、どれも画像ではなく図形になることを確かめます)。

- `mpl-*.svg`: matplotlib 3 が書き出したもの (`svg.fonttype` は `none`、`mpl-paths` だけ `path`)。
  折れ線・棒・散布図・円グラフ。軸の範囲の `clip-path`、`<use>` で置く印、文字を形にしたもの
- `mermaid-*.svg`: Mermaid 11 が書き出したもの (`-html` は `htmlLabels: true` で、ラベルが
  `foreignObject` の HTML)。流れ図・シーケンス図・クラス図・状態遷移図・円グラフ・ガント・マインドマップ
- `inkscape-style.svg`・`figma-style.svg`・`drawio-style.svg`・`illustrator-style.svg`: それぞれのツールの
  書き出しの癖 (名前空間・mm の大きさ・`switch` と `foreignObject`・Figma の影の `filter`・
  CDATA の `<style>` など) をまねて手で書いたもの

見比べるときは `python tools/svg_pptx_preview.py tests/svg_corpus/*.svg -o .build/corpus` を使います。
