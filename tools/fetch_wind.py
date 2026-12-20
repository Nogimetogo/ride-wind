#!/usr/bin/env python3
"""ライドのルートに合わせて Open-Meteo（気象庁MSM）の風を取得する。

python3 tools/fetch_wind.py data/<日付>/ride.csv data/<日付>/
  -> wind_open-meteo.csv（ルート上 約3kmごとの地点、毎時）
     wind_grid_open-meteo.json（ルート周辺の規則格子 0.05°×0.0625°、走行時間帯±1時間。風マップ用）

直近（約3か月以内）は forecast API、それより前は historical-forecast API を使う。
風の値に欠損があれば失敗扱い（まだデータが揃っていない）にして終了コード 2 を返す。
"""
import argparse, json, math, os, re, sys, time
import urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

JST = timezone(timedelta(hours=9))
FORECAST = "https://api.open-meteo.com/v1/forecast"
HISTORICAL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
COMMON = dict(hourly="wind_speed_10m,wind_direction_10m", models="jma_msm", wind_speed_unit="ms",
              timezone="Asia/Tokyo")
DLAT, DLON = 0.05, 0.0625


class NotReady(Exception):
    pass


def get(base, params, retries=3):
    url = base + "?" + urllib.parse.urlencode(params)
    for i in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 400:
                raise ValueError(body)
            err = e
        except OSError as e:
            err = e
        time.sleep(5 * (i + 1))
    raise err


def fetch(params):
    """forecast API で取れなければ（期間外）historical-forecast API。"""
    try:
        return get(FORECAST, params)
    except ValueError as e:
        if "out of allowed range" not in str(e):
            raise
        return get(HISTORICAL, params)


def load(path):
    start = int(re.search(r"start_unix=(\d+)", open(path, encoding="utf-8").readline()).group(1))
    df = pd.read_csv(path, comment="#").dropna(subset=["lat", "lon"])
    return start, df


def route_points(df, every_m=3000):
    """出発点から約 every_m ごとの地点（と到着点）。"""
    idx, nxt = [], 0.0
    for i, d in enumerate(df.dist_m.ffill().fillna(0).values):
        if d >= nxt:
            idx.append(i); nxt = d + every_m
    if idx[-1] != len(df) - 1:
        idx.append(len(df) - 1)
    return df.iloc[idx][["lat", "lon"]].round(4).values.tolist()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ride"); ap.add_argument("outdir")
    ap.add_argument("--no-grid", action="store_true")
    a = ap.parse_args()
    start, df = load(a.ride)
    end = start + int(df.t_sec.max())
    t0, t1 = datetime.fromtimestamp(start, JST), datetime.fromtimestamp(end, JST)
    dates = dict(start_date=t0.strftime("%Y-%m-%d"), end_date=t1.strftime("%Y-%m-%d"))
    os.makedirs(a.outdir, exist_ok=True)

    # ルート上の地点（CSV）
    pts = route_points(df)
    csv = fetch(dict(COMMON, **dates, format="csv",
                     latitude=",".join(f"{p[0]}" for p in pts), longitude=",".join(f"{p[1]}" for p in pts)))
    meta_txt, data_txt = re.split(r"\n\s*\n", csv.strip(), maxsplit=1)
    import io
    data = pd.read_csv(io.StringIO(data_txt))
    hh = pd.to_datetime(data.iloc[:, 1])
    lo = pd.Timestamp(t0.replace(tzinfo=None, minute=0, second=0)) - pd.Timedelta(hours=1)
    hi = pd.Timestamp(t1.replace(tzinfo=None, minute=0, second=0)) + pd.Timedelta(hours=2)
    if data[(hh >= lo) & (hh <= hi)].iloc[:, 2:].isna().any().any():
        raise NotReady("走行時間帯の風データに欠損があります")
    open(os.path.join(a.outdir, "wind_open-meteo.csv"), "w", encoding="utf-8").write(csv.strip() + "\n")

    if a.no_grid:
        return
    # 周辺の規則格子（JSON、風マップ用）
    lats = np.arange(math.floor(df.lat.min() / DLAT) - 1, math.ceil(df.lat.max() / DLAT) + 2) * DLAT
    lons = np.arange(math.floor(df.lon.min() / DLON) - 1, math.ceil(df.lon.max() / DLON) + 2) * DLON
    LA, LO = np.meshgrid(np.round(lats, 4), np.round(lons, 4), indexing="ij")
    res = json.loads(fetch(dict(COMMON, **dates, latitude=",".join(map(str, LA.ravel())),
                                longitude=",".join(map(str, LO.ravel())))))
    if isinstance(res, dict):
        res = [res]
    keep = None
    out = []
    for (la, lo_), r in zip(zip(LA.ravel(), LO.ravel()), res):
        h = r["hourly"]
        if keep is None:
            ts = pd.to_datetime(h["time"])
            keep = [i for i, t in enumerate(ts) if lo <= t <= hi]
        hr = {k: [h[k][i] for i in keep] for k in ("time", "wind_speed_10m", "wind_direction_10m")}
        if any(v is None for v in hr["wind_speed_10m"] + hr["wind_direction_10m"]):
            raise NotReady("格子の風データに欠損があります")
        out.append(dict(latitude=float(la), longitude=float(lo_), utc_offset_seconds=r["utc_offset_seconds"], hourly=hr))
    json.dump(out, open(os.path.join(a.outdir, "wind_grid_open-meteo.json"), "w", encoding="utf-8"))
    print(f"wind: {len(pts)} route points, grid {len(lats)}x{len(lons)}, {len(keep)} hours")


if __name__ == "__main__":
    try:
        main()
    except NotReady as e:
        print(e, file=sys.stderr); sys.exit(2)
