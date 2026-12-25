"""
Bulgular, onları yanlışlayabilecek ölçülerle birlikte.

Aynı sorular iki tabloya sorulur: bütün yolculuklara ve istenirse yalnız bir parçasına. v1 yalnız sarı
taksiye bakıyordu. İki cevabın farkı, bir cümlenin şehri mi yoksa veri setini mi anlattığını gösterir.

  closure      Hangi bölgenin yükünü komşuları kaldıramaz? (eşik kullanmaz)
  critical     En önemli bölgeler hangileri, PageRank yolculuk saymaktan fazlasını söylüyor mu?
  hours        Önemli bölge saate göre değişiyor mu?
  communities  Yolculuklardan çıkan topluluklar gerçek ilçelere benziyor mu, tohum değişince de mi?
  bridges      Köprü sıralaması uzaklık tanımına ne kadar bağlı?
  threshold    "JFK çıkınca ağ N parça" cümlesindeki N şehri mi anlatıyor, kenar eşiğini mi?
  similar      Hangi bölge hangisine benziyor?

  python local_pipeline/findings.py --city nyc --data data/nyc/by_hour_2023.parquet \
      --part data/nyc/by_hour_2023_yellow.parquet --part-name "yalnız sarı taksi"

Çıktı: results/<şehir>/findings.json ve 08-11 numaralı şekiller.
"""
import argparse
import collections
import json
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
from scipy.stats import spearmanr
from sklearn.metrics import adjusted_rand_score

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.city_config import get_city_config
from local_pipeline import core
from local_pipeline.traffic_analysis_generic import edge_threshold, find_trips, load_trips, slugify

# (ad, hafta sonu mu, saatler). Saat biniş saatidir, 07-10 = 07:00'dan 09:59'a.
SLOTS = [
    ("hafta içi şafak 04-06", False, range(4, 6)),
    ("hafta içi sabah 07-10", False, range(7, 10)),
    ("hafta içi akşam 16-19", False, range(16, 19)),
    ("hafta sonu gece 00-04", True, range(0, 4)),
]
THRESHOLDS = [1, 10, 50, 100, 365, 1000, 3650]
BIG_ZONE = 0.005    # yolculukların en az binde beşine dokunan bölge "büyük" sayılır
FAR_M = 800.0       # komşuluk tanımı genişleyince sonuç değişiyor mu diye bakılan ikinci mesafe

INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
ACCENT, REST = "#257de0", "#b4bac1"
LINES = ["#257de0", "#f47230", "#00b894"]
DISTRICTS = ["#257de0", "#f47230", "#f2a600", "#00b894", "#6a4ce2"]  # NYC'de birbirine değen ilçeler renk körlüğünde de ayrılıyor


# ------------------------------------------------------------------ ölçüler
def closure(by_hour, cfg, neighbour_file) -> dict:
    load = core.zone_load(by_hour, cfg.pseudo_zones)
    big = BIG_ZONE * core.zone_trips(by_hour, cfg.pseudo_zones)
    near = core.load_neighbours(neighbour_file)
    if not near:
        return {}
    t = core.closure_table(load, near, big)
    alone, t = t[t["neighbours"] == 0], t[t["neighbours"] > 0]
    far = core.closure_table(load, core.load_neighbours(neighbour_file, FAR_M), big)
    far = far[far["neighbours"] > 0]
    return {"big_zones": len(t), "median_ratio": round(float(t["ratio"].median()), 3),
            "no_neighbour": [cfg.get_zone_name(z) for z in alone["zone"]],
            "top": [{"zone": int(r.zone), "name": cfg.get_zone_name(r.zone), "load": int(r.load), "neighbours": int(r.neighbours),
                     "neighbour_load": int(r.neighbour_load), "ratio": round(float(r.ratio), 3)} for r in t.head(12).itertuples()],
            f"top_within_{FAR_M:g}_m": {cfg.get_zone_name(r.zone): round(float(r.ratio), 2) for r in far.head(3).itertuples()}}


