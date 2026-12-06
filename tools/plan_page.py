"""出発前カード（docs/plan/index.html）を作る。

python3 tools/plan_page.py <基準ライドの ride.csv> <出力ディレクトリ> [--zones private/zones.csv] [--radius 500] [--rides-data data]

基準ライド（同じコースを走った記録）から 1km 区間の位置・進行方位・勾配を取り出し、
ページ内の JS が Open-Meteo の風予報（気象庁モデル）を取得して、指定出力で走った場合の
区間ごとの向かい風・速度・到着時刻・推定消費kcal・補給タイミングを計算する。
公開用にスタート/ゴール半径 R m 以内と固定ゾーン内の区間は位置を出さない（距離・勾配だけ残す）。
"""
import argparse, json, math, os, glob, statistics, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import theme

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plan_page.html")


def dist_m(lat1, lon1, lat2, lon2):
    k = math.pi / 180
    x = (lon2 - lon1) * k * math.cos((lat1 + lat2) / 2 * k)
    y = (lat2 - lat1) * k
    return 6371000 * (x * x + y * y) ** 0.5


def bearing(lat1, lon1, lat2, lon2):
    k = math.pi / 180
    y = math.sin((lon2 - lon1) * k) * math.cos(lat2 * k)
    x = math.cos(lat1 * k) * math.sin(lat2 * k) - math.sin(lat1 * k) * math.cos(lat2 * k) * math.cos((lon2 - lon1) * k)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def segments(ride_csv, zones):
    df = pd.read_csv(ride_csv, comment="#").dropna(subset=["lat", "lon", "dist_m"])
    df = df[(df.lat != 0) | (df.lon != 0)].reset_index(drop=True)
    df["alt_s"] = df.alt_m.rolling(13, center=True, min_periods=1).median()
    total = df.dist_m.iloc[-1] - df.dist_m.iloc[0]
    d0 = df.dist_m.iloc[0]
    # 折り返し = 出発点から最も遠い点
    far = df.apply(lambda r: dist_m(df.lat[0], df.lon[0], r.lat, r.lon), axis=1)
    turn_km = (df.dist_m[far.idxmax()] - d0) / 1000
    out = []
    n = int(math.ceil(total / 1000))
    for i in range(n):
        a, b = d0 + i * 1000, min(d0 + (i + 1) * 1000, d0 + total)
        s = df[(df.dist_m >= a) & (df.dist_m <= b)]
        if len(s) < 2 or b - a < 200:
            continue
        la, lo = s.lat.mean(), s.lon.mean()
        hide = any(dist_m(la, lo, zl, zo) <= zr + 300 for zl, zo, zr in zones)
        brg = bearing(s.lat.iloc[0], s.lon.iloc[0], s.lat.iloc[-1], s.lon.iloc[-1])
        grade = (s.alt_s.iloc[-1] - s.alt_s.iloc[0]) / max(b - a, 1)
        seg = {"km": round((a - d0) / 1000, 2), "len": round(b - a), "brg": round(brg), "gr": round(float(np.clip(grade, -.08, .08)), 4),
               "leg": "out" if (a - d0) / 1000 < turn_km else "back"}
        if not hide:
            seg["lat"], seg["lon"] = round(la, 4), round(lo, 4)
        out.append(seg)
    # 勾配は前後1区間と平均して標高ノイズをならす
    g = [x["gr"] for x in out]
    for i, x in enumerate(out):
        w = g[max(0, i - 1):i + 2]
        x["gr"] = round(sum(w) / len(w), 4)
    return out, round(total / 1000, 1), round(turn_km, 1)


def recent_stats(data_dir, course_json, since):
    """同じコースの最近のライドから、推定平均出力と停車時間の中央値を出す。"""
    pw, stops = [], []
    if course_json and os.path.exists(course_json):
        sp = json.load(open(course_json, encoding="utf-8"))
        for r in sp["rides"]:
            day = r["day"][:10]
            if day < since:
                continue
            stops.append(r["elapsed_s"] - r["moving_s"])
            sj = os.path.join(data_dir, day, "summary.json")
            if os.path.exists(sj):
                pw.append(json.load(open(sj))["power_mean"])
    return (round(statistics.median(pw)) if pw else 85, round(statistics.median(stops) / 60) if stops else 60, len(pw))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ride"); ap.add_argument("out")
    ap.add_argument("--zones"); ap.add_argument("--radius", type=float, default=500)
    ap.add_argument("--docs", default="docs", help="summary.json と course-hamura/splits.json がある docs")
    ap.add_argument("--since", default="2026-10-17", help="既定値の計算に使うライドの開始日（今の自転車）")
    a = ap.parse_args()
    df = pd.read_csv(a.ride, comment="#").dropna(subset=["lat", "lon"])
    df = df[(df.lat != 0) | (df.lon != 0)]
    zones = [(df.lat.iloc[0], df.lon.iloc[0], a.radius), (df.lat.iloc[-1], df.lon.iloc[-1], a.radius)]
    if a.zones and os.path.exists(a.zones):
        z = pd.read_csv(a.zones)
        zones += list(zip(z.lat, z.lon, z.radius_m))
    segs, total_km, turn_km = segments(a.ride, zones)
    pw, stop_min, n = recent_stats(a.docs, os.path.join(a.docs, "course-hamura", "splits.json"), a.since)
    cfg = {"segs": segs, "total_km": total_km, "turn_km": turn_km, "power": pw, "stop_min": stop_min, "n_rides": n,
           "bike": {"name": "PINARELLO F5 105 Di2", "mass": 72.5, "cda": 0.32, "crr": 0.004, "rho": 1.225},
           "course": "多摩川サイクリングロード 羽村往復"}
    html = open(TEMPLATE, encoding="utf-8").read()
    html = (html.replace("__HEAD__", theme.head("../")).replace("__HEADER__", theme.header("../", "Plan"))
                .replace("__FOOTER__", theme.footer()).replace("__CFG__", json.dumps(cfg, ensure_ascii=False)))
    os.makedirs(a.out, exist_ok=True)
    open(os.path.join(a.out, "index.html"), "w", encoding="utf-8").write(html)
    docs = os.path.dirname(os.path.abspath(a.out))
    theme.install_css(docs)
    print(f"{a.out}/index.html: {len(segs)} segments ({sum('lat' in s for s in segs)} with position), {total_km} km, power {pw} W, stop {stop_min} min")


if __name__ == "__main__":
    main()
