# ride-wind

ロードバイクの走行記録（Bryton）に、地点ごとの風（Open-Meteo / 気象庁MSM）を重ねて分析する。
`docs/` 以下はそのまま GitHub Pages で公開できる静的HTML。

## 構成
- `analyze_ride.py` … 分析スクリプト（pandas / numpy / matplotlib）
- `data/<日付>/ride.csv` … Bryton Active から取り出した走行データ（5秒間隔）
- `data/<日付>/wind_open-meteo.csv` … Open-Meteo Historical Forecast API の CSV（jma_msm, hourly wind_speed_10m / wind_direction_10m）
- `docs/<日付>/index.html` … レポート（地図・グラフ・集計CSV）
- `docs/<日付>/wind_map.html` … 風の粒子アニメ＋時間スライダー＋自転車位置の地図（`data/<日付>/wind_grid_open-meteo.json` があると `analyze_ride.py` が自動生成。本体は `tools/build_wind_map.py`）
- `data/<日付>/wind_grid_open-meteo.json` … ルート周辺の規則格子（緯度0.05°×経度0.0625°）で取得した Open-Meteo の JSON（jma_msm, hourly）

## 実行
```
python analyze_ride.py data/2026-12-05/ride.csv data/2026-12-05/wind_open-meteo.csv docs/2026-12-05 --title "2026-12-05 ライド × 風"
```

## 計算方法
- 風は格子点（約5km）ごとの毎時値を、各地点の通過時刻に u/v 成分で線形補間
- 進行方位は前後25mの点から計算
- 向かい風成分 = 風速 × cos(風向 − 進行方位)、自転車の高さ補正 ×0.65（`--height-factor`）
- 1km区間で 速度 = a + b×向かい風 + c×勾配 の重回帰

## 複数ライドの比較（docs/compare/）
```
python3 tools/compare_rides.py data docs/compare
```
- `data/` のライドをすべて読み、1km区間を「ライド平均との差」にしてから 速度 ~ 向かい風 + 勾配 を回帰（ライド固定効果、ライド単位のクラスタ頑健SE）
- 前半/後半の差の比較、一定パワーの物理モデル（80kg・CdA0.32・Crr0.005）との比較
- 強風日の選び方: 全49ライドのうち、ルート上の平均風速（MSM 10m、移動中）が 1.9 m/s 以上の11本（2026-12-06 時点）

## 公開（GitHub Pages）
公開リポジトリには、スタート/ゴールから半径500m以内の点を除いたデータと、それで分析し直した `docs/` を置く（元データはプロジェクトフォルダにのみ保管）。
```
bash tools/build_public.sh <公開リポジトリのパス> 500
```
- `tools/privacy_trim.py` … プライバシーゾーンの除去
- `tools/make_index.py` … `docs/index.html`（ライド一覧）を生成。新しいページは `docs/<名前>/index.html` に置けば一覧に載る
- Pages の設定: main ブランチの `/docs`

## Bryton からの自動取り込み（GitHub Actions）
`.github/workflows/bryton-import.yml` が毎日 18:00 / 23:00（日本時間）に `tools/auto_import.py` を実行し、新しいライドがあれば main に push する（Actions タブの「Run workflow」で手動実行も可）。
1. Bryton Active から直近30件を見て、未取り込みのライドの FIT をダウンロード（`tools/bryton.py`、非公式の方法。[intervalssync](https://github.com/jorge-huxley/intervalssync) を参考）
2. `tools/fit_to_ride.py` で 5秒間引きの ride.csv に変換（元データは一時フォルダのみ）
3. `tools/fetch_wind.py` で Open-Meteo（MSM）の地点別 CSV と格子 JSON を取得。まだ揃っていなければ次回に回す
4. プライバシーゾーンを除いて `data/<日付>/` に保存、`analyze_ride.py` で `docs/<日付>/` を作成
5. 複数ライド比較・区間タイム比較（`course_splits.py --merge` で既存ページに追加）・一覧を更新

取り込み済みの ID は `data/bryton_imported.json`。既存ライドと開始時刻が15分以内なら同じライドとみなす。

必要な Secrets（Settings → Secrets and variables → Actions）:
- `BRYTON_EMAIL` / `BRYTON_PASSWORD` … Bryton Active のログイン情報
- `PRIVACY_ZONES`（任意）… 固定プライバシーゾーンの CSV（`lat,lon,radius_m` の見出し行つき）

手元の FIT で試す: `python3 tools/auto_import.py --fit-dir <FITのフォルダ>`

注意: 自動取り込みしたライドの元データ（自宅周辺を含む）はどこにも保存しない（Bryton には残る）。`build_public.sh` で作り直すと、自動取り込み分の区間タイム比較が元データ側のページで上書きされるので、作り直す前に元データ側にも追加しておくこと。
