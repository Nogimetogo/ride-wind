"""docs/ 直下にライド一覧のトップページ（docs/index.html）を作る。
docs/<YYYY-MM-DD>/summary.json と index.html の <title> を読み、新しい順に並べる。
日付以外のフォルダ（例: docs/compare/）は「Analysis」のカードとして index.html があれば載せる。
見た目は tools/site.css（docs/assets/site.css にコピー）と tools/theme.py。
"""
import html, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import theme  # noqa: E402

docs = sys.argv[1] if len(sys.argv) > 1 else "docs"
theme.install_css(docs)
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
        rides.append((name, title, s, os.path.exists(os.path.join(d, "wind_map.html"))))
    else:
        others.append((name, title))
# compare → course-* の順で見せる
others.sort(key=lambda x: (not x[0].startswith("compare"), x[0]))


def fmt(s, k, nd=1):
    return f"{s[k]:.{nd}f}" if k in s else "–"


COLS = [  # (キー, 見出し, 桁数, 初回クリック時に大きい順か)
    ("dist_km", "距離 km", 1, True), ("moving_h", "移動時間", None, True), ("avg_kmh", "平均 km/h", 1, True),
    ("max_kmh", "最高 km/h", 1, True), ("cad_mean", "ケイデンス rpm", 0, True), ("gain_m", "獲得標高 m", 0, True),
    ("power_mean", "推定出力 W", 0, True), ("nowind_kmh", "無風換算 km/h", 1, True), ("wind_mean", "平均風速 m/s", 1, True),
    ("hw_mean", "向かい風成分 m/s", 2, True), ("wind_time_min", "風の時間差 分", 1, True)]


def cell(s, k, nd):
    v = s.get(k)
    if v is None:
        return '<td data-v="">–</td>'
    if nd is None:  # 時間 h → h:mm
        m = round(v * 60)
        return f'<td data-v="{v}">{m // 60}:{m % 60:02d}</td>'
    return f'<td data-v="{v}">{v:.{nd}f}</td>'


trs = []
for n, t, s, has_map in rides:
    date = n[:10].replace("-", ".")
    start = (s.get("start_jst") or "")[11:16]
    bike = s.get("bike", "")
    bike_s = " ".join(bike.split()[:2]).title() if bike else "–"
    links = f'<a href="{n}/">{date}</a>' + (f' <a class="wm" href="{n}/wind_map.html" title="風マップ">風</a>' if has_map else "")
    trs.append(f'<tr><td class="rk"></td><td data-v="{n}">{links}</td><td data-v="{start}">{start or "–"}</td>'
               + "".join(cell(s, k, nd) for k, _, nd, _ in COLS)
               + f'<td data-v="{html.escape(bike)}" title="{html.escape(bike)}">{html.escape(bike_s)}</td></tr>')
ths = ('<th class="rk">#</th><th data-k="s" data-desc="1" aria-sort="descending">日付</th><th data-k="s">開始</th>'
       + "".join(f'<th data-k="n"{" data-desc=1" if d else ""}>{h.split(" ")[0]}<small>{" ".join(h.split(" ")[1:])}</small></th>' for _, h, _, d in COLS)
       + '<th data-k="s">自転車</th>')
SORT_JS = r"""<script>
{const t=document.getElementById('rank'),b=t.tBodies[0],hs=[...t.tHead.rows[0].cells];
function num(){[...b.rows].forEach((r,i)=>{r.cells[0].textContent=i+1;r.classList.toggle('top',i<3)})}
function sort(h,dir){const i=hs.indexOf(h),isN=h.dataset.k==='n';
 const rows=[...b.rows].sort((x,y)=>{const a=x.cells[i].dataset.v,c=y.cells[i].dataset.v;
  if(a===''&&c!=='')return 1;if(c===''&&a!=='')return -1;
  const r=isN?(+a)-(+c):a.localeCompare(c);return dir==='descending'?-r:r});
 rows.forEach(r=>b.appendChild(r));hs.forEach(x=>{if(x!==h)x.removeAttribute('aria-sort')});h.setAttribute('aria-sort',dir);
 [...b.rows].forEach(r=>[...r.cells].forEach((c,j)=>c.classList.toggle('on',j===i)));num()}
hs.forEach(h=>{if(!h.dataset.k)return;h.tabIndex=0;
 const go=()=>{const cur=h.getAttribute('aria-sort');sort(h,cur?(cur==='descending'?'ascending':'descending'):(h.dataset.desc?'descending':'ascending'))};
 h.addEventListener('click',go);h.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();go()}})});
sort(hs[1],'descending');}
</script>"""
feat = []
for i, (n, t) in enumerate(others):
    feat.append(f'<a class="card" href="{n}/"><div class="ph t{i % 3 + 1}"><span class="num">{i + 1:02d}</span>'
                f'<span class="cap">{html.escape(t)}</span></div></a>')