def critical(od, load, cfg, min_trips) -> dict:
    G = core.build_graph(od, min_trips)
    pr, volume = core.pagerank(G), {n: G.in_degree(n, "weight") + G.out_degree(n, "weight") for n in G}
    first = lambda s, k=5: sorted(s, key=lambda n: -s[n])[:k]
    by_load, chance = core.ranks(load), core.random_flow_lost(G, 5)
    steps = [t for t in (1, 50, 365, 3650) if t <= od["trip_count"].max()]
    return {"top": [{"zone": int(z), "name": cfg.get_zone_name(z), "pagerank": round(pr[z], 5), "rank_by_trips": by_load[z]} for z in first(pr, 10)],
            "top5_by_threshold": {str(t): [cfg.get_zone_name(z) for z in first(core.pagerank(core.build_graph(od, t)))] for t in steps},
            "spearman_with_trips": round(float(spearmanr([pr[n] for n in G], [volume[n] for n in G])[0]), 3),
            "lost_pct": {"pagerank_top5": round(core.flow_lost(G, first(pr)), 1), "busiest5": round(core.flow_lost(G, first(volume)), 1),
                         "random5_mean": round(float(chance.mean()), 1), "random5_p95": round(float(np.percentile(chance, 95)), 1)}}


def hours(by_hour, cfg) -> list:
    year, out = core.ranks(core.zone_load(by_hour, cfg.pseudo_zones)), []
    for name, weekend, hrs in SLOTS:
        t = core.during(by_hour, weekend, hrs)
        load, trips = core.zone_load(t, cfg.pseudo_zones), core.zone_trips(t, cfg.pseudo_zones)
        out.append({"slot": name, "trips": trips,
                    "top": [{"zone": int(z), "name": cfg.get_zone_name(z), "share_pct": round(100 * int(n) / trips, 2), "rank_year": year[z]}
                            for z, n in load.sort_values(ascending=False).head(5).items()]})
    return out


def communities(G, cfg, seeds: int = 50) -> dict:
    runs, zones = core.louvain_runs(G, seeds), sorted(G)
    label = [[next(i for i, c in enumerate(run) if n in c) for n in zones] for _, run in runs]
    out = {"sizes": [len(c) for c in runs[0][1]], "modularity": round(runs[0][0], 4), "seeds": seeds,
           "counts": {str(k): v for k, v in sorted(collections.Counter(len(run) for _, run in runs).items())},
           "mean_ari_between_seeds": round(float(np.mean([adjusted_rand_score(a, b) for i, a in enumerate(label) for b in label[:i]])), 3)}
    if cfg.districts:
        real = [cfg.districts.get(n, "?") for n in zones]
        fit = [adjusted_rand_score(real, x) for x in label]
        groups = []
        for c in runs[0][1]:
            main, inside = collections.Counter(cfg.districts.get(n, "?") for n in c).most_common(1)[0]
            others = sorted(f"{cfg.get_zone_name(n)} ({cfg.districts.get(n, '?')})" for n in c if cfg.districts.get(n) != main)
            groups.append({"district": main, "zones": len(c), "from_that_district": inside, "others": others if len(others) <= 20 else len(others)})
        out["districts"] = {"in_main_district_pct": round(100 * sum(g["from_that_district"] for g in groups) / len(zones), 1),
                            "ari": round(fit[0], 3), "ari_worst_seed": round(min(fit), 3), "groups": groups}
    return out


def bridges(G, cfg, watch) -> dict:
    out = {}
    for d in core.DISTANCES:
        r = core.ranks(core.betweenness(G, d))
        out[d] = {"top": [cfg.get_zone_name(z) for z in sorted(r, key=r.get)[:5]],
                  "rank": {cfg.get_zone_name(z): r[z] for z in watch if z in r}}
    return out


