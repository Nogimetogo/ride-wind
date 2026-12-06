#!/usr/bin/env bash
# 公開用リポジトリの中身を作る: bash tools/build_public.sh <出力先> [半径m]
# ride-wind/ の元データ（自宅周辺を含む）からプライバシーゾーンを除いたデータを作り、分析し直して docs/ を生成する。
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"; OUT="$1"; R="${2:-500}"
mkdir -p "$OUT"
cp "$SRC/analyze_ride.py" "$SRC/README.md" "$OUT/"
mkdir -p "$OUT/tools"; cp "$SRC"/tools/*.py "$SRC"/tools/*.sh "$SRC"/tools/*.css "$OUT/tools/"
for d in "$SRC"/data/*/; do
  day="$(basename "$d")"; mkdir -p "$OUT/data/$day"
  ZARG=(); [ -f "$SRC/private/zones.csv" ] && ZARG=(--zones "$SRC/private/zones.csv")
  python3 "$SRC/tools/privacy_trim.py" "$d/ride.csv" "$OUT/data/$day/ride.csv" --radius "$R" "${ZARG[@]}"
  find "$d" -maxdepth 1 -type f ! -name ride.csv -exec cp {} "$OUT/data/$day/" \;
  title="$(grep -o '<title>[^<]*' "$SRC/docs/$day/index.html" 2>/dev/null | sed 's/<title>//' || true)"
  python3 "$OUT/analyze_ride.py" "$OUT/data/$day/ride.csv" "$OUT/data/$day/wind_open-meteo.csv" "$OUT/docs/$day" --title "${title:-$day ライド × 風}"
done
# 複数ライド比較（あれば）: compare_rides.py <dataディレクトリ> <出力ディレクトリ>
if [ -f "$OUT/tools/compare_rides.py" ]; then
  python3 "$OUT/tools/compare_rides.py" "$OUT/data" "$OUT/docs/compare"
fi
# 同じコースの区間タイム比較（tools/course_splits.py で元データから作成済みのページ。区間集計のみで位置情報なし）
cp "$SRC"/tools/*.html "$OUT/tools/" 2>/dev/null || true
[ -d "$SRC/courses" ] && cp -r "$SRC/courses" "$OUT/"
for d in "$SRC"/docs/course-*/; do
  [ -d "$d" ] || continue
  mkdir -p "$OUT/docs/$(basename "$d")"; cp "$d"/index.html "$d"/splits.csv "$d"/splits.json "$OUT/docs/$(basename "$d")/"
done
# 出発前カード（最新の羽村往復の記録からコース形状を作る。位置はプライバシーゾーンを除く）と、消費側の集計
if [ -f "$OUT/docs/course-hamura/splits.json" ]; then
  PDAY="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['rides'][-1]['day'][:10])" "$OUT/docs/course-hamura/splits.json")"
  ZARG=(); [ -f "$SRC/private/zones.csv" ] && ZARG=(--zones "$SRC/private/zones.csv")
  python3 "$OUT/tools/plan_page.py" "$SRC/data/$PDAY/ride.csv" "$OUT/docs/plan" --radius "$R" --docs "$OUT/docs" "${ZARG[@]}"
fi
python3 "$OUT/tools/training_page.py" "$OUT/docs"
touch "$OUT/docs/.nojekyll"
python3 "$OUT/tools/make_index.py" "$OUT/docs"
