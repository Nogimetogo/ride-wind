# コース定義（区間タイム比較）

同じコースを繰り返し走ったライドを、チェックポイント区間ごとの走行時間で比較するページを作る。

```
python3 tools/course_splits.py ../ride-wind-work/all_rides courses/hamura.json docs/course-hamura
```

- `courses/<id>.json` … チェックポイント（往路の順）と折り返し地点の緯度経度、判定半径（m）。復路は同じCPを逆順にたどる。
- 出発→CP…→折り返し→…CP→到着 をすべて順に通り、出発と到着が2km以内のライドだけを対象にする。
- 区間タイム = 走行時間（前後どちらかが1 m/s以上・間隔15秒以内）。CP半径内の停車は「休憩」、それ以外は「途中停車」。
- 区間距離が全ライドの中央値より5%以上長い区間は「寄り道」とみなし、ベスト・平均から除く（ページ側で判定）。
- 出力（index.html / splits.csv / splits.json）は区間集計だけで位置情報を含まないので、元データ（自宅周辺を含む）から作ったものをそのまま公開する。`tools/build_public.sh` が docs/course-*/ をコピーする。
- ページの見た目は `tools/course_page.html`（データを埋め込むテンプレート）。
