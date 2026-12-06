"""帰宅後の消費側集計（docs/training/）を作る。

python3 tools/training_page.py <docs>

docs/<日付>/summary.json（analyze_ride.py の出力）を集め、ライドごとの推定仕事量（kJ ≒ 消費kcal）、
走行時間、推定平均出力を一覧にし、週・月ごとに合計する。energy.csv / energy.json も出す
（食事・摂取側の記録と突き合わせるため。体重などの個人値は含めない）。
"""
import glob, json, os, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import theme


def load(docs):
    rows = []
    for f in sorted(glob.glob(os.path.join(docs, "*", "summary.json"))):
        day = os.path.basename(os.path.dirname(f))
        if not day[:4].isdigit():
            continue
        s = json.load(open(f, encoding="utf-8"))
        kj = s["power_mean"] * s["moving_h"] * 3.6
        rows.append({"day": day, "start": s.get("start_jst", day), "bike": s.get("bike", ""), "km": round(s["dist_km"], 1),
                     "moving_min": round(s["moving_h"] * 60), "kmh": round(s["avg_kmh"], 1), "power": round(s["power_mean"]),
                     "kj": round(kj), "kcal": round(kj), "cad": round(s["cad_mean"]) if s.get("cad_mean") else None,
                     "gain_m": round(s.get("gain_m") or 0), "wind_min": round(s.get("wind_time_min") or 0, 1)})
    return rows


def main():
    docs = sys.argv[1]
    rows = load(docs)
    out = os.path.join(docs, "training"); os.makedirs(out, exist_ok=True)
    keys = list(rows[0])
    with open(os.path.join(out, "energy.csv"), "w", encoding="utf-8") as fh:
        fh.write(",".join(keys) + "\n")
        for r in rows:
            fh.write(",".join("" if r[k] is None else str(r[k]) for k in keys) + "\n")
    json.dump(rows, open(os.path.join(out, "energy.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    html = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "training_page.html"), encoding="utf-8").read()
    html = (html.replace("__HEAD__", theme.head("../")).replace("__HEADER__", theme.header("../", "Training"))
                .replace("__FOOTER__", theme.footer()).replace("__DATA__", json.dumps(rows, ensure_ascii=False)))
    open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(html)
    theme.install_css(docs)
    print(f"{out}: {len(rows)} rides, total {sum(r['kcal'] for r in rows)} kcal")


if __name__ == "__main__":
    main()
