#!/usr/bin/env python3
"""Bryton Active から新しいライドを取り込み、風データを付けて公開ページを更新する（GitHub Actions 用）。

  BRYTON_EMAIL=... BRYTON_PASSWORD=... python3 tools/auto_import.py
  python3 tools/auto_import.py --fit-dir <FITファイルのフォルダ>   # Bryton を使わずローカルの FIT で試す

流れ（1ライドごと）:
  1. FIT をダウンロード → ride.csv（5秒間引き）に変換。元データは一時フォルダにだけ置く
  2. Open-Meteo（MSM）から風を取得（tools/fetch_wind.py）。まだ揃っていなければ次回に回す
  3. スタート/ゴール半径500m と固定ゾーン（環境変数 PRIVACY_ZONES の CSV、公開しない）を除いて data/<日付>/ に保存
  4. analyze_ride.py で docs/<日付>/ を作成
新しいライドがあれば、複数ライド比較・区間タイム比較（既存に追加）・一覧ページを作り直す。
取り込み済みの Bryton アクティビティ ID は data/bryton_imported.json に記録する。
既存ライドと開始時刻が15分以内のものは同じライドとみなして取り込まない。
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fit_to_ride  # noqa: E402

JST = timezone(timedelta(hours=9))
STATE = os.path.join(ROOT, "data", "bryton_imported.json")
PY = sys.executable


def run(*cmd):
    print("$", " ".join(os.path.relpath(c, ROOT) if os.path.isabs(c) else c for c in cmd), flush=True)
    return subprocess.run(cmd, cwd=ROOT).returncode


def existing_starts():
    out = {}
    for p in glob.glob(os.path.join(ROOT, "data", "*", "ride.csv")):
        m = re.search(r"start_unix=(\d+)", open(p, encoding="utf-8").readline())
        if m:
            out[int(m.group(1))] = os.path.basename(os.path.dirname(p))
    return out


def sources(a):
    """(id, 説明, FITバイトを返す関数) を古い順に。"""
    if a.fit_dir:
        for p in sorted(glob.glob(os.path.join(a.fit_dir, "*.fit"))):
            yield "file:" + os.path.basename(p), p, (lambda p=p: open(p, "rb").read())
        return
    import bryton
    email, pw = os.environ.get("BRYTON_EMAIL"), os.environ.get("BRYTON_PASSWORD")
    if not email or not pw:
        sys.exit("BRYTON_EMAIL / BRYTON_PASSWORD が設定されていません（リポジトリの Settings → Secrets）")
    s = bryton.login(email, pw)
    acts = bryton.list_activities(s, a.limit)
    print(f"Bryton: 直近 {len(acts)} 件のアクティビティ")
    for act in reversed(acts):
        yield act["_id"], act.get("name") or act.get("title") or "", (lambda i=act["_id"]: bryton.download_fit(s, i))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30, help="Bryton から見る直近のアクティビティ数")
    ap.add_argument("--fit-dir")
    ap.add_argument("--radius", type=float, default=500)
    a = ap.parse_args()

    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    starts = existing_starts()
    tmp = tempfile.mkdtemp(prefix="ride-raw-")  # 元データ（自宅周辺を含む）はここにだけ置く
    zones = None
    if os.environ.get("PRIVACY_ZONES", "").strip():
        zones = os.path.join(tmp, "zones.csv")
        open(zones, "w", encoding="utf-8").write(os.environ["PRIVACY_ZONES"].strip() + "\n")
    new, waiting, failed = [], [], []
    try:
        for aid, label, get_fit in sources(a):
            if aid in state:
                continue
            try:
                conv = fit_to_ride.convert(get_fit())
            except Exception as e:  # noqa: BLE001
                print(f"! {aid} {label}: FIT を読めませんでした: {e}"); failed.append(aid); continue
            if conv is None:
                print(f"- {aid} {label}: 位置情報なし（屋内など）→ 取り込まない")
                state[aid] = None; continue
            start, body = conv
            dup = next((f for s, f in starts.items() if abs(s - start) < 900), None)
            if dup:
                print(f"- {aid} {label}: 取り込み済みの {dup} と同じライド")
                state[aid] = dup; continue
            t0 = datetime.fromtimestamp(start, JST)
            day = t0.strftime("%Y-%m-%d")
            folder = day if not os.path.exists(os.path.join(ROOT, "data", day)) else day + t0.strftime("_%H%M")
            raw = os.path.join(tmp, "raw", folder)
            os.makedirs(raw, exist_ok=True)
            open(os.path.join(raw, "ride.csv"), "w", encoding="utf-8").write(body)
            rc = run(PY, os.path.join(ROOT, "tools", "fetch_wind.py"), os.path.join(raw, "ride.csv"), raw)
            if rc == 2:
                print(f"… {folder}: 風データがまだ揃っていないので次回に回します"); waiting.append(folder); continue
            if rc:
                print(f"! {folder}: 風データの取得に失敗"); failed.append(folder); continue
            dd = os.path.join(ROOT, "data", folder)
            os.makedirs(dd, exist_ok=True)
            trim = [PY, os.path.join(ROOT, "tools", "privacy_trim.py"), os.path.join(raw, "ride.csv"),
                    os.path.join(dd, "ride.csv"), "--radius", str(a.radius)] + (["--zones", zones] if zones else [])
            if run(*trim):
                shutil.rmtree(dd); failed.append(folder); continue
            for f in ("wind_open-meteo.csv", "wind_grid_open-meteo.json"):
                if os.path.exists(os.path.join(raw, f)):
                    shutil.copy(os.path.join(raw, f), dd)
            if run(PY, os.path.join(ROOT, "analyze_ride.py"), os.path.join(dd, "ride.csv"),
                   os.path.join(dd, "wind_open-meteo.csv"), os.path.join(ROOT, "docs", folder),
                   "--title", f"{day} ライド × 風"):
                shutil.rmtree(dd); shutil.rmtree(os.path.join(ROOT, "docs", folder), ignore_errors=True)
                failed.append(folder); continue
            state[aid] = folder
            starts[start] = folder
            new.append(folder)
            print(f"+ {folder}: 取り込みました（{label}）")

        if new:
            run(PY, os.path.join(ROOT, "tools", "compare_rides.py"), os.path.join(ROOT, "data"),
                os.path.join(ROOT, "docs", "compare"))
            # 区間タイム比較は元データ（出発/到着を含む）で計算し、既存ページに追加する
            for c in sorted(glob.glob(os.path.join(ROOT, "courses", "*.json"))):
                cid = json.load(open(c, encoding="utf-8"))["id"]
                out = os.path.join(ROOT, "docs", f"course-{cid}")
                if os.path.isdir(out):
                    run(PY, os.path.join(ROOT, "tools", "course_splits.py"), os.path.join(tmp, "raw"), c, out, "--merge")
            open(os.path.join(ROOT, "docs", ".nojekyll"), "a").close()
            run(PY, os.path.join(ROOT, "tools", "make_index.py"), os.path.join(ROOT, "docs"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)

    msg = f"新規 {len(new)} 件" + (f": {', '.join(new)}" if new else "")
    if waiting:
        msg += f" / 風データ待ち: {', '.join(waiting)}"
    if failed:
        msg += f" / 失敗: {', '.join(failed)}"
    print(msg)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(f"### Bryton 取り込み\n{msg}\n")
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(f"new={' '.join(new)}\n")
    if failed and not new:
        sys.exit(1)


if __name__ == "__main__":
    main()
