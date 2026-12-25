"""サイト共通の見た目（ヘッダー・フッター・CSS配置・matplotlib の配色）。
各生成スクリプトから import して使う。CSS 本体は tools/site.css（docs/assets/site.css にコピーされる）。
ページはすべて docs/ 直下か docs/<名前>/ に置く前提で、root は "" か "../"。
"""
import os, shutil

SITE = "Velo Ride Lab"
TAGLINE = ("Ride | Wind | Data", "Cycling logs by Nogime togo")
NAV = [("Rides", ""), ("Compare", "compare/"), ("Splits", "course-hamura/"), ("Portfolio", "https://nogimetogo.com/")]
CSS_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site.css")

# matplotlib / ページ内チャートで使う色（site.css の変数と同じ値）
INK, MUTED, LINE, BG = "#202020", "#77736d", "#e1ded8", "#f7f7f5"
HEAD, TAIL, CALM, ACCENT, STEEL = "#b4493b", "#3e7a69", "#9a968f", "#a8835a", "#3f6f8f"


def install_css(docs_dir):
    """docs/assets/site.css を置く（どの生成スクリプトから呼んでもよい）。"""
    d = os.path.join(docs_dir, "assets")
    os.makedirs(d, exist_ok=True)
    shutil.copyfile(CSS_SRC, os.path.join(d, "site.css"))


def head(root):
    return (f'<link rel="stylesheet" href="{root}assets/site.css">\n'
            '<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 16 16%22%3E'
            '%3Crect width=%2216%22 height=%2216%22 fill=%22%23202020%22/%3E%3Cpath d=%22M3 6h7M3 9h10M3 12h5%22 stroke=%22%23f7f7f5%22/%3E%3C/svg%3E">')


def header(root, active=None):
    links = []
    for label, href in NAV:
        url = href if href.startswith("http") else (root + href or "./")
        cur = ' aria-current="page"' if label == active else ""
        links.append(f'<a href="{url}"{cur}>{label}</a>')
    return (f'<header class="site-header"><div class="inner">'
            f'<a class="brand" href="{root or "./"}">{SITE}</a>'
            f'<p class="brand-tagline">{TAGLINE[0]}<br>{TAGLINE[1]}</p>'
            f'<nav class="site-nav">{"".join(links)}</nav></div></header>')


def footer():
    return ('<footer class="site-footer"><span>風データ: Open-Meteo（気象庁MSM）／ 地図: OpenStreetMap・地理院タイル</span>'
            '<span><a href="https://github.com/sponsors/Nogimetogo">Sponsor ♥</a>　Copyright 2026 Nogime togo</span></footer>')


def mpl_style():
    """matplotlib をサイトのトーン（背景同色・細い軸・グレー文字）に合わせる。"""
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
        "axes.edgecolor": "#bdb9b2", "axes.linewidth": .6, "axes.labelcolor": MUTED, "axes.titlecolor": INK,
        "axes.titleweight": "normal", "axes.titlesize": 11, "axes.labelsize": 9,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": "#ebe8e3", "grid.linewidth": .6,
        "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelsize": 8, "ytick.labelsize": 8,
        "xtick.major.size": 0, "ytick.major.size": 0,
        "legend.frameon": False, "legend.fontsize": 8, "text.color": INK,
        "axes.prop_cycle": __import__("cycler").cycler(color=[INK, HEAD, STEEL, ACCENT, TAIL]),
    })


def diverging_cmap():
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list("rw_div", [STEEL, "#e9e6e0", HEAD])