def lookalikes(od, cfg, watch) -> dict:
    s = core.profile_similarity(od)
    return {cfg.get_zone_name(z): {cfg.get_zone_name(n): round(float(v), 2) for n, v in s[z].drop(z).nlargest(3).items()} for z in watch}


def measure(by_hour, count, cfg, neighbour_file, min_trips, hub=None) -> dict:
    """Bütün sorular, tek tabloya. `hub`: çıkarılacak bölge, verilmezse komşularına en ağır gelen."""
    od = core.od_table(by_hour, cfg.pseudo_zones)
    G, load = core.build_graph(od, min_trips), core.zone_load(by_hour, cfg.pseudo_zones)
    closed = closure(by_hour, cfg, neighbour_file)
    hub = hub or (closed["top"][0]["zone"] if closed else int(load.idxmax()))
    watch = [132, 138, 75] if cfg.name == "New York City" else [hub]
    return {"rows": count, "trips": core.zone_trips(by_hour, cfg.pseudo_zones),
            "trips_with_an_end_outside": int(by_hour["trips"].sum() - core.without(by_hour, cfg.pseudo_zones)["trips"].sum()),
            "graph": {"zones": G.number_of_nodes(), "edges": G.number_of_edges(), "trips": core.total_flow(G), "density": round(nx.density(G), 4)},
            "closure": closed, "critical": critical(od, load, cfg, min_trips), "hours": hours(by_hour, cfg),
            "communities": communities(G, cfg), "bridges": bridges(G, cfg, watch),
            "threshold": {"removed": cfg.get_zone_name(hub), "zone": hub,
                          "rows": json.loads(core.threshold_sweep(od, hub, THRESHOLDS).round(4).to_json(orient="records"))},
            "similar": lookalikes(od, cfg, watch[:2])}


def part_share(whole, part, cfg, neighbour_file, zones) -> dict:
    """Parça bütünü eşit temsil ediyor mu? Bir bölgede ve komşularında payı çok farklıysa oranlar şişer."""
    a, b = core.zone_load(whole, cfg.pseudo_zones), core.zone_load(part, cfg.pseudo_zones)
    near = core.load_neighbours(neighbour_file)
    share = lambda ids: round(100 * float(b.reindex(ids).fillna(0).sum()) / float(a.reindex(ids).sum()), 1)
    return {"all_trips_pct": round(100 * core.zone_trips(part, cfg.pseudo_zones) / core.zone_trips(whole, cfg.pseudo_zones), 1),
            "zones": {cfg.get_zone_name(z): {"own_pct": share([z]), "neighbours_pct": share(sorted(near[z]))} for z in zones}}


# ------------------------------------------------------------------ şekiller
def _axes(ax, title, note=None):
    ax.set_title(title, loc="left", fontsize=12, color=INK, fontweight="bold", pad=22 if note else 10)
    if note:
        ax.text(0, 1.02, note, transform=ax.transAxes, fontsize=9, color=MUTED, va="bottom")
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    ax.set_axisbelow(True)


def _tr(x, digits=1) -> str:
    return f"{x:,.{digits}f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _save(fig, path):
    fig.savefig(path, dpi=150, facecolor="white", bbox_inches="tight")
    plt.close(fig)


