#!/usr/bin/env python3
"""ライド記録に風（Open-Meteo / JMA MSM）を重ねて分析し、静的HTMLレポートを出力する。

使い方:
  python analyze_ride.py RIDE_CSV WIND_CSV OUT_DIR [--title TITLE] [--height-factor 0.65]
                         [--mass KG] [--cda M2] [--crr C]（省略時は走行日で BIKES を選ぶ） [--rho 1.225]

RIDE_CSV: 先頭行 "# start_unix=<UNIX秒>"、列 t_sec,lat,lon,speed_ms,dist_m,cadence,alt_m,temp_c
WIND_CSV: Open-Meteo の format=csv 出力（複数地点・hourly wind_speed_10m / wind_direction_10m）
"""
import argparse, io, json, math, os, re
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import sys as _sys
_sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
import theme
theme.mpl_style()

for f in ["IPAGothic", "Noto Sans CJK JP", "Yu Gothic", "Meiryo", "Hiragino Sans"]:
    if any(f == x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = f
        break

JST = 9 * 3600


def load_ride(path):
    with open(path, encoding="utf-8") as fh:
        first = fh.readline()
    start = int(re.search(r"start_unix=(\d+)", first).group(1))
    df = pd.read_csv(path, comment="#")
    df["unix"] = start + df.t_sec
    return df


def load_wind(path):
    text = open(path, encoding="utf-8").read().strip()
    meta_txt, data_txt = re.split(r"\n\s*\n", text, maxsplit=1)
    meta = pd.read_csv(io.StringIO(meta_txt))
    data = pd.read_csv(io.StringIO(data_txt))
    data.columns = ["location_id", "time", "ws", "wd"]
    off = int(meta.utc_offset_seconds.iloc[0])
    data["unix"] = (pd.to_datetime(data.time) - pd.Timestamp("1970-01-01")) // pd.Timedelta(seconds=1) - off  # pandas 2/3 両対応
    return meta, data


def bearing(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(lon2 - lon1)
    x = np.sin(dl) * np.cos(p2)
    y = np.cos(p1) * np.sin(p2) - np.sin(p1) * np.cos(p2) * np.cos(dl)
    return (np.degrees(np.arctan2(x, y)) + 360) % 360


def attach_wind(df, meta, wind, height_factor):
    # 各サンプルに最寄りの気象格子点（location_id）を割り当て
    mlat, mlon = meta.latitude.values, meta.longitude.values
    lat, lon = df.lat.values, df.lon.values
    d2 = (lat[:, None] - mlat[None, :]) ** 2 + ((lon[:, None] - mlon[None, :]) * math.cos(math.radians(lat.mean()))) ** 2
    loc = meta.location_id.values[d2.argmin(1)]
    df["wind_loc"] = loc
    # u,v 成分で時間補間（風向の 359→1 度問題を避ける）
    wind = wind.copy()
    rad = np.radians(wind.wd)
    wind["u"] = -wind.ws * np.sin(rad)  # 風が吹いていく向きの東西成分
    wind["v"] = -wind.ws * np.cos(rad)
    u = np.empty(len(df)); v = np.empty(len(df))
    for lid, g in wind.groupby("location_id"):
        m = loc == lid
        if m.any():
            u[m] = np.interp(df.unix.values[m], g.unix, g.u)
            v[m] = np.interp(df.unix.values[m], g.unix, g.v)
    df["wind_ms"] = np.hypot(u, v)
    df["wind_from"] = (np.degrees(np.arctan2(-u, -v)) + 360) % 360
    # 進行方位: 前後 ~50m 離れた点から計算
    dist = df.dist_m.values
    i0 = np.searchsorted(dist, dist - 25).clip(0, len(df) - 1)
    i1 = np.searchsorted(dist, dist + 25).clip(0, len(df) - 1)
    df["heading"] = bearing(lat[i0], lon[i0], lat[i1], lon[i1])
    # 向かい風成分（正=向かい風, 負=追い風）。自転車の高さ補正あり
    df["headwind_10m"] = df.wind_ms * np.cos(np.radians(df.wind_from - df.heading))
    df["headwind"] = df.headwind_10m * height_factor
    df["crosswind"] = df.wind_ms * height_factor * np.sin(np.radians(df.wind_from - df.heading))
    return df


G = 9.81

# 走行日（JST）で使う自転車ごとの仮定値。from 以降のライドに適用（新しい順に並べる）。
# mass = 乗員＋自転車＋装備の総重量 kg
BIKES = [
    {"from": "2026-10-17", "name": "PINARELLO F5 105 Di2", "mass": 72.5, "cda": 0.32, "crr": 0.004},
    {"from": "0000-00-00", "name": "GIANT ESCAPE RX DISC", "mass": 75.0, "cda": 0.40, "crr": 0.005},
]


def bike_for(date_jst):
    for b in BIKES:
        if date_jst >= b["from"]:
            return b
    return BIKES[-1]


def power_model(v, w, grade, p):
    """推定出力 W。v=対地速度 m/s, w=向かい風成分 m/s（正=向かい風）, grade=勾配（比）。
    P = 1/2·ρ·CdA·(v+w)·|v+w|·v + Crr·m·g·v + m·g·grade·v（駆動損失なし）"""
    rel = v + w
    return 0.5 * p["rho"] * p["cda"] * rel * np.abs(rel) * v + p["crr"] * p["mass"] * G * v + p["mass"] * G * grade * v


def solve_speed(P, w, grade, p, lo=0.1, hi=30.0):
    """出力 P（W）・向かい風 w・勾配で出る速度 m/s を二分法で解く（配列可）。"""
    P = np.asarray(P, float); w = np.broadcast_to(w, P.shape); grade = np.broadcast_to(grade, P.shape)
    a = np.full(P.shape, lo); b = np.full(P.shape, hi)
    for _ in range(60):
        m = (a + b) / 2
        f = power_model(m, w, grade, p) - P
        a = np.where(f < 0, m, a); b = np.where(f < 0, b, m)
    return (a + b) / 2


def add_power(df, p):
    """各点の推定出力・無風時の出力・風によるロスを追加する。"""
    dist = df.dist_m.values
    alt = pd.Series(df.alt_m.values).rolling(5, center=True, min_periods=1).mean().values
    i0 = np.searchsorted(dist, dist - 50).clip(0, len(df) - 1)
    i1 = np.searchsorted(dist, dist + 50).clip(0, len(df) - 1)
    dd = np.maximum(dist[i1] - dist[i0], 1)
    grade = np.where(dist[i1] - dist[i0] > 20, (alt[i1] - alt[i0]) / dd, 0).clip(-0.15, 0.15)
    v = df.speed_ms.values
    vs = pd.Series(v).rolling(3, center=True, min_periods=1).mean().values
    dt = np.gradient(df.t_sec.values.astype(float))
    acc = np.where(dt > 0, np.gradient(vs) / np.maximum(dt, 1), 0).clip(-1.5, 1.5)
    kin = p["mass"] * acc * v
    moving = v > 2
    df["grade"] = grade
    df["power_w"] = np.where(moving, np.maximum(0, power_model(v, df.headwind.values, grade, p) + kin), 0)
    df["power_nowind_w"] = np.where(moving, np.maximum(0, power_model(v, 0, grade, p) + kin), 0)
    df["wind_loss_w"] = df.power_w - df.power_nowind_w
    return df


def segments(df, seg_m=1000):
    mv = df[df.speed_ms > 2].copy()
    mv["seg"] = (mv.dist_m // seg_m).astype(int)
    g = mv.groupby("seg")
    out = pd.DataFrame({
        "km": g.dist_m.min() / 1000,
        "speed_kmh": g.speed_ms.mean() * 3.6,
        "headwind": g.headwind.mean(),
        "wind_ms": g.wind_ms.mean(),
        "cadence": g.cadence.apply(lambda s: s[s > 0].mean()),
        "dalt": g.alt_m.last() - g.alt_m.first(),
        "ddist": g.dist_m.max() - g.dist_m.min(),
        "lat": g.lat.mean(), "lon": g.lon.mean(),
    })
    if "power_w" in mv:
        out["power_w"] = g.power_w.mean()
        out["wind_loss_w"] = g.wind_loss_w.mean()
        out["time_s"] = g.size() * 5
    out = out[out.ddist > seg_m * 0.6]
    out["grade_pct"] = out.dalt / out.ddist * 100
    return out.reset_index(drop=True)


def nowind_equivalent(seg, p):
    """区間の推定平均出力のまま無風だった場合の速度（km/h）と、風による時間差（秒、正=風で遅れた）。"""
    v = seg.speed_kmh.values / 3.6
    gr = (seg.grade_pct.values / 100).clip(-0.15, 0.15)
    P = power_model(v, seg.headwind.values, gr, p)
    v0 = solve_speed(np.maximum(P, 1), 0, gr, p)
    seg["nowind_kmh"] = v0 * 3.6
    seg["wind_time_s"] = seg.ddist / v - seg.ddist / v0
    return seg


def regress(seg):
    X = np.column_stack([np.ones(len(seg)), seg.headwind, seg.grade_pct])
    y = seg.speed_kmh.values
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    pred = X @ coef
    r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    return coef, r2


def plots(df, seg, out):
    paths = {}
    mv = df[df.speed_ms > 2]
    # 1. 距離に沿った速度・向かい風・標高
    fig, ax = plt.subplots(4, 1, figsize=(11, 9), sharex=True)
    km = mv.dist_m / 1000
    ax[0].plot(km, mv.speed_ms.rolling(12, center=True, min_periods=1).mean() * 3.6, lw=1, color=theme.INK)
    ax[0].set_ylabel("速度 km/h（1分平均）")
    ax[1].fill_between(km, 0, mv.headwind, where=mv.headwind >= 0, color=theme.HEAD, alpha=.8, lw=0, label="向かい風")
    ax[1].fill_between(km, 0, mv.headwind, where=mv.headwind < 0, color=theme.TAIL, alpha=.8, lw=0, label="追い風")
    ax[1].axhline(0, color=theme.MUTED, lw=.5); ax[1].set_ylabel("向かい風成分 m/s"); ax[1].legend(loc="upper right", fontsize=8)
    pw = mv.power_w.rolling(12, center=True, min_periods=1).mean()
    pn = mv.power_nowind_w.rolling(12, center=True, min_periods=1).mean()
    ax[2].plot(km, pw, lw=1, color=theme.INK, label="推定出力（風あり）")
    ax[2].plot(km, pn, lw=.9, color=theme.ACCENT, label="同じ速度・無風なら")
    ax[2].set_ylabel("推定出力 W（1分平均）"); ax[2].legend(loc="upper right", fontsize=8)
    ax[3].fill_between(km, mv.alt_m.min() - 5, mv.alt_m, color="#c9c5be", alpha=1, lw=0); ax[3].set_ylabel("標高 m"); ax[3].set_xlabel("距離 km")
    fig.tight_layout(); p = os.path.join(out, "profile.png"); fig.savefig(p, dpi=110); plt.close(fig); paths["profile"] = "profile.png"
    # 2. 1km区間の速度 vs 向かい風
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    sc = ax.scatter(seg.headwind, seg.speed_kmh, c=seg.grade_pct, cmap=theme.diverging_cmap(), vmin=-2, vmax=2, s=26, edgecolors="white", linewidths=.4)
    cb = fig.colorbar(sc, label="勾配 %"); cb.outline.set_visible(False)
    ax.set_xlabel("向かい風成分 m/s（自転車高さ補正後）"); ax.set_ylabel("区間平均速度 km/h"); ax.set_title("1km区間ごとの速度と向かい風")
    fig.tight_layout(); fig.savefig(os.path.join(out, "speed_vs_headwind.png"), dpi=110); plt.close(fig); paths["scatter"] = "speed_vs_headwind.png"
    return paths


def map_html(df, step=3):
    pts = df.iloc[::step]
    segs = []
    for a, b in zip(pts.itertuples(), pts.iloc[1:].itertuples()):
        segs.append([round(a.lat, 5), round(a.lon, 5), round(b.lat, 5), round(b.lon, 5), round(a.headwind, 2)])
    return json.dumps(segs)


def elevation_gain(alt, win=5, th=2.0):
    """獲得標高: 25秒移動中央値で平滑化し、2m のヒステリシスで上りを累積（GPS/気圧の細かい揺れを除く）。"""
    g, ref = 0.0, None
    for v in alt.rolling(win, center=True, min_periods=1).median():
        if ref is None or v < ref - th:
            ref = v
        elif v > ref + th:
            g += v - ref; ref = v
    return g


def _nowind_kmh(seg, d0, d1):
    m = (seg.km * 1000 >= d0) & (seg.km * 1000 < d1)
    if not m.any():
        return float("nan")
    x = seg[m]
    return x.ddist.sum() / (x.ddist / (x.nowind_kmh / 3.6)).sum() * 3.6


def build(args):
    df = load_ride(args.ride)
    meta, wind = load_wind(args.wind)
    df = attach_wind(df, meta, wind, args.height_factor)
    bike = bike_for(pd.to_datetime(df.unix.iloc[0] + JST, unit="s").strftime("%Y-%m-%d"))
    p = {"mass": args.mass if args.mass is not None else bike["mass"],
         "cda": args.cda if args.cda is not None else bike["cda"],
         "crr": args.crr if args.crr is not None else bike["crr"], "rho": args.rho}
    df = add_power(df, p)
    seg = nowind_equivalent(segments(df), p)
    coef, r2 = regress(seg)
    os.makedirs(args.out, exist_ok=True)
    imgs = plots(df, seg, args.out)
    mv = df[df.speed_ms > 2]
    start_jst = pd.to_datetime(df.unix.iloc[0] + JST, unit="s").strftime("%Y-%m-%d %H:%M")
    end_jst = pd.to_datetime(df.unix.iloc[-1] + JST, unit="s").strftime("%H:%M")
    half = df.dist_m.max() / 2
    out_half, back_half = mv[mv.dist_m < half], mv[mv.dist_m >= half]
    s = {
        "dist_km": df.dist_m.max() / 1000,
        "moving_h": len(mv) * 5 / 3600,
        "avg_kmh": mv.speed_ms.mean() * 3.6,
        "wind_mean": mv.wind_ms.mean(), "wind_max": mv.wind_ms.max(),
        "hw_mean": mv.headwind.mean(),
        "hw_share": (mv.headwind > 0.3).mean() * 100, "tw_share": (mv.headwind < -0.3).mean() * 100,
        "out_kmh": out_half.speed_ms.mean() * 3.6, "out_hw": out_half.headwind.mean(),
        "back_kmh": back_half.speed_ms.mean() * 3.6, "back_hw": back_half.headwind.mean(),
        "coef_hw": coef[1], "coef_gr": coef[2], "r2": r2,
        "power_mean": mv.power_w.mean(), "power_nowind_mean": mv.power_nowind_w.mean(),
        "wind_loss_mean": mv.wind_loss_w.mean(),
        "out_pw": out_half.power_w.mean(), "out_loss": out_half.wind_loss_w.mean(),
        "back_pw": back_half.power_w.mean(), "back_loss": back_half.wind_loss_w.mean(),
        "out_nowind_kmh": _nowind_kmh(seg, 0, half), "back_nowind_kmh": _nowind_kmh(seg, half, 1e12),
        "wind_time_min": seg.wind_time_s.sum() / 60,
        "nowind_kmh": seg.ddist.sum() / (seg.ddist / (seg.nowind_kmh / 3.6)).sum() * 3.6,
        "seg_kmh": seg.ddist.sum() / (seg.ddist / (seg.speed_kmh / 3.6)).sum() * 3.6,
        # 一覧ランキング用（最高速度は5秒サンプル3点平均の最大）
        "max_kmh": df.speed_ms.rolling(3, center=True, min_periods=1).mean().max() * 3.6,
        "cad_mean": mv.cadence[mv.cadence > 0].mean() if "cadence" in mv and (mv.cadence > 0).any() else float("nan"),
        "gain_m": elevation_gain(df.alt_m),
    }
    df.to_csv(os.path.join(args.out, "ride_with_wind.csv"), index=False)
    seg.to_csv(os.path.join(args.out, "segments_1km.csv"), index=False)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as fh:
        out = {k: (None if pd.isna(v) else round(float(v), 3)) for k, v in s.items()}
        out.update(start_jst=start_jst, bike=bike["name"])
        json.dump(out, fh, ensure_ascii=False, indent=1)
    theme.install_css(os.path.dirname(os.path.abspath(args.out)))
    html = TEMPLATE.format(head=theme.head("../"), header=theme.header("../", "Rides"), footer=theme.footer(),
                           c_head=theme.HEAD, c_tail=theme.TAIL, c_calm=theme.CALM, title=args.title, start=start_jst, end=end_jst, hf=args.height_factor,
                           bike=bike["name"], mass=f"{p['mass']:g}", cda=f"{p['cda']:g}", crr=f"{p['crr']:g}", rho=f"{p['rho']:g}",
                           segs=map_html(df), **imgs, **{k: f"{v:.2f}" if isinstance(v, float) else v for k, v in s.items()})
    # 同じフォルダに風の格子データ（Open-Meteo JSON）があれば、風アニメ地図も作る
    grid = os.path.join(os.path.dirname(os.path.abspath(args.wind)), "wind_grid_open-meteo.json")
    has_map = False
    if os.path.exists(grid):
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
        import build_wind_map
        build_wind_map.build(os.path.join(args.out, "ride_with_wind.csv"), grid,
                             os.path.join(args.out, "wind_map.html"), args.title + "（風マップ）")
        has_map = True
    if has_map:  # 地図の欄に、風の動き＋自転車の位置を再生できる風マップをそのまま組み込む（ページ内で操作）
        css, markup, script = build_wind_map.parts(os.path.join(args.out, "ride_with_wind.csv"), grid)
        a, b = html.index("<!--MAP-->"), html.index("<!--/MAP-->") + len("<!--/MAP-->")
        html = (html[:a] + '<h2>地図（風の動きと自転車の位置）</h2>\n'
                '<p class="note">▶ 再生で、その時刻の風（線の色＝風速）と自転車の位置が動きます。スライダーで時刻を動かせます。'
                '<a href="wind_map.html">全画面で開く</a></p>\n' + css + "\n" + markup + html[b:])
        html = html.replace("</body></html>", script + "\n</body></html>")
    with open(os.path.join(args.out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(html)
    return s


TEMPLATE = """<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
{head}
</head><body>
{header}
<main class="page">
<p class="back"><a href="../">← All rides</a></p>
<p class="eyebrow">Ride report</p>
<h1>{title}</h1>
<p class="lead">{start} 〜 {end}（JST）／ 風データ: Open-Meteo Historical Forecast API（気象庁MSM・約5km格子・毎時）を通過時刻に補間。自転車の高さ補正 ×{hf}</p>
<div class="kpi">
<div>距離<b>{dist_km} km</b></div><div>平均速度（移動中）<b>{avg_kmh} km/h</b></div>
<div>平均風速（10m）<b>{wind_mean} m/s</b>最大 {wind_max}</div><div>平均向かい風成分<b>{hw_mean} m/s</b></div>
<div>向かい風の時間<b>{hw_share} %</b></div><div>追い風の時間<b>{tw_share} %</b></div>
<div>推定平均出力<b>{power_mean} W</b>無風なら {power_nowind_mean} W</div><div>風による出力増減<b>{wind_loss_mean} W</b>正＝風で余分に必要</div>
<div>無風換算の平均速度<b>{nowind_kmh} km/h</b>実際 {seg_kmh} km/h</div><div>風による時間差<b>{wind_time_min} 分</b>正＝風で遅れた</div></div>
<!--MAP--><h2>地図（色＝向かい風成分）</h2>
<div id="map" class="map"></div><p class="legend"><i class="sw" style="background:var(--head)"></i>向かい風　<i class="sw" style="background:var(--tail)"></i>追い風　<i class="sw" style="background:var(--calm)"></i>ほぼ無風（±0.3 m/s 以内）</p><!--/MAP-->
<h2>距離ごとの速度・風・標高</h2><div class="figure"><img src="{profile}" alt="距離ごとの速度・向かい風・推定出力・標高"></div>
<h2>往路・復路</h2>
<div class="tw"><table><tr><th></th><th>平均速度 km/h</th><th>平均向かい風 m/s</th><th>推定出力 W</th><th>風による増減 W</th><th>無風換算 km/h</th></tr>
<tr><td>前半</td><td>{out_kmh}</td><td>{out_hw}</td><td>{out_pw}</td><td>{out_loss}</td><td>{out_nowind_kmh}</td></tr>
<tr><td>後半</td><td>{back_kmh}</td><td>{back_hw}</td><td>{back_pw}</td><td>{back_loss}</td><td>{back_nowind_kmh}</td></tr></table></div>
<h2>速度と向かい風の関係（1km区間）</h2><div class="figure" style="max-width:640px"><img src="{scatter}" alt="1km区間ごとの速度と向かい風"></div>
<p>重回帰（速度 = a + b×向かい風 + c×勾配）: 向かい風 1 m/s あたり <b>{coef_hw} km/h</b>、勾配 1% あたり <b>{coef_gr} km/h</b>（R²={r2}）</p>
<h2>推定出力の求め方</h2>
<p>パワーメーターの実測ではなく、速度・勾配・向かい風から物理モデルで推定した値です。</p>
<p><code>P = ½·ρ·CdA·(v+w)²·v + Crr·m·g·v + m·g·勾配·v + m·a·v</code>（v=対地速度、w=向かい風成分、a=加速度、駆動損失なし）</p>
<p class="note">仮定: 自転車 {bike}、総重量（乗員＋自転車＋装備）{mass} kg、CdA {cda} m²、Crr {crr}、空気密度 {rho} kg/m³。空気抵抗には相対風速、出力換算には対地速度を使う。横風は考慮しない。
「無風換算」は区間ごとの推定平均出力のまま無風だった場合の速度。交通・信号・疲労・姿勢の変化は含まない理論値です。</p>
<h2>出力シミュレーター</h2>
<div id="sim" class="panel">
<label>無風時の速度 <b id="sv">25</b> km/h<br><input id="iv" type="range" min="15" max="40" step="1" value="25" style="width:100%"></label>
<label>向かい風 <b id="sw">2.0</b> m/s（負＝追い風）<br><input id="iw" type="range" min="-6" max="10" step="0.5" value="2" style="width:100%"></label>
<label>姿勢（CdA）<br><select id="ic"><option value="0.40">上体を起こす 0.40</option><option value="{cda}" selected>仮定値 {cda}</option><option value="0.25">深い前傾 0.25</option></select></label>
<div>無風時の出力<b id="o1" class="big">-</b></div><div>この風で同じ速度に必要<b id="o2" class="big">-</b></div>
<div>同じ出力なら<b id="o3" class="big">-</b></div></div>
<script>
{{const m={mass},crr={crr},rho={rho},g=9.81;const P=(v,w,c)=>0.5*rho*c*(v+w)*Math.abs(v+w)*v+crr*m*g*v;
const V=(p,w,c)=>{{let a=0.1,b=30;for(let i=0;i<60;i++){{const x=(a+b)/2;if(P(x,w,c)<p)a=x;else b=x;}}return (a+b)/2;}};
const $=id=>document.getElementById(id);
function upd(){{const v=+$('iv').value/3.6,w=+$('iw').value,c=+$('ic').value;$('sv').textContent=$('iv').value;$('sw').textContent=(+$('iw').value).toFixed(1);
const p0=P(v,0,c),p1=P(v,w,c),v1=V(p0,w,c)*3.6;$('o1').textContent=p0.toFixed(0)+' W';
$('o2').textContent=p1.toFixed(0)+' W（'+(p1-p0>=0?'+':'')+(p1-p0).toFixed(0)+' W）';$('o3').textContent=v1.toFixed(1)+' km/h（'+(v1-v*3.6>=0?'+':'')+(v1-v*3.6).toFixed(1)+'）';}}
['iv','iw','ic'].forEach(i=>$(i).addEventListener('input',upd));upd();}}
</script>
<p class="note" style="margin-top:28px">データ: <a href="ride_with_wind.csv">ride_with_wind.csv</a> / <a href="segments_1km.csv">segments_1km.csv</a> / <a href="summary.json">summary.json</a></p>
</main>
{footer}
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const segs={segs};
if(!document.querySelector('.wm')){{
const map=L.map('map',{{scrollWheelZoom:false}});
L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/pale/{{z}}/{{x}}/{{y}}.png',{{maxZoom:18,attribution:'<a href="https://maps.gsi.go.jp/development/ichiran.html">地理院タイル</a>'}}).addTo(map);
const col=h=>h>0.3?'{c_head}':(h<-0.3?'{c_tail}':'{c_calm}');
const b=[];segs.forEach(s=>{{L.polyline([[s[0],s[1]],[s[2],s[3]]],{{color:col(s[4]),weight:4,opacity:.95}}).addTo(map);b.push([s[0],s[1]]);}});
map.fitBounds(b,{{padding:[20,20]}});
}}
</script></body></html>"""

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("ride"); ap.add_argument("wind"); ap.add_argument("out")
    ap.add_argument("--title", default="ライド×風 分析")
    ap.add_argument("--height-factor", type=float, default=0.65)
    ap.add_argument("--mass", type=float, default=None, help="総重量 kg（省略時は走行日の BIKES から）")
    ap.add_argument("--cda", type=float, default=None, help="CdA m²（省略時は BIKES から）")
    ap.add_argument("--crr", type=float, default=None, help="転がり抵抗係数（省略時は BIKES から）")
    ap.add_argument("--rho", type=float, default=1.225, help="空気密度 kg/m³")
    s = build(ap.parse_args())
    print(json.dumps({k: round(float(v), 2) for k, v in s.items()}, ensure_ascii=False))
