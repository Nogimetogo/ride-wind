#!/usr/bin/env python3
"""複数ライドを横断して「向かい風成分と速度」の関係を分析し、比較ページを作る。

python3 tools/compare_rides.py <dataディレクトリ> <出力ディレクトリ(docs/compare)> [--height-factor 0.65]

data/<日付>/ride.csv と wind_open-meteo.csv をすべて読み、analyze_ride.py と同じ方法で風を重ねる。
- 1km区間ごとに 速度・向かい風成分・勾配 を集計
- ライドごとの調子・ルートの違いを除くため、ライド固定効果つき重回帰
  （区間速度 − ライド平均 = b×(向かい風 − ライド平均) + c×(勾配 − ライド平均)）
- 物理モデル（一定パワー）での参考値と比較
地図・緯度経度は出力しない（プライバシー配慮）。
"""
import argparse, glob, json, math, os, sys
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import analyze_ride as A  # noqa: E402  (フォント設定もここで行われる)
import theme  # noqa: E402

JST = 9 * 3600
DIRS = ["北", "北北東", "北東", "東北東", "東", "東南東", "南東", "南南東", "南", "南南西", "南西", "西南西", "西", "西北西", "北西", "北北西"]


def compass(deg):
    return DIRS[int((deg % 360) / 22.5 + 0.5) % 16]


def circ_mean(deg, w=None):
    r = np.radians(deg)
    w = np.ones_like(r) if w is None else w
    return (math.degrees(math.atan2((np.sin(r) * w).sum(), (np.cos(r) * w).sum())) + 360) % 360


def ols(X, y):
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ coef
    dof = max(len(y) - X.shape[1], 1)
    cov = np.linalg.pinv(X.T @ X) * (res @ res) / dof
    return coef, np.sqrt(np.diag(cov)), res


def cluster_se(X, res, groups):
    """ライド単位のクラスタ頑健標準誤差（区間どうしの相関を考慮）"""
    XtX_inv = np.linalg.pinv(X.T @ X)
    meat = np.zeros((X.shape[1], X.shape[1]))
    for g in np.unique(groups):
        m = groups == g
        s = X[m].T @ res[m]
        meat += np.outer(s, s)
    G = len(np.unique(groups))
    adj = G / max(G - 1, 1)
    return np.sqrt(np.diag(XtX_inv @ meat @ XtX_inv) * adj)


def physics_speed(hw, v0, mass=80.0, crr=0.005, cda=0.32, rho=1.2):
    """平地・一定パワーで、無風時速度 v0 [m/s] を出すパワーのまま向かい風 hw [m/s] を受けたときの速度"""
    g = 9.81
    P = crr * mass * g * v0 + 0.5 * rho * cda * v0 ** 3
    out = []
    for h in np.atleast_1d(hw):
        lo, hi = 0.5, 25.0
        for _ in range(60):
            v = (lo + hi) / 2
            p = crr * mass * g * v + 0.5 * rho * cda * (v + h) * abs(v + h) * v
            lo, hi = (v, hi) if p < P else (lo, v)
        out.append((lo + hi) / 2)
    return np.array(out)


def load_all(data_dir, hf):
    rides, segs = [], []
    for d in sorted(glob.glob(os.path.join(data_dir, "*", ""))):
        name = os.path.basename(os.path.dirname(d))
        rp, wp = os.path.join(d, "ride.csv"), os.path.join(d, "wind_open-meteo.csv")
        if not (os.path.exists(rp) and os.path.exists(wp)):
            continue
        df = A.load_ride(rp)
        meta, wind = A.load_wind(wp)
        df = A.attach_wind(df, meta, wind, hf)
        mv = df[df.speed_ms > 2]
        if len(mv) < 100:
            continue
        seg = A.segments(df)
        seg["ride"] = name
        half = df.dist_m.max() / 2
        o, b = mv[mv.dist_m < half], mv[mv.dist_m >= half]
        rides.append({
            "ride": name,
            "start": pd.to_datetime(df.unix.iloc[0] + JST, unit="s").strftime("%H:%M"),
            "dist_km": df.dist_m.max() / 1000,
            "avg_kmh": mv.speed_ms.mean() * 3.6,
            "wind_mean": mv.wind_ms.mean(), "wind_max": mv.wind_ms.max(),
            "wind_from": circ_mean(mv.wind_from.values, mv.wind_ms.values),
            "abs_hw": mv.headwind.abs().mean(),
            "out_kmh": o.speed_ms.mean() * 3.6, "out_hw": o.headwind.mean(),
            "back_kmh": b.speed_ms.mean() * 3.6, "back_hw": b.headwind.mean(),
            "n_seg": len(seg),
        })
        segs.append(seg)
    return pd.DataFrame(rides), pd.concat(segs, ignore_index=True)


