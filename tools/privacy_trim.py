"""公開用に、スタート/ゴール地点の半径R m以内の点を走行データから取り除く（プライバシーゾーン）。

python tools/privacy_trim.py data/2026-12-05/ride.csv public/data/2026-12-05/ride.csv --radius 500
途中で同じ範囲を通った点も消える。先頭行のコメント（# start_unix=...）は保持する。
"""
import argparse, math
import pandas as pd


def dist_m(lat1, lon1, lat2, lon2):
    k = math.pi / 180
    x = (lon2 - lon1) * k * math.cos((lat1 + lat2) / 2 * k)
    y = (lat2 - lat1) * k
    return 6371000 * (x * x + y * y) ** 0.5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--radius", type=float, default=500)
    ap.add_argument("--zones", help="追加の固定ゾーン CSV（lat,lon,radius_m）。公開リポジトリには入れない")
    a = ap.parse_args()
    with open(a.src, encoding="utf-8") as fh:
        lines = fh.read().splitlines(True)
    head = [l for l in lines if l.startswith("#")]
    df = pd.read_csv(a.src, comment="#")
    pos = df.dropna(subset=["lat", "lon"])
    pos = pos[(pos.lat != 0) | (pos.lon != 0)]
    zones = [(pos.lat.iloc[0], pos.lon.iloc[0], a.radius), (pos.lat.iloc[-1], pos.lon.iloc[-1], a.radius)]
    if a.zones:
        z = pd.read_csv(a.zones)
        zones += list(zip(z.lat, z.lon, z.radius_m))
    keep = df.apply(lambda r: all(dist_m(r.lat, r.lon, zl, zo) > zr for zl, zo, zr in zones), axis=1)
    import os; os.makedirs(os.path.dirname(a.dst) or ".", exist_ok=True)
    with open(a.dst, "w", encoding="utf-8", newline="") as fh:
        fh.writelines(head)
        df[keep].to_csv(fh, index=False)
    print(f"{a.src}: {len(df)} -> {int(keep.sum())} rows (removed {int((~keep).sum())} within {a.radius:.0f} m)")


if __name__ == "__main__":
    main()