def figure_closure(whole, part, part_name, path):
    """Oran bir katsayı olduğu için eksen logaritmik: 2 kat ile yarısı 1'e eşit uzaklıkta durur."""
    rows = whole["top"][:10]
    y = np.arange(len(rows))
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.axvline(1, color=MUTED, lw=1, ls=(0, (4, 3)))
    if part:
        old = [part[r["zone"]] for r in rows]
        ax.hlines(y, [min(a, r["ratio"]) for a, r in zip(old, rows)], [max(a, r["ratio"]) for a, r in zip(old, rows)], color=GRID, lw=2, zorder=1)
        ax.scatter(old, y, s=52, facecolor="white", edgecolor=MUTED, lw=1.5, zorder=2)
        for i, v in enumerate(old):
            if v > 1:
                ax.text(v, i - 0.28, _tr(v), ha="center", va="bottom", fontsize=9, color=MUTED)
    ax.scatter([r["ratio"] for r in rows], y, s=78, color=[ACCENT if r["ratio"] > 1 else REST for r in rows], edgecolor="white", lw=1.5, zorder=3)
    for i, r in enumerate(rows):
        ax.text(r["ratio"], i - 0.28, _tr(r["ratio"], 1 if r["ratio"] > 1 else 2), ha="center", va="bottom", fontsize=9, color=INK)
    ax.set_xscale("log")
    ticks = [0.1, 0.2, 0.5, 1, 2, 5, 10, 30] if part else [0.1, 0.2, 0.5, 1, 2, 5]
    ax.set_xticks(ticks, [f"{t:g}".replace(".", ",") for t in ticks])
    ax.xaxis.set_minor_locator(plt.NullLocator())
    ax.set_yticks(y, [r["name"] for r in rows], color=INK)
    ax.set_ylim(len(rows) - 0.4, -0.9)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_xlabel("Bölgenin yolculukları / bitişik bölgelerin toplam yolculuğu (1: komşuların yükü ikiye katlanır, eksen logaritmik)", color=MUTED, fontsize=9)
    if part:
        ax.scatter([], [], s=78, color=ACCENT, label="bütün yolculuklar")
        ax.scatter([], [], s=52, facecolor="white", edgecolor=MUTED, lw=1.5, label=part_name)
        ax.legend(frameon=False, fontsize=9, labelcolor=INK, loc="lower right")
    over = sum(r["ratio"] > 1 for r in whole["top"])
    _axes(ax, f"Kapanınca komşularının yükünü ikiye katlayacak {over} büyük bölge var" if over else "Hiçbir büyük bölge komşularının yükünü ikiye katlamıyor",
          f"Yolculukların en az %{_tr(100 * BIG_ZONE)}'ine dokunan {whole['big_zones']} bölge içinden ilk 10.")
    _save(fig, path)


def share_by_hour(by_hour, cfg, zones, weekend) -> dict:
    """{bölge: [24 yüzde]}: o saatteki yolculukların ne kadarı bu bölgede başlıyor ya da bitiyor?"""
    slots = [core.during(by_hour, weekend, [h]) for h in range(24)]
    load = [core.zone_load(t, cfg.pseudo_zones) for t in slots]
    total = [max(core.zone_trips(t, cfg.pseudo_zones), 1) for t in slots]
    return {z: [round(100 * int(n.get(z, 0)) / m, 3) for n, m in zip(load, total)] for z in zones}


def figure_hours(series, path):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), sharey=True)
    for ax, weekend, title in zip(axes, (False, True), ("Hafta içi", "Hafta sonu")):
        for (name, data), color in zip(series.items(), LINES):
            ax.plot(range(24), data[weekend], color=color, lw=2, solid_capstyle="round", label=name)
        ax.set_xticks(range(0, 24, 3), [f"{h:02d}" for h in range(0, 24, 3)])
        ax.set_xlim(0, 23)
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_xlabel("Biniş saati", color=MUTED, fontsize=9)
        _axes(ax, title)
    # Üst sınır iki panelin de verisinden: panel başına ayarlanınca bir panelin tepesi kesiliyordu.
    axes[0].set_ylim(0, 1.06 * max(max(data[w]) for data in series.values() for w in (False, True)))
    axes[0].yaxis.set_major_locator(plt.MaxNLocator(6, integer=True))
    axes[0].yaxis.set_major_formatter(lambda v, _: f"%{v:.0f}")
    axes[0].set_ylabel("O saatteki yolculukların ne kadarı\nbu bölgede başlıyor ya da bitiyor", color=MUTED, fontsize=9)
    fig.suptitle("En önemli bölge saate göre değişiyor", x=0.07, ha="left", fontsize=13, fontweight="bold", color=INK, y=1.08)
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, fontsize=9, labelcolor=INK,
               loc="upper left", bbox_to_anchor=(0.063, 1.035), ncols=len(series))
    _save(fig, path)


