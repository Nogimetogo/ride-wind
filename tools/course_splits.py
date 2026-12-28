#!/usr/bin/env python3
"""同じコースを走ったライドを、チェックポイント区間ごとのタイムで比較するページを作る。

python3 tools/course_splits.py <ライドのディレクトリ> <コース定義JSON> <出力ディレクトリ>
  例: python3 tools/course_splits.py ../ride-wind-work/all_rides courses/hamura.json docs/course-hamura
  コース定義の detours に書いた寄り道は、区間タイム・距離・合計から除いて集計する。
  --merge: 既存の splits.json に新しいライドだけ足す（元データ全部が手元にないとき。自動取り込みで使用）

<ライドのディレクトリ>/<日付>/ride.csv（と wind_open-meteo.csv があれば風）を読み、
出発 → CP… → 折り返し → …CP → 到着 の全チェックポイントを順に通ったライドだけを対象にする。
区間タイムは「走行時間」（停車中を除く）: 前後どちらかのサンプルが 1 m/s 以上で、間隔が15秒以内の時間の合計。
出力は区間ごとの集計値だけ（緯度経度・地図は出さない）なので、元データに自宅周辺が含まれていても公開できる。
"""
import argparse, glob, json, math, os, sys
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import analyze_ride as A  # noqa: E402

JST = 9 * 3600
MOVE_MS, MAX_GAP = 1.0, 15


def dist_m(lat, lon, plat, plon):
    k = 111_320.0
    return np.hypot((lat - plat) * k, (lon - plon) * k * math.cos(math.radians(plat)))


def passes(d, p, r):
    """ポイント p の半径 r 以内に入った各「通過」について (最接近, 入った, 出た) の index を返す。"""
    dd = dist_m(d.lat.values, d.lon.values, p["lat"], p["lon"])
    inside = dd <= r
    out, i, n = [], 0, len(d)
    while i < n:
        if inside[i]:
            j = i
            while j < n and inside[j]:
                j += 1
            out.append((i + int(dd[i:j].argmin()), i, j))
            i = j
        else:
            i += 1
    return out


def boundaries(d, course):
    r = course["radius_m"]
    cps = course["checkpoints"]
    seq = cps + [course["turn"]] + cps[::-1]
    idx, zones, last = [0], [], 0
    for p in seq:
        cand = [c for c in passes(d, p, r) if c[0] > last]
        if not cand:
            return None
        last = cand[0][0]
        idx.append(last)
        zones.append(cand[0][1:])
    idx.append(len(d) - 1)
    # 出発と到着がほぼ同じ場所（往復）であること
    if dist_m(d.lat.values[-1], d.lon.values[-1], d.lat.values[0], d.lon.values[0]) > 2000:
        return None
    return idx, zones


def cut_detour(d, course, day):
    """コース定義の detours にある寄り道（累積距離 from_m〜to_m）を取り除き、時刻・距離を詰める。
    返り値は (取り除いた後のデータ, 取り除いた量 or None)。風の計算に使う unix は実時刻のまま。"""
    det = next((x for x in course.get("detours", []) if x["day"] == day), None)
    if det is None:
        return d, None
    a = int((d.dist_m >= det["from_m"]).values.argmax())
    b = int((d.dist_m >= det["to_m"]).values.argmax())
    if b <= a:
        sys.exit(f"{day}: detours の from_m / to_m が走行データの範囲にありません")
    t, v = d.t_sec.values, d.speed_ms.values
    dt = np.diff(t)[a:b]
    mov = (np.maximum(v[a + 1:b + 1], v[a:b]) >= MOVE_MS) & (dt <= MAX_GAP)
    cut = dict(name=det["name"], km=round(float(d.dist_m.values[b] - d.dist_m.values[a]) / 1000, 2),
               moving_s=int(dt[mov].sum()), elapsed_s=int(t[b] - t[a]))
    head, tail = d.iloc[:a + 1], d.iloc[b:].copy()
    tail["t_sec"] -= t[b] - t[a]
    tail["dist_m"] -= d.dist_m.values[b] - d.dist_m.values[a]
    return pd.concat([head, tail], ignore_index=True), cut


def section_names(course):
    cps = [c["name"] for c in course["checkpoints"]]
    turn = course["turn"]["name"]
    pts = ["出発"] + cps + [turn] + cps[::-1] + ["到着"]
    n = len(cps) + 1
    labels = [f"往路{'①②③④⑤⑥⑦⑧'[i]}" for i in range(n)] + [f"復路{'①②③④⑤⑥⑦⑧'[n - 1 - i]}" for i in range(n)]
    return [dict(label=labels[i], frm=pts[i], to=pts[i + 1]) for i in range(len(pts) - 1)]