def analyze(rides, seg):
    seg = seg.copy()
    for c in ["speed_kmh", "headwind", "grade_pct"]:
        seg[c + "_dm"] = seg[c] - seg.groupby("ride")[c].transform("mean")
    X = np.column_stack([seg.headwind_dm, seg.grade_pct_dm])
    y = seg.speed_kmh_dm.values
    coef, se, res = ols(X, y)
    cse = cluster_se(X, res, seg.ride.values)
    r2 = 1 - (res @ res) / (y @ y)
    # 勾配の影響を除いた速度偏差（向かい風の効果＋残差）
    seg["speed_adj"] = y - coef[1] * seg.grade_pct_dm
    # ライドごとの係数
    per = []
    for name, g in seg.groupby("ride"):
        if len(g) < 8 or g.headwind.std() < 0.15:
            per.append({"ride": name, "coef_hw": np.nan, "se_hw": np.nan})
            continue
        Xg = np.column_stack([np.ones(len(g)), g.headwind, g.grade_pct])
        c, s, _ = ols(Xg, g.speed_kmh.values)
        per.append({"ride": name, "coef_hw": c[1], "se_hw": s[1]})
    rides = rides.merge(pd.DataFrame(per), on="ride")
    # 往路−復路（同じ道の往復なら道の条件がほぼ打ち消し合う）
    d_hw = rides.back_hw - rides.out_hw
    d_v = rides.back_kmh - rides.out_kmh
    ob = np.polyfit(d_hw, d_v, 1) if len(rides) >= 3 else [np.nan, np.nan]
    # 物理モデル: 平均速度で無風のときと同じパワーを出し続けた場合
    v0 = seg.speed_kmh.mean() / 3.6
    phys_slope = (physics_speed(1.0, v0)[0] - physics_speed(-1.0, v0)[0]) / 2 * 3.6
    return seg, rides, {
        "n_rides": int(len(rides)), "n_seg": int(len(seg)),
        "coef_hw": float(coef[0]), "se_hw": float(se[0]), "cse_hw": float(cse[0]),
        "coef_gr": float(coef[1]), "cse_gr": float(cse[1]), "r2_within": float(r2),
        "ob_slope": float(ob[0]), "phys_slope": float(phys_slope), "v0_kmh": float(v0 * 3.6),
    }