def figure_threshold(whole, part, part_name, path):
    groups = [("bütün yolculuklar", whole, ACCENT)] + ([(part_name, part, REST)] if part else [])
    fig, ax = plt.subplots(figsize=(10, 4.2))
    width = 0.8 / len(groups)
    for i, (name, sweep, color) in enumerate(groups):
        n = {r["min_trips"]: r["components"] for r in sweep["rows"]}
        x = [k + (i - (len(groups) - 1) / 2) * width for k, t in enumerate(THRESHOLDS) if t in n]
        ax.bar(x, [n[t] for t in THRESHOLDS if t in n], width=width - 0.06, color=color, label=name)
        for a, t in zip(x, [t for t in THRESHOLDS if t in n]):
            ax.text(a, n[t], str(n[t]), ha="center", va="bottom", fontsize=9, color=INK)
    ax.set_xticks(range(len(THRESHOLDS)), [_tr(t, 0) for t in THRESHOLDS])
    ax.set_xlabel("Kenar sayılmak için yıllık en az yolculuk", color=MUTED, fontsize=9)
    ax.set_yticks([])
    ax.legend(frameon=False, fontsize=9, labelcolor=INK, loc="upper left")
    _axes(ax, f"{whole['removed']} çıkınca ağ kaç parça kalıyor?", "Sayıyı şehir değil, kullanılan veri ile seçilen eşik belirliyor." if part else None)
    ax.spines["left"].set_visible(False)
    _save(fig, path)


def load_shapes(path) -> dict:
    """{bölge: [halka, ...]}. TLC'nin çokgen arşivi. Koordinatlar düzlem üzerinde, olduğu gibi çizilir."""
    import shapefile
    out = {}
    for item in shapefile.Reader(str(path)).iterShapeRecords():
        ends = [*item.shape.parts[1:], len(item.shape.points)]
        out.setdefault(int(item.record["LocationID"]), []).extend(
            np.array(item.shape.points[a:b]) for a, b in zip(item.shape.parts, ends))
    return out