HERO_JS = r"""<script>
(()=>{const c=document.getElementById('flow'),x=c.getContext('2d');let W,H,P=[],t=0;const dpr=Math.min(devicePixelRatio||1,2);
const still=matchMedia('(prefers-reduced-motion: reduce)').matches;
function rs(){W=c.clientWidth;H=c.clientHeight;c.width=W*dpr;c.height=H*dpr;x.setTransform(dpr,0,0,dpr,0,0);x.fillStyle='#1b1b1a';x.fillRect(0,0,W,H);
 P=Array.from({length:Math.round(W*H/2600)},()=>({x:Math.random()*W,y:Math.random()*H,a:Math.random()*80}));}
const f=(px,py)=>Math.sin(px*.0022+t*.00025)*.7+Math.cos(py*.0035-t*.0002)*.5+Math.sin((px+py)*.001)*.4;
function step(){t++;x.fillStyle='rgba(27,27,26,.08)';x.fillRect(0,0,W,H);x.lineWidth=1;
 for(const p of P){const a=f(p.x,p.y)*.9,sp=1.1+Math.sin(p.y*.01)*.4,nx=p.x+Math.cos(a)*sp*1.6+.9,ny=p.y+Math.sin(a)*sp*.6;
  x.strokeStyle='rgba(235,232,225,'+(.14+.32*Math.abs(Math.sin(p.a*.1)))+')';x.beginPath();x.moveTo(p.x,p.y);x.lineTo(nx,ny);x.stroke();
  p.x=nx;p.y=ny;p.a++;if(p.x>W||p.y<0||p.y>H||p.a>140){p.x=Math.random()*W*.3-20;p.y=Math.random()*H;p.a=0;}}
 if(!still)requestAnimationFrame(step);}
addEventListener('resize',rs);rs();if(still){for(let i=0;i<160;i++)step();}else step();})();
</script>"""

out = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{theme.SITE} — ライド × 風 分析</title>
<meta name="description" content="ロードバイクの走行記録に気象庁MSMの風を重ねて、向かい風・追い風が速度にどう効いたかを見る分析。">
{theme.head("")}
</head><body>
{theme.header("", "Rides")}
<section class="hero"><canvas id="flow" aria-hidden="true"></canvas>
<div class="copy"><h1>Ride × Wind</h1><p>Cycling logs × JMA wind model — {len(rides)} rides.</p></div>
<span class="scroll">Scroll ↓</span></section>
<main class="page wide">
<p class="lead">ロードバイクの走行記録（Bryton）に、気象庁MSMの風（Open-Meteo）を重ねて、向かい風・追い風が速度と推定出力にどう効いたかを見ています。</p>
{'<h2>Analysis</h2><div class="cards">' + "".join(feat) + "</div>" if feat else ""}
<h2>Rides</h2>
<p class="note">見出しをクリックすると並べ替え（もう一度で逆順）。# は並べ替えた順位です。</p>
<div class="tw"><table id="rank" class="rank"><thead><tr>{ths}</tr></thead><tbody>
{chr(10).join(trs)}
</tbody></table></div>
<p class="note">移動時間・平均速度は 2 m/s 以上で動いていた時間で計算。最高速度は5秒サンプルの3点平均の最大。獲得標高はサイコンの標高を平滑化した上りの累積。推定出力・無風換算はパワーメーターではなく物理モデルの推定値（各ライドのページ参照）。風は地上10mの気象庁MSM、向かい風成分は自転車の高さ補正後で正＝向かい風。風の時間差は正＝風で遅れた分。プライバシー保護のため、スタート/ゴール地点の周辺は地図・データから除いています。</p>
</main>
{theme.footer()}
{HERO_JS}
{SORT_JS}
</body></html>
"""
open(os.path.join(docs, "index.html"), "w", encoding="utf-8").write(out)
print(f"wrote {docs}/index.html: {len(rides)} rides, {len(others)} other pages")
