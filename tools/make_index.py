"""docs/ 直下にライド一覧のトップページ（docs/index.html）を作る。
docs/<YYYY-MM-DD>/summary.json と index.html の <title> を読み、新しい順に並べる。
日付以外のフォルダ（例: docs/compare/）は「その他のページ」として index.html があれば載せる。
"""
import html, json, os, re, sys

docs = sys.argv[1] if len(sys.argv) > 1 else "docs"
rides, others = [], []
for name in sorted(os.listdir(docs), reverse=True):
    d = os.path.join(docs, name)
    page = os.path.join(d, "index.html")
    if not (os.path.isdir(d) and os.path.exists(page)):
        continue
    m = re.search(r"<title>(.*?)</title>", open(page, encoding="utf-8").read(), re.S)
    title = html.unescape(m.group(1).strip()) if m else name
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", name):
        s = {}
        sp = os.path.join(d, "summary.json")
        if os.path.exists(sp):
            s = json.load(open(sp, encoding="utf-8"))
        rides.append((name, title, s))
    else:
        others.append((name, title))

def fmt(s, k, unit, nd=1):
    return f"{s[k]:.{nd}f} {unit}" if k in s else "–"

rows = "\n".join(
    f'<tr><td><a href="{n}/">{html.escape(t)}</a></td><td>{fmt(s,"dist_km","km")}</td>'
    f'<td>{fmt(s,"avg_kmh","km/h")}</td><td>{fmt(s,"wind_mean","m/s")}</td><td>{fmt(s,"r2","",2)}</td></tr>'
    for n, t, s in rides)
other = "".join(f'<li><a href="{n}/">{html.escape(t)}</a></li>' for n, t in others)
out = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ライド × 風 分析</title>
<style>body{{font-family:system-ui,"Hiragino Sans","Yu Gothic",sans-serif;max-width:980px;margin:auto;padding:16px;color:#222}}
table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid #ddd;padding:6px 10px;text-align:right}}
td:first-child,th:first-child{{text-align:left}} .note{{color:#666;font-size:.9em}}</style></head><body>
<h1>ライド × 風 分析</h1>
<p>ロードバイクの走行記録（Bryton）に、気象庁MSMの風（Open-Meteo）を重ねて、向かい風・追い風が速度にどう効いたかを見ています。</p>
<h2>ライド一覧</h2>
<table><tr><th>ライド</th><th>距離</th><th>平均速度</th><th>平均風速(10m)</th><th>回帰 R²</th></tr>
{rows}
</table>
{"<h2>その他のページ</h2><ul>" + other + "</ul>" if other else ""}
<p class="note">プライバシー保護のため、スタート/ゴール地点の周辺は地図・データから除いています。</p>
</body></html>
"""
open(os.path.join(docs, "index.html"), "w", encoding="utf-8").write(out)
print(f"wrote {docs}/index.html: {len(rides)} rides, {len(others)} other pages")
