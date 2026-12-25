#!/usr/bin/env python3
"""風の粒子アニメーション＋時間スライダー＋自転車位置の地図（単一HTML）を作る。

使い方:
  python build_wind_map.py RIDE_WITH_WIND_CSV WIND_GRID_JSON OUT_HTML [--title TITLE]

RIDE_WITH_WIND_CSV: analyze_ride.py が出力する ride_with_wind.csv
WIND_GRID_JSON: Open-Meteo（format=json, 複数地点＝規則格子）のレスポンス配列
"""
import argparse, json
import numpy as np
import pandas as pd


def load_grid(path):
    d = json.load(open(path, encoding="utf-8"))
    lats = sorted({x["latitude"] for x in d}); lons = sorted({x["longitude"] for x in d})
    off = d[0]["utc_offset_seconds"]
    times = ((pd.to_datetime(d[0]["hourly"]["time"]) - pd.Timestamp("1970-01-01")) // pd.Timedelta(seconds=1) - off).tolist()  # pandas 2/3 両対応
    T, NI, NJ = len(times), len(lats), len(lons)
    U = np.zeros((T, NI, NJ)); V = np.zeros((T, NI, NJ))
    for x in d:
        i = lats.index(x["latitude"]); j = lons.index(x["longitude"])
        ws = np.array(x["hourly"]["wind_speed_10m"], float); wd = np.radians(np.array(x["hourly"]["wind_direction_10m"], float))
        U[:, i, j] = -ws * np.sin(wd)  # 風が吹いていく向き（東向き正）
        V[:, i, j] = -ws * np.cos(wd)  # 北向き正
    r = lambda a: np.round(a, 2).tolist()
    return {"lats": lats, "lons": lons, "times": times, "U": r(U), "V": r(V)}


def load_ride(path):
    df = pd.read_csv(path)
    cols = ["unix", "lat", "lon", "speed_ms", "dist_m", "alt_m", "wind_ms", "wind_from", "headwind", "heading", "power_w", "wind_loss_w"]
    df = df[[c for c in cols if c in df]]
    return {
        "t": df.unix.astype(int).tolist(),
        "lat": df.lat.round(5).tolist(), "lon": df.lon.round(5).tolist(),
        "spd": (df.speed_ms * 3.6).round(1).tolist(), "dist": (df.dist_m / 1000).round(2).tolist(),
        "alt": df.alt_m.round(0).astype(int).tolist(),
        "hw": df.headwind.round(2).tolist(),
        "pw": (df.power_w.rolling(6, center=True, min_periods=1).mean().round(0).astype(int).tolist() if "power_w" in df else None),
        "pl": (df.wind_loss_w.rolling(6, center=True, min_periods=1).mean().round(0).astype(int).tolist() if "wind_loss_w" in df else None),
    }


# 風マップの部品。ライドページ（analyze_ride.py）にそのまま埋め込めるよう、CSS は .wm の中だけに効かせる
CSS = r"""<style>
.wm{--ink:#202020;--muted:#77736d;--line:#e1ded8;--panel:rgba(247,247,245,.94);--wsans:"Helvetica Neue",Arial,"Hiragino Sans","Yu Gothic",YuGothic,sans-serif;
 position:relative;height:700px;font:15px/1.5 var(--wsans);color:var(--ink);background:#f7f7f5;box-shadow:0 12px 32px rgba(20,18,15,.10)}
.wm *{box-sizing:border-box;min-width:0}
.wm #map{position:absolute;left:0;right:0;top:0;bottom:132px;height:auto;background:#e9e8e4;box-shadow:none}
.wm .leaflet-tile-pane{filter:grayscale(1) contrast(1.02)}
.wm .leaflet-container{font-family:var(--wsans)}
.wm #wind{position:absolute;left:0;top:0;pointer-events:none}
.wm #legend{position:absolute;z-index:600;right:12px;top:12px;background:var(--panel);padding:10px 12px;font-size:11.5px;line-height:1.5;color:var(--muted);box-shadow:0 12px 32px rgba(20,18,15,.14)}
.wm #legend .bar{width:160px;height:6px;margin:6px 0 3px}
.wm #legend .ticks{display:flex;justify-content:space-between}
.wm #panel{position:absolute;left:0;right:0;bottom:0;height:132px;background:#f7f7f5;border-top:1px solid var(--line);padding:12px 20px;display:grid;grid-template-rows:auto auto;gap:8px}
.wm .row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.wm button,.wm select{font:inherit;font-size:14px;height:40px;margin:0;border-radius:0;border:1px solid var(--line);background:#fff;color:var(--ink);padding:0 14px;cursor:pointer;width:auto}
.wm button:focus-visible,.wm select:focus-visible,.wm input:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.wm #play{min-width:96px;background:var(--ink);color:#fff;border-color:var(--ink);letter-spacing:.06em}
.wm #slider{flex:1;min-width:200px;height:40px;margin:0;accent-color:var(--ink)}
.wm #clock{font-size:24px;font-variant-numeric:tabular-nums;font-weight:300;white-space:nowrap;letter-spacing:.02em}
.wm label{font-size:14px;white-space:nowrap}
.wm .stats{display:flex;gap:22px;flex-wrap:wrap;font-variant-numeric:tabular-nums;font-size:12px;color:var(--muted)}
.wm .stats div{white-space:nowrap}.wm .stats b{font-size:18px;font-weight:400;color:var(--ink)}
.wm .hw-pos{color:#b4493b!important}.wm .hw-neg{color:#3e7a69!important}
@media(max-width:600px){.wm{height:820px}.wm #panel{height:290px}.wm #map{bottom:290px}.wm .stats{gap:10px;font-size:13px}.wm .stats b{font-size:15px}.wm #legend{font-size:11px;padding:6px 8px}.wm #legend .bar{width:120px}.wm #slider{min-width:100%}}
</style>"""

MARKUP = r"""<div class="wm"><div id="map"></div>
<div id="legend">風の線の色＝風速（地上10m）<div class="bar" id="lbar"></div><div class="ticks"><span>0</span><span>1</span><span>2</span><span>3</span><span>4 m/s</span></div>
<div style="margin-top:8px">走った軌跡の色：<span id="tname"></span><div class="bar" id="tbar"></div><div class="ticks" id="tticks"></div></div></div>
<div id="panel">
 <div class="row">
  <button id="play" aria-label="再生">▶ 再生</button>
  <span id="clock">--:--</span>
  <input id="slider" type="range" min="0" value="0" step="1" aria-label="時刻">
  <select id="rate" aria-label="再生速度"><option value="30">×30</option><option value="60" selected>×60</option><option value="120">×120</option><option value="300">×300</option></select>
  <select id="mode" aria-label="軌跡の色分け"><option value="pw">軌跡: 推定出力</option><option value="hw">軌跡: 向かい風/追い風</option><option value="spd">軌跡: 速度</option></select>
  <label><input type="checkbox" id="follow"> 自転車を追う</label>
 </div>
 <div class="stats">
  <div>距離 <b id="sDist">-</b> km</div><div>速度 <b id="sSpd">-</b> km/h</div><div>標高 <b id="sAlt">-</b> m</div>
  <div>風 <b id="sWind">-</b></div><div>向かい風成分 <b id="sHw">-</b> m/s</div>
  <div class="pw">推定出力 <b id="sPw">-</b> W</div><div class="pw">うち風の影響 <b id="sPl">-</b> W</div>
 </div>
</div></div>"""

SCRIPT = r"""<script>
{
const R=__RIDE__, G=__GRID__;
const N=R.t.length, T0=R.t[0];
// ---- 色 ----
const stops=[[0,[59,130,246]],[1,[34,197,194]],[2,[132,204,22]],[3,[250,204,21]],[4,[239,68,68]]];
function wcol(s){if(s<=0)return stops[0][1];for(let k=1;k<stops.length;k++){if(s<=stops[k][0]){const a=stops[k-1],b=stops[k],f=(s-a[0])/(b[0]-a[0]);return a[1].map((v,i)=>Math.round(v+(b[1][i]-v)*f));}}return stops[stops.length-1][1];}
document.getElementById('lbar').style.background='linear-gradient(90deg,'+stops.map(s=>'rgb('+s[1].join(',')+')').join(',')+')';
// ---- 地図 ----
const map=L.map('map',{zoomControl:true,scrollWheelZoom:!document.querySelector('main .wm')});
L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png',{maxZoom:18,attribution:'<a href="https://maps.gsi.go.jp/development/ichiran.html">地理院タイル</a>'}).addTo(map);
const pts=R.lat.map((a,i)=>[a,R.lon[i]]);
// まだ走っていない部分は灰色、走った部分は選んだ項目で色分け
const rdr=L.canvas({padding:0.3});
L.polyline(pts,{color:'#7d8a92',weight:3,opacity:.5,renderer:rdr}).addTo(map);
const MODES={
 pw:{name:'推定出力 W',stops:[[0,[49,54,149]],[60,[69,117,180]],[100,[116,173,209]],[140,[254,224,144]],[180,[244,109,67]],[240,[165,0,38]]],ticks:['0','60','100','140','180','240+'],val:i=>R.pw?R.pw[i]:0},
 hw:{name:'向かい風(赤)/追い風(緑) m/s',stops:[[-1,[26,152,80]],[-0.5,[145,207,96]],[0,[200,200,200]],[0.5,[252,141,89]],[1,[215,48,39]]],ticks:['-1','-0.5','0','+0.5','+1'],val:i=>R.hw[i]},
 spd:{name:'速度 km/h',stops:[[10,[94,79,162]],[17,[50,136,189]],[22,[102,194,165]],[26,[230,245,152]],[30,[253,174,97]],[35,[213,62,79]]],ticks:['10','17','22','26','30','35+'],val:i=>R.spd[i]}};
if(!R.pw){delete MODES.pw;document.querySelector('#mode option[value=pw]').remove();}
let mode=document.getElementById('mode').value;
function mcol(v){const st=MODES[mode].stops;if(v<=st[0][0])return st[0][1];for(let k=1;k<st.length;k++)if(v<=st[k][0]){const a=st[k-1],b=st[k],f=(v-a[0])/(b[0]-a[0]);return a[1].map((x,j)=>Math.round(x+(b[1][j]-x)*f));}return st[st.length-1][1];}
function segCol(i){const v=(MODES[mode].val(i)+MODES[mode].val(Math.min(i+1,N-1)))/2;return 'rgb('+mcol(v).join(',')+')';}
const seg=[];for(let i=0;i<N-1;i++)seg.push(L.polyline([pts[i],pts[i+1]],{color:segCol(i),weight:6,opacity:.95,renderer:rdr,interactive:false}));
let shown=0;
function showTo(k){while(shown<k){seg[shown].addTo(map);shown++;}while(shown>k){shown--;seg[shown].remove();}}
function legendTrail(){const m=MODES[mode];document.getElementById('tname').textContent=m.name;
 document.getElementById('tbar').style.background='linear-gradient(90deg,'+m.stops.map(s=>'rgb('+s[1].join(',')+')').join(',')+')';
 document.getElementById('tticks').innerHTML=m.ticks.map(t=>'<span>'+t+'</span>').join('');}
document.getElementById('mode').addEventListener('change',e=>{mode=e.target.value;seg.forEach((l,i)=>l.setStyle({color:segCol(i)}));legendTrail();});
legendTrail();
const bike=L.circleMarker(pts[0],{radius:9,color:'#fff',weight:3,fillColor:'#202020',fillOpacity:1,pane:'markerPane'}).addTo(map);
map.fitBounds(L.latLngBounds(pts).pad(0.08));
// ---- 風の場 ----
const NI=G.lats.length,NJ=G.lons.length,la0=G.lats[0],lo0=G.lons[0],dla=G.lats[1]-G.lats[0],dlo=G.lons[1]-G.lons[0];
let tNow=T0;
function field(lat,lon){
 let fi=(lat-la0)/dla,fj=(lon-lo0)/dlo; if(fi<0||fj<0||fi>NI-1||fj>NJ-1)return null;
 let ft=0,k=0; const ts=G.times; if(tNow<=ts[0])k=0,ft=0; else if(tNow>=ts[ts.length-1])k=ts.length-2,ft=1; else{while(ts[k+1]<tNow)k++;ft=(tNow-ts[k])/(ts[k+1]-ts[k]);}
 const i=Math.min(Math.floor(fi),NI-2),j=Math.min(Math.floor(fj),NJ-2),a=fi-i,b=fj-j;
 const bil=(A)=>A[i][j]*(1-a)*(1-b)+A[i+1][j]*a*(1-b)+A[i][j+1]*(1-a)*b+A[i+1][j+1]*a*b;
 const u=bil(G.U[k])*(1-ft)+bil(G.U[k+1])*ft, v=bil(G.V[k])*(1-ft)+bil(G.V[k+1])*ft;
 return [u,v];
}
// ---- キャンバス ----
map.createPane('windPane');map.getPane('windPane').style.zIndex=350;map.getPane('windPane').style.pointerEvents='none';
const cv=document.createElement('canvas');cv.id='wind';map.getPane('windPane').appendChild(cv);
const ctx=cv.getContext('2d');
let W=0,H=0,dpr=window.devicePixelRatio||1;
function resize(){L.DomUtil.setPosition(cv,map.containerPointToLayerPoint([0,0]));const s=map.getSize();W=s.x;H=s.y;cv.width=W*dpr;cv.height=H*dpr;cv.style.width=W+'px';cv.style.height=H+'px';ctx.setTransform(dpr,0,0,dpr,0,0);resetParticles();}
let P=[];
function rnd(){return {x:Math.random()*W,y:Math.random()*H,age:Math.floor(Math.random()*80)};}
function resetParticles(){const n=Math.round(W*H/550);P=Array.from({length:n},rnd);trails.width=W*dpr;trails.height=H*dpr;tx.setTransform(dpr,0,0,dpr,0,0);}
const trails=document.createElement('canvas'),tx=trails.getContext('2d');
// 1フレームの移動ピクセル。青〜青緑（〜1 m/s）はほぼ止まり、緑（2 m/s）から速く、黄・赤はさらに速く
const KN=[[0,0.08],[1,0.35],[2,3],[3,7],[4,12]];
const pxs=s=>{if(s>=4)return 12;for(let i=1;i<KN.length;i++)if(s<=KN[i][0]){const a=KN[i-1],b=KN[i];return a[1]+(b[1]-a[1])*(s-a[0])/(b[0]-a[0]);}return 12;};
const NB=16,BW=0.25; // 風速 0.25 m/s 刻みで色分け
const bcol=Array.from({length:NB},(_,i)=>'rgb('+wcol((i+0.5)*BW).join(',')+')');
function step(){
 tx.globalCompositeOperation='destination-in';tx.fillStyle='rgba(0,0,0,0.95)';tx.fillRect(0,0,W,H);tx.globalCompositeOperation='source-over';
 const paths=Array.from({length:NB},()=>new Path2D());
 for(const p of P){const ll=map.containerPointToLatLng([p.x,p.y]);const f=field(ll.lat,ll.lng);
  if(!f||p.age++>90){Object.assign(p,rnd(),{age:0});continue;}
  const sp=Math.hypot(f[0],f[1]),k=sp>0?pxs(sp)/sp:0,nx=p.x+f[0]*k,ny=p.y-f[1]*k,b=Math.min(NB-1,Math.floor(sp/BW));
  paths[b].moveTo(p.x,p.y);paths[b].lineTo(nx,ny);p.x=nx;p.y=ny;
  if(nx<0||ny<0||nx>W||ny>H)Object.assign(p,rnd(),{age:0});}
 tx.lineWidth=2;tx.lineCap='round';for(let i=0;i<NB;i++){tx.strokeStyle=bcol[i];tx.stroke(paths[i]);}
 ctx.clearRect(0,0,W,H);ctx.drawImage(trails,0,0,W,H);
}
map.on('movestart zoomstart',()=>{cv.style.visibility='hidden';});
map.on('moveend zoomend resize',()=>{cv.style.visibility='visible';resize();});
// ---- 時間 ----
const slider=document.getElementById('slider');slider.max=N-1;
const $=id=>document.getElementById(id);
const dirs=['北','北北東','北東','東北東','東','東南東','南東','南南東','南','南南西','南西','西南西','西','西北西','北西','北北西'];
function hhmm(t){const d=new Date((t+9*3600)*1000);return String(d.getUTCHours()).padStart(2,'0')+':'+String(d.getUTCMinutes()).padStart(2,'0');}
let idx=0,lastBgT=-1;
function setIdx(i,fromSlider){idx=Math.max(0,Math.min(N-1,i));const k=idx;tNow=R.t[k];
 bike.setLatLng(pts[k]);showTo(k);if(!fromSlider)slider.value=k;
 $('clock').textContent=hhmm(tNow);$('sDist').textContent=R.dist[k].toFixed(1);$('sSpd').textContent=R.spd[k].toFixed(1);$('sAlt').textContent=R.alt[k];
 const f=field(pts[k][0],pts[k][1]);if(f){const s=Math.hypot(f[0],f[1]);const from=(Math.atan2(-f[0],-f[1])*180/Math.PI+360)%360;$('sWind').textContent=dirs[Math.round(from/22.5)%16]+' '+s.toFixed(1)+' m/s';}
 const h=R.hw[k];const e=$('sHw');e.textContent=(h>0?'+':'')+h.toFixed(2);e.className=h>0.3?'hw-pos':(h<-0.3?'hw-neg':'');
 if(R.pw){$('sPw').textContent=R.pw[k];const l=R.pl[k],el=$('sPl');el.textContent=(l>0?'+':'')+l;el.className=l>3?'hw-pos':(l<-3?'hw-neg':'');}
 if($('follow').checked)map.panTo(pts[k],{animate:false});
 
}
if(!R.pw)document.querySelectorAll('.pw').forEach(e=>e.remove());
slider.addEventListener('input',()=>setIdx(+slider.value,true));
let playing=false,lastTs=0,playT=T0;
slider.addEventListener('change',()=>{playT=R.t[+slider.value];});
$('play').addEventListener('click',()=>{playing=!playing;$('play').textContent=playing?'❚❚ 停止':'▶ 再生';if(playing){if(idx>=N-1)setIdx(0);playT=R.t[idx];}});
function loop(ts){const dt=lastTs?Math.min((ts-lastTs)/1000,0.1):0;lastTs=ts;
 if(playing){playT+=dt*(+$('rate').value);let k=idx;while(k<N-1&&R.t[k+1]<=playT)k++;
  if(k!==idx)setIdx(k);tNow=playT;
  if(k>=N-1){playing=false;$('play').textContent='▶ 再生';}}
 step();requestAnimationFrame(loop);}
resize();setIdx(0);requestAnimationFrame(loop);
}
</script>"""

PAGE = r"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
__CSS__
<style>
html,body{margin:0;height:100%;background:#f7f7f5}
body>.wm{position:fixed;inset:0;height:auto;box-shadow:none}
.wmh{position:fixed;z-index:700;left:58px;top:12px;background:rgba(247,247,245,.94);padding:10px 16px;box-shadow:0 12px 32px rgba(20,18,15,.14);max-width:calc(100% - 70px);font:15px/1.5 "Helvetica Neue",Arial,"Hiragino Sans","Yu Gothic",sans-serif;color:#202020}
.wmh .nav{font-size:11px;letter-spacing:.08em;text-transform:uppercase;margin:0 0 4px;color:#77736d}
.wmh .nav a{color:#77736d;text-decoration:none;margin-right:14px}.wmh .nav a:hover{color:#202020}
.wmh .nav .b{color:#202020;text-transform:none;letter-spacing:0;font-size:13px;font-weight:500}
.wmh h1{font-size:17px;font-weight:400;margin:0;letter-spacing:.02em}
.wmh p.src{margin:2px 0 0;font:italic 12px Georgia,"Times New Roman",serif;color:#77736d}
</style></head><body>
__MARKUP__
<header class="wmh"><p class="nav"><a class="b" href="../">Velo Ride Lab</a><a href="./">← Ride report</a></p><h1>__TITLE__</h1><p class="src">風: Open-Meteo（気象庁MSM・約5km格子・毎時値を時刻補間）地上10m</p></header>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
__SCRIPT__
</body></html>"""


def parts(ride, grid):
    """(CSS, 地図と操作パネルの HTML, スクリプト) を返す。スクリプトは Leaflet 読み込み後に置くこと。"""
    script = (SCRIPT.replace("__RIDE__", json.dumps(load_ride(ride), separators=(",", ":")))
              .replace("__GRID__", json.dumps(load_grid(grid), separators=(",", ":"))))
    return CSS, MARKUP, script


def build(ride, grid, out, title="ライド×風 マップ"):
    css, markup, script = parts(ride, grid)
    html = (PAGE.replace("__CSS__", css).replace("__MARKUP__", markup)
            .replace("__TITLE__", title).replace("__SCRIPT__", script))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("ride"); ap.add_argument("grid"); ap.add_argument("out")
    ap.add_argument("--title", default="ライド×風 マップ")
    a = ap.parse_args()
    print(build(a.ride, a.grid, a.out, a.title))