def figure_districts(G, cfg, shapes, path):
    """Solda yolculuklardan çıkan topluluklar, sağda gerçek ilçeler. Topluluk, çoğunluğunun ilçesinin rengini alır."""
    from matplotlib.collections import PolyCollection
    group = {}
    for c in core.communities(G):
        main = collections.Counter(cfg.districts[n] for n in c).most_common(1)[0][0]
        group.update({n: main for n in c})
    order = [d for d, _ in collections.Counter(group.values()).most_common()]
    color = dict(zip(order, DISTRICTS))
    right = sum(group[z] == cfg.districts.get(z) for z in group)
    fig, axes = plt.subplots(1, 2, figsize=(12, 6.2), gridspec_kw={"wspace": 0.02})
    for ax, of, title, note in ((axes[0], group, "Yolculuklardan çıkan topluluklar", "Algoritma haritayı görmedi, yalnız yolculuk sayılarını gördü."),
                                (axes[1], cfg.districts, "Gerçek ilçeler", f"{len(group)} bölgeden {right} tanesi iki haritada da aynı. Koyu çizgi: ayrıldıkları yerler.")):
        moved = [r for z, rings in shapes.items() for r in rings if z in group and group[z] != cfg.districts.get(z)]
        same = [(r, color.get(of.get(z), "#d9dde2")) for z, rings in shapes.items() for r in rings]
        ax.add_collection(PolyCollection([r for r, _ in same], facecolors=[c for _, c in same], edgecolors="white", linewidths=0.4))
        ax.add_collection(PolyCollection(moved, facecolors="none", edgecolors=INK, linewidths=0.9))
        for d in order:  # etiketler iki haritada aynı yerde dursun diye hep gerçek ilçeden
            rings = [r for z, rs in shapes.items() if cfg.districts.get(z) == d for r in rs]
            x, y = np.median([r.mean(axis=0) for r in rings], axis=0)
            every = np.vstack(rings)
            tall = np.ptp(every[:, 1]) > 1.5 * np.ptp(every[:, 0])  # ince uzun ilçede etiket haritayı örter, sola yazılır
            if tall:
                x = every[np.abs(every[:, 1] - y) < 0.05 * np.ptp(every[:, 1]), 0].min() - 0.05 * np.ptp(every[:, 1])
            ax.text(x, y, d, ha="right" if tall else "center", va="center", fontsize=10, fontweight="bold", color=INK,
                    bbox=dict(boxstyle="round,pad=0.25", facecolor="white", edgecolor="none", alpha=0.85))
        ax.autoscale()
        ax.set_aspect("equal")
        _axes(ax, title, note)
        ax.axis("off")
    _save(fig, path)


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser(description="Bulgular ve onları sınayan ölçüler")
    ap.add_argument("--city", default="nyc")
    ap.add_argument("--data", default=None, help="tablo, CSV/Parquet yolu ya da glob deseni. Verilmezse sentetik veri")
    ap.add_argument("--part", default=None, help="aynı verinin bir parçasından yapılmış tablo, karşılaştırma için")
    ap.add_argument("--part-name", default="yalnız bir parçası")
    ap.add_argument("--min-trips", type=int, default=None, help=f"kenar için en az yolculuk, --data ile varsayılan {core.MIN_TRIPS}")
    args = ap.parse_args()
    args.min_trips = edge_threshold(args)

    t0 = time.time()
    cfg = get_city_config(args.city)
    folder, out_dir = ROOT_DIR / "data" / args.city, ROOT_DIR / "results" / slugify(cfg.name)
    out_dir.mkdir(parents=True, exist_ok=True)
    neighbour_file = folder / f"{args.city}_zone_neighbors.csv"

    by_hour, count = load_trips(find_trips(cfg, args.data), cfg)
    whole = measure(by_hour, count, cfg, neighbour_file, args.min_trips)
    found, part, ratio = {"city": cfg.name, "min_trips": args.min_trips, "whole": whole}, None, None
    if args.part:
        piece, n = load_trips(find_trips(cfg, args.part), cfg)
        part = {"name": args.part_name, **measure(piece, n, cfg, neighbour_file, args.min_trips, whole["threshold"]["zone"])}
        if whole["closure"]:
            over = [r["zone"] for r in whole["closure"]["top"] if r["ratio"] > 1]
            part["share_of_whole"] = part_share(by_hour, piece, cfg, neighbour_file, over)
            ratio = core.closure_table(core.zone_load(piece, cfg.pseudo_zones), core.load_neighbours(neighbour_file)).set_index("zone")["ratio"].to_dict()
        found["part"] = part
    (out_dir / "findings.json").write_text(json.dumps(found, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")

    if whole["closure"]:
        figure_closure(whole["closure"], ratio, args.part_name, out_dir / "08_closure.png")
    picked = [138, 161, 79] if args.city == "nyc" else [int(z) for z in core.zone_load(by_hour, cfg.pseudo_zones).nlargest(3).index]
    share = {w: share_by_hour(by_hour, cfg, picked, w) for w in (False, True)}
    figure_hours({cfg.get_zone_name(z): {w: share[w][z] for w in share} for z in picked}, out_dir / "09_hours.png")
    figure_threshold(whole["threshold"], part and part["threshold"], args.part_name, out_dir / "10_threshold.png")
    shapes = folder / "taxi_zones.zip"
    if cfg.districts and shapes.exists():
        figure_districts(core.build_graph(core.od_table(by_hour, cfg.pseudo_zones), args.min_trips), cfg, load_shapes(shapes), out_dir / "11_districts.png")

    print(json.dumps(found, ensure_ascii=False, indent=1))
    print(f"\n[OK] {out_dir / 'findings.json'} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