def plots(seg, rides, s, out):
    # 1. 区間の向かい風（ライド平均からの差）ごとの速度偏差
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    ax.scatter(seg.headwind_dm, seg.speed_adj, s=8, alpha=.25, color=theme.CALM, label="1km区間")
    bins = np.arange(-3, 3.01, 0.5)
    seg["bin"] = pd.cut(seg.headwind_dm, bins)
    g = seg.groupby("bin", observed=True).agg(x=("headwind_dm", "mean"), y=("speed_adj", "mean"),
                                              sd=("speed_adj", "std"), n=("speed_adj", "size"))
    g = g[g.n >= 5]
    ax.errorbar(g.x, g.y, yerr=1.96 * g.sd / np.sqrt(g.n), fmt="o-", color=theme.HEAD, lw=2, capsize=3,
                label="0.5 m/s 区切りの平均（95%区間）")
    xx = np.linspace(-3, 3, 50)
    ax.plot(xx, s["coef_hw"] * xx, color=theme.INK, lw=1.5, label=f"回帰 {s['coef_hw']:.2f} km/h per m/s")
    v0 = s["v0_kmh"] / 3.6
    ax.plot(xx, (physics_speed(xx, v0) - v0) * 3.6, "--", color=theme.ACCENT, lw=1.4,
            label=f"物理モデル（一定パワー）{s['phys_slope']:.2f}")
    ax.axhline(0, color=theme.MUTED, lw=.4); ax.axvline(0, color=theme.MUTED, lw=.4)
    ax.set_xlim(-3, 3); ax.set_ylim(-8, 8)
    ax.set_xlabel("向かい風成分（そのライドの平均との差）m/s  ← 追い風｜向かい風 →")
    ax.set_ylabel("速度（そのライドの平均との差）km/h\n勾配の影響を除去")
    ax.legend(fontsize=8, loc="upper right"); ax.set_title("全ライドの1km区間：向かい風と速度")
    fig.tight_layout(); fig.savefig(os.path.join(out, "pooled_headwind_speed.png"), dpi=110); plt.close(fig)
    # 2. ライドごとの係数
    r = rides.dropna(subset=["coef_hw"]).sort_values("ride")
    fig, ax = plt.subplots(figsize=(7.5, 0.38 * len(r) + 1.4))
    yy = np.arange(len(r))
    ax.errorbar(r.coef_hw, yy, xerr=1.96 * r.se_hw, fmt="o", color=theme.INK, capsize=3)
    ax.axvline(0, color=theme.MUTED, lw=.5)
    ax.axvline(s["coef_hw"], color=theme.HEAD, lw=1.2, label="全体（固定効果）")
    ax.axvline(s["phys_slope"], color=theme.ACCENT, ls="--", lw=1.2, label="物理モデル")
    ax.set_yticks(yy); ax.set_yticklabels([f"{a}（{w:.1f} m/s）" for a, w in zip(r.ride, r.wind_mean)], fontsize=8)
    ax.set_xlabel("向かい風 1 m/s あたりの速度変化 km/h（95%区間）"); ax.legend(fontsize=8)
    ax.set_title("ライドごとの推定（括弧内は平均風速）")
    fig.tight_layout(); fig.savefig(os.path.join(out, "per_ride_coef.png"), dpi=110); plt.close(fig)
    # 3. 前半・後半の差
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    dx, dy = rides.back_hw - rides.out_hw, rides.back_kmh - rides.out_kmh
    ax.scatter(dx, dy, c=rides.wind_mean, cmap=theme.diverging_cmap(), s=40, edgecolors="white", linewidths=.5)
    for x, y_, n in zip(dx, dy, rides.ride):
        ax.annotate(n[2:], (x, y_), fontsize=7, xytext=(3, 3), textcoords="offset points")
    if not math.isnan(s["ob_slope"]):
        xx = np.linspace(dx.min() - .2, dx.max() + .2, 10)
        ax.plot(xx, np.polyval(np.polyfit(dx, dy, 1), xx), color=theme.HEAD, lw=1)
    ax.axhline(0, color=theme.MUTED, lw=.4); ax.axvline(0, color=theme.MUTED, lw=.4)
    ax.set_xlabel("後半 − 前半 の向かい風成分 m/s"); ax.set_ylabel("後半 − 前半 の平均速度 km/h")
    ax.set_title("前半と後半の比較（色＝平均風速）")
    fig.tight_layout(); fig.savefig(os.path.join(out, "out_vs_back.png"), dpi=110); plt.close(fig)


TEMPLATE = """<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>風の強い日のライド比較 × 向かい風</title>
{head}
</head><body>
{header}
<main class="page">
<p class="back"><a href="../">← All rides</a></p>
<p class="eyebrow">Comparison</p>
<h1>風の強い日のライド比較 × 向かい風</h1>
<p class="lead">{n_rides} 本のライド・{n_seg} 個の1km区間をまとめて、向かい風成分と速度の関係を調べました。
風は Open-Meteo Historical Forecast API（気象庁MSM）を通過時刻・地点に補間し、自転車の高さ補正 ×{hf} をかけています。</p>
<div class="kpi">
<div>向かい風 1 m/s あたり<b>{coef_hw:+.2f} km/h</b>95%区間 {lo:+.2f} 〜 {hi:+.2f}</div>
<div>物理モデルの目安<b>{phys_slope:+.2f} km/h</b>一定パワー・平地・{v0_kmh:.1f} km/h</div>
<div>勾配 1% あたり<b>{coef_gr:+.2f} km/h</b></div>
<div>前半/後半の差から<b>{ob_slope:+.2f} km/h</b>per m/s</div></div>
<h2>まとめ</h2><p>{verdict}</p>
<h2>向かい風と速度（全ライドの1km区間）</h2>
<div class="figure" style="max-width:760px"><img src="pooled_headwind_speed.png" alt=""></div>
<p class="note">ライドごとの調子・コースの違いを除くため、各区間の速度と向かい風を「そのライドの平均との差」にしてから
重回帰（ライド固定効果）しています。区間内の勾配の影響も除去。95%区間はライド単位のクラスタ頑健標準誤差。
物理モデルは 総重量80kg・CdA 0.32・Crr 0.005 と仮定した参考線です。</p>
<h2>ライドごとの推定</h2><div class="figure" style="max-width:760px"><img src="per_ride_coef.png" alt=""></div>
<h2>前半・後半の比較</h2><div class="figure" style="max-width:760px"><img src="out_vs_back.png" alt=""></div>
<p class="note">多くは同じ道の往復なので、前半と後半の差は道の条件がほぼ打ち消し合い、風の差が出やすい比較です（疲れによる後半の失速は含まれます）。</p>
<h2>ライド一覧</h2>
<div class="tw"><table><tr><th>日付</th><th>開始</th><th>距離 km</th><th>平均 km/h</th><th>平均風速 m/s</th><th>最大</th><th>風向</th>
<th>|向かい風| m/s</th><th>前半 km/h（向かい風）</th><th>後半 km/h（向かい風）</th><th>1 m/s あたり km/h</th></tr>
{rows}</table></div>
<p class="note">風速は地上10mの値（MSM、約5km格子・毎時）。都市部の局地的な強風や突風は表現されにくい点に注意。
データ: <a href="rides.csv">rides.csv</a> / <a href="segments_1km.csv">segments_1km.csv</a> / <a href="summary.json">summary.json</a></p>
</main>
{footer}
</body></html>"""