def analyze(day_dir, course, hf):
    path = os.path.join(day_dir, "ride.csv")
    d = A.load_ride(path)
    bz = boundaries(d, course)
    if bz is None:
        return None
    idx, zones = bz
    wpath = os.path.join(day_dir, "wind_open-meteo.csv")
    has_wind = os.path.exists(wpath)
    if has_wind:
        meta, wind = A.load_wind(wpath)
        d = A.attach_wind(d, meta, wind, hf)
    d, cut = cut_detour(d, course, os.path.basename(day_dir.rstrip("/")))
    if cut:
        idx, zones = boundaries(d, course)
    t, v = d.t_sec.values, d.speed_ms.values
    dt = np.diff(t)
    mov = (np.maximum(v[1:], v[:-1]) >= MOVE_MS) & (dt <= MAX_GAP)
    in_cp = np.zeros(len(dt), bool)
    rests = []
    for i, j in zones:  # チェックポイント半径内での停車 = 休憩
        in_cp[i:j] = True
        rests.append(int((dt[i:j] * ~mov[i:j]).sum()))
    secs = []
    for a, b in zip(idx[:-1], idx[1:]):
        sl = slice(a, b)
        m = mov[sl]; w = dt[sl] * m
        moving = float(w.sum())
        km = (d.dist_m.values[b] - d.dist_m.values[a]) / 1000
        cad = d.cadence.values[a + 1:b + 1]
        cm = m & (cad > 0)
        s = dict(km=round(km, 2), moving_s=round(moving), elapsed_s=int(t[b] - t[a]),
                 stop_s=int((dt[sl] * (~m & ~in_cp[sl])).sum()),
                 kmh=round(km / moving * 3600, 2) if moving else None,
                 vmax=round(float(v[a:b + 1].max()) * 3.6, 1),
                 cad=round(float(np.average(cad[cm], weights=dt[sl][cm])), 0) if cm.any() else None,
                 climb_m=round(float(np.clip(np.diff(d.alt_m.values[a:b + 1]), 0, None).sum())))
        if has_wind:
            hw = d.headwind.values[a + 1:b + 1]
            ws = d.wind_ms.values[a + 1:b + 1]
            s["headwind"] = round(float(np.average(hw, weights=w)), 2) if moving else None
            s["wind"] = round(float(np.average(ws, weights=w)), 2) if moving else None
        secs.append(s)
    start = int(d.unix.iloc[0])
    tot_mov = sum(s["moving_s"] for s in secs)
    tot_km = (d.dist_m.values[-1] - d.dist_m.values[0]) / 1000
    cad_all = d.cadence.values[1:]
    cm = mov & (cad_all > 0)
    return dict(day=os.path.basename(day_dir.rstrip("/")),
                start_jst=pd.Timestamp(start + JST, unit="s").strftime("%Y-%m-%d %H:%M"),
                km=round(tot_km, 2), moving_s=tot_mov, elapsed_s=int(t[-1] - t[0]),
                kmh=round(tot_km / tot_mov * 3600, 2), vmax=round(float(v.max()) * 3.6, 1),
                cad=round(float(np.average(cad_all[cm], weights=dt[cm])), 0) if cm.any() else None,
                temp=round(float(d.temp_c.mean()), 1) if "temp_c" in d else None,
                has_wind=has_wind, sections=secs, rests=rests, **({"excluded": cut} if cut else {}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rides"); ap.add_argument("course"); ap.add_argument("out")
    ap.add_argument("--height-factor", type=float, default=0.65)
    ap.add_argument("--merge", action="store_true",
                    help="出力先の既存 splits.json に、<ライドのディレクトリ> のライドを追加・上書きする（自動取り込み用）")
    a = ap.parse_args()
    course = json.load(open(a.course, encoding="utf-8"))
    rides = []
    for dd in sorted(glob.glob(os.path.join(a.rides, "*", "ride.csv"))):
        r = analyze(os.path.dirname(dd), course, a.height_factor)
        if r:
            rides.append(r)
    old = os.path.join(a.out, "splits.json")
    if a.merge and os.path.exists(old):
        new_days = {r["day"] for r in rides}
        rides = [r for r in json.load(open(old, encoding="utf-8"))["rides"] if r["day"] not in new_days] + rides
        rides.sort(key=lambda r: r["start_jst"])
    os.makedirs(a.out, exist_ok=True)
    payload = dict(course=dict(id=course["id"], name=course["name"], note=course.get("note", ""),
                               sections=section_names(course)),
                   rides=rides, rule=f"走行時間 = 前後どちらかが {MOVE_MS:g} m/s 以上・間隔{MAX_GAP}秒以内のサンプル間の合計")
    json.dump(payload, open(os.path.join(a.out, "splits.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    rows = []
    for r in rides:
        for sec, s in zip(payload["course"]["sections"], r["sections"]):
            rows.append(dict(start=r["start_jst"], section=sec["label"], frm=sec["frm"], to=sec["to"], **s))
    pd.DataFrame(rows).to_csv(os.path.join(a.out, "splits.csv"), index=False)
    tpl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "course_page.html"), encoding="utf-8").read()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import theme
    theme.install_css(os.path.dirname(os.path.abspath(a.out)))
    html = (tpl.replace("__TITLE__", f"{course['name']} 区間タイム比較").replace("__HEAD__", theme.head("../"))
            .replace("__HEADER__", theme.header("../", "Splits")).replace("__FOOTER__", theme.footer())
            .replace("__DATA__", json.dumps(payload, ensure_ascii=False)))
    open(os.path.join(a.out, "index.html"), "w", encoding="utf-8").write(html)
    print(f"{len(rides)} rides matched course {course['id']} -> {a.out}")
    for r in rides:
        print(r["day"], r["km"], "%d:%02d:%02d" % (r["moving_s"] // 3600, r["moving_s"] % 3600 // 60, r["moving_s"] % 60),
              [("%d:%02d" % (s["moving_s"] // 60, s["moving_s"] % 60)) for s in r["sections"]])


if __name__ == "__main__":
    main()
