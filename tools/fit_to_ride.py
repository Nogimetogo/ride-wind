#!/usr/bin/env python3
"""FIT ファイルを analyze_ride.py が読む ride.csv（5秒間引き）に変換する。

python3 tools/fit_to_ride.py ride.fit out/ride.csv
出力: 先頭行 "# start_unix=<UNIX秒>"、列 t_sec,lat,lon,speed_ms,dist_m,cadence,alt_m,temp_c
位置のない記録（屋内・GPS未測位）は除く。各5秒枠の最初の記録を残す。
"""
import argparse, io, os

import fitdecode

SEMI = 180 / 2 ** 31
COLS = ["t_sec", "lat", "lon", "speed_ms", "dist_m", "cadence", "alt_m", "temp_c"]


def records(fit_bytes):
    with fitdecode.FitReader(io.BytesIO(fit_bytes)) as fr:
        for frame in fr:
            if not (isinstance(frame, fitdecode.FitDataMessage) and frame.name == "record"):
                continue
            v = {f.name: f.value for f in frame.fields if f.value is not None}
            if "timestamp" not in v or "position_lat" not in v or "position_long" not in v:
                continue
            yield dict(ts=int(v["timestamp"].timestamp()),
                       lat=v["position_lat"] * SEMI, lon=v["position_long"] * SEMI,
                       speed=v.get("enhanced_speed", v.get("speed")),
                       dist=v.get("distance"), cad=v.get("cadence"),
                       alt=v.get("enhanced_altitude", v.get("altitude")), temp=v.get("temperature"))


def convert(fit_bytes, step=5):
    """(start_unix, CSV本文) を返す。位置つきの記録がなければ None。"""
    recs = list(records(fit_bytes))
    if not recs:
        return None
    start = recs[0]["ts"]
    out, last_bin = [], None
    fmt = lambda x, f: "" if x is None else f.format(x)
    for r in recs:
        t = r["ts"] - start
        b = t // step
        if b == last_bin:
            continue
        last_bin = b
        out.append(",".join([str(t), f"{r['lat']:.5f}", f"{r['lon']:.5f}", fmt(r["speed"], "{:.2f}"),
                             fmt(r["dist"], "{:.0f}"), fmt(r["cad"] or 0, "{:.0f}"), fmt(r["alt"], "{:.1f}"),
                             fmt(r["temp"], "{:.0f}")]))
    return start, "\n".join([f"# start_unix={start}", ",".join(COLS)] + out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fit"); ap.add_argument("out")
    a = ap.parse_args()
    res = convert(open(a.fit, "rb").read())
    if res is None:
        raise SystemExit("位置情報のある記録がありません")
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    open(a.out, "w", encoding="utf-8").write(res[1])
    print(f"{a.out}: start_unix={res[0]}, {res[1].count(chr(10)) - 2} rows")


if __name__ == "__main__":
    main()