def verdict(s):
    lo, hi = s["coef_hw"] - 1.96 * s["cse_hw"], s["coef_hw"] + 1.96 * s["cse_hw"]
    if hi < 0:
        t = (f"向かい風が 1 m/s 強まるごとに速度は約 {abs(s['coef_hw']):.1f} km/h 落ちており、統計的にも 0 と区別できます。"
             f"一定パワーを仮定した物理モデルの目安（{abs(s['phys_slope']):.1f} km/h）と比べると、")
        ratio = s["coef_hw"] / s["phys_slope"]
        t += ("ほぼ同じ大きさです。" if 0.7 <= ratio <= 1.3 else
              ("それより小さく、向かい風では踏力を上げて速度低下を抑えている可能性があります。" if ratio < 0.7 else
               "それより大きく、向かい風区間でペースを落としている（または風の推定が過小）可能性があります。"))
    elif lo > 0:
        t = "向かい風が強いほど速いという逆の結果になりました。風の推定や区間の偏りを疑う必要があります。"
    else:
        t = (f"推定は {s['coef_hw']:+.2f} km/h per m/s ですが、95%区間が 0 をまたいでおり、はっきりした影響は検出できませんでした。"
             "風が弱い日が多く、向かい風成分の幅が小さいことが主な理由です。")
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data"); ap.add_argument("out")
    ap.add_argument("--height-factor", type=float, default=0.65)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rides, seg = load_all(a.data, a.height_factor)
    seg, rides, s = analyze(rides, seg)
    plots(seg, rides, s, a.out)
    lo, hi = s["coef_hw"] - 1.96 * s["cse_hw"], s["coef_hw"] + 1.96 * s["cse_hw"]
    f = lambda v, nd=1: "–" if pd.isna(v) else f"{v:.{nd}f}"
    rows = "\n".join(
        f"<tr><td><a href=\"../{r.ride}/\">{r.ride}</a></td><td>{r.start}</td><td>{f(r.dist_km)}</td><td>{f(r.avg_kmh)}</td>"
        f"<td>{f(r.wind_mean)}</td><td>{f(r.wind_max)}</td><td>{compass(r.wind_from)}</td><td>{f(r.abs_hw, 2)}</td>"
        f"<td>{f(r.out_kmh)}（{r.out_hw:+.2f}）</td><td>{f(r.back_kmh)}（{r.back_hw:+.2f}）</td><td>{f(r.coef_hw, 2)}</td></tr>"
        for r in rides.sort_values("wind_mean", ascending=False).itertuples())
    theme.install_css(os.path.dirname(os.path.abspath(a.out)))
    html = TEMPLATE.format(head=theme.head("../"), header=theme.header("../", "Compare"), footer=theme.footer(), hf=a.height_factor, lo=lo, hi=hi, rows=rows, verdict=verdict(s), **s)
    open(os.path.join(a.out, "index.html"), "w", encoding="utf-8").write(html)
    rides.round(3).to_csv(os.path.join(a.out, "rides.csv"), index=False)
    seg.drop(columns=["lat", "lon", "bin"], errors="ignore").round(3).to_csv(os.path.join(a.out, "segments_1km.csv"), index=False)
    json.dump({k: round(v, 3) if isinstance(v, float) else v for k, v in s.items()},
              open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: round(v, 3) if isinstance(v, float) else v for k, v in s.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
