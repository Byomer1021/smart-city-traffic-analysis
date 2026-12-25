"""
==============================================================================
  Generic Akıllı Şehir Trafik Darboğazı Tespiti Pipeline
==============================================================================
  Herhangi bir şehir konfigürasyonu ile çalışır.
  Kullanım:
    python traffic_analysis_generic.py --city istanbul
    python traffic_analysis_generic.py --city nyc
    python traffic_analysis_generic.py --city ankara --trips 500000
    python traffic_analysis_generic.py --config custom_city.json
==============================================================================
"""

import pandas as pd
import numpy as np
import networkx as nx
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.gridspec import GridSpec
import seaborn as sns
import warnings
import glob
import os
import time
import argparse
import unicodedata
import sys
from pathlib import Path

warnings.filterwarnings("ignore")
plt.rcParams["font.family"] = "DejaVu Sans"
plt.rcParams["figure.dpi"] = 150
plt.rcParams["savefig.bbox"] = "tight"

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config.city_config import CityConfig, get_city_config, load_config_from_json
from local_pipeline import core
from local_pipeline.generate_data import generate_trip_data, save_data

COLORS = {
    "primary": "#1a73e8", "danger": "#dc3545", "warning": "#ffc107",
    "success": "#28a745", "dark": "#2c3e50", "light_bg": "#f8f9fa",
    "grid": "#e9ecef",
}


def slugify(name: str) -> str:
    """ASCII slug for folder/file names (drops accents, spaces→underscore)."""
    normalized = unicodedata.normalize("NFKD", name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    return ascii_name.lower().replace(" ", "_")


# =============================================================================
# ADIM 1: ETL
# =============================================================================
def find_trips(config: CityConfig, data: str = None, trips: int = 2_000_000) -> Path:
    """Verilen yol ya da glob deseni. Verilmezse sentetik veri, yoksa üretilerek."""
    if data:
        path = Path(data) if Path(data).is_absolute() else ROOT_DIR / data
        if not glob.glob(str(path)):
            raise FileNotFoundError(f"Veri dosyası bulunamadı: {path}")
        return path
    folder = ROOT_DIR / "results" / slugify(config.name)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slugify(config.name)}_trips.csv"
    if not path.exists():
        print(f"\n[!] Sentetik veri üretiliyor: {config.name}...")
        save_data(generate_trip_data(config, num_trips=trips), folder, slugify(config.name))
    return path


def edge_threshold(args) -> int:
    """--min-trips verilmediyse: gerçek, yıllık veride günde bir yolculuk. Sentetik veri bir yıl değildir, orada eşik yok."""
    return args.min_trips or (core.MIN_TRIPS if args.data else 1)


def load_trips(input_path, config: CityConfig):
    """Ham veriyi parça parça okuyup saat kırılımlı yolculuk tablosuna indirger.

    Kurallar local_pipeline/core.py içinde. Tablo eşiksizdir, bütün ölçüler ondan çıkar.
    Döner: tablo ve {"raw": ham satır, "kept": temizlikten geçen satır}.
    """
    print("=" * 70)
    print(f"  ADIM 1: VERİ TEMİZLEME: {config.name}")
    print("=" * 70)

    t0 = time.time()
    # Spark koşusunun yazdığı hazır tablo da kabul edilir, o zaman ham veri okunmaz.
    by_hour, count = core.read_table(input_path) or core.trips_by_hour(core.read_batches(input_path))
    removed = count["raw"] - count["kept"]
    print(f"  Ham kayıt: {count['raw']:,}")
    print(f"  Temizlenen: {removed:,} ({removed/count['raw']*100:.1f}%)")
    if config.pseudo_zones:
        lost = by_hour["trips"].sum() - core.without(by_hour, config.pseudo_zones)["trips"].sum()
        print(f"  Bir ucu yer olmayan kayıt: {lost:,} (kimlikler {config.pseudo_zones}, çizgeye girmez)")
    print(f"  ({time.time()-t0:.1f}s)")
    return by_hour, count


# =============================================================================
# ADIM 2: ÇİZGE İNŞASI
# =============================================================================
def build_graph(edge_df: pd.DataFrame, config: CityConfig, min_trips: int = 1) -> nx.DiGraph:
    print(f"\n  ADIM 2: ÇİZGE İNŞASI: {config.name}")
    print("=" * 70)

    G = core.build_graph(edge_df, min_trips)
    nx.set_node_attributes(G, {n: config.get_zone_name(n) for n in G}, "name")

    print(f"  Düğüm: {G.number_of_nodes()} | Kenar: {G.number_of_edges()} | Yolculuk: {core.total_flow(G):,}")
    print(f"  Yoğunluk: {nx.density(G):.4f}")
    return G


# =============================================================================
# ADIM 3: PAGERANK
# =============================================================================
def run_pagerank(G: nx.DiGraph, config: CityConfig, alpha=0.85) -> dict:
    print(f"\n  ADIM 3: PAGERANK: {config.name}")
    print("=" * 70)

    t0 = time.time()
    scores = core.pagerank(G, alpha)
    sorted_pr = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    print(f"  {'Sıra':<5} {'ID':<8} {'Bölge':<35} {'Skor':<12}")
    print("  " + "-" * 60)
    for rank, (node, score) in enumerate(sorted_pr[:15], 1):
        print(f"  {rank:<5} {node:<8} {config.get_zone_name(node):<35} {score:.6f}")

    print(f"  ({time.time()-t0:.3f}s)")
    return scores


# =============================================================================
# ADIM 3.5: MERKEZİLİK
# =============================================================================
def compute_centrality(G: nx.DiGraph) -> dict:
    """Yük ve köprü rolünün üç okuması. Üç okuma anlaşmıyorsa köprü sıralaması bulgu değildir."""
    print("\n  [EK] Merkezilik metrikleri...")
    return {
        "Yolculuk": {n: G.in_degree(n, "weight") + G.out_degree(n, "weight") for n in G},
        "Köprü (adım)": core.betweenness(G, "hops"),
        "Köprü (dakika)": core.betweenness(G, "minutes"),
        "Köprü (1/yolculuk)": core.betweenness(G, "inv_trips"),
    }


# =============================================================================
# ADIM 4: TOPLULUK TESPİTİ
# =============================================================================
def detect_communities(G: nx.DiGraph, config: CityConfig) -> dict:
    print(f"\n  ADIM 4: TOPLULUK TESPİTİ: {config.name}")
    print("=" * 70)

    scc = list(nx.strongly_connected_components(G))
    wcc = list(nx.weakly_connected_components(G))
    print(f"  SCC: {len(scc)} | WCC: {len(wcc)}")

    communities = core.communities(G)
    print(f"  Louvain topluluk: {len(communities)}")
    for i, comm in enumerate(communities[:5]):
        names = [config.get_zone_name(n) for n in sorted(comm)[:3]]
        print(f"    {i+1}. {len(comm)} bölge: {', '.join(names)}...")

    return {"strongly_connected": scc, "weakly_connected": wcc, "louvain": communities}


# =============================================================================
# ADIM 5: SİMÜLASYON
# =============================================================================
def simulate_bottleneck(G: nx.DiGraph, scores: dict, config: CityConfig, od: pd.DataFrame, top_k=5) -> dict:
    """PageRank sırasındaki ilk k bölgeyi teker teker çıkarır.

    `od` eşiksiz tablodur. Kopan parçaların sayısının yanında, o parçalarda gerçekte ne kadar
    yolculuk olduğunu da ölçmek için gerekir.
    """
    print(f"\n  ADIM 5: DARBOĞAZ SİMÜLASYONU: {config.name}")
    print("=" * 70)

    top_nodes = [n for n, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]]
    edges = G.number_of_edges()
    start = core.fragmentation(G, od, [])
    results = {
        "removed_nodes": [],
        "remaining_flow_pct": [100.0],
        "remaining_edges_pct": [100.0],
        "avg_path_length": [core.mean_hops(G)],
        "num_components": [start["components"]],
        "cut_share_pct": [start["cut_share_pct"]],
    }

    for i, node in enumerate(top_nodes, 1):
        gone = top_nodes[:i]
        G_sim = G.copy()
        G_sim.remove_nodes_from(gone)
        parts = core.fragmentation(G, od, gone)
        flow_pct = 100.0 - core.flow_lost(G, gone)
        edge_pct = G_sim.number_of_edges() / edges * 100
        name = config.get_zone_name(node)

        results["removed_nodes"].append((node, name))
        results["remaining_flow_pct"].append(flow_pct)
        results["remaining_edges_pct"].append(edge_pct)
        results["avg_path_length"].append(core.mean_hops(G_sim))
        results["num_components"].append(parts["components"])
        results["cut_share_pct"].append(parts["cut_share_pct"])

        print(f"  [-] {name:<35} Akış: {flow_pct:.1f}%  Kenar: {edge_pct:.1f}%  "
              f"Bileşen: {parts['components']} (kopan yolculuk payı %{parts['cut_share_pct']:.3f})")

    return results


# =============================================================================
# ADIM 6: GÖRSELLEŞTİRME
# =============================================================================
def create_visualizations(G, scores, centrality, communities, simulation, config, output_dir):
    print(f"\n  ADIM 6: GÖRSELLEŞTİRME: {config.name}")
    print("=" * 70)
    os.makedirs(output_dir, exist_ok=True)

    # --- VIZ 1: Dashboard ---
    fig = plt.figure(figsize=(20, 16))
    fig.suptitle(
        f"Trafik Darboğazı Analizi: {config.name}",
        fontsize=18, fontweight="bold", y=0.98, color=COLORS["dark"]
    )
    gs = GridSpec(2, 2, figure=fig, hspace=0.3, wspace=0.3)

    # Panel 1: Top 15 PageRank
    ax1 = fig.add_subplot(gs[0, 0])
    sorted_pr = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:15]
    names = [config.get_zone_name(n) for n, _ in sorted_pr]
    vals = [s for _, s in sorted_pr]
    colors = [COLORS["danger"] if i < 3 else COLORS["warning"] if i < 7 else COLORS["primary"]
              for i in range(len(vals))]

    bars = ax1.barh(range(len(names)), vals, color=colors, edgecolor="white")
    ax1.set_yticks(range(len(names)))
    ax1.set_yticklabels(names, fontsize=7)
    ax1.invert_yaxis()
    ax1.set_xlim(0, max(vals) * 1.08)
    ax1.set_xlabel("PageRank Skoru")
    ax1.set_title("En Kritik 15 Bölge", fontsize=12, fontweight="bold")
    ax1.set_facecolor(COLORS["light_bg"])
    ax1.grid(axis="x", alpha=0.3)
    for bar, v in zip(bars, vals):
        ax1.text(bar.get_width() + 0.0005, bar.get_y() + bar.get_height()/2,
                 f"{v:.4f}", va="center", fontsize=6)
    legend_elements = [
        mpatches.Patch(facecolor=COLORS["danger"], label="Kritik (Top 3)"),
        mpatches.Patch(facecolor=COLORS["warning"], label="Yüksek (4-7)"),
        mpatches.Patch(facecolor=COLORS["primary"], label="Orta (8-15)"),
    ]
    ax1.legend(handles=legend_elements, loc="lower right", fontsize=7)

    # Panel 2: Simülasyon
    ax2 = fig.add_subplot(gs[0, 1])
    steps = range(len(simulation["remaining_flow_pct"]))
    labels = ["Başlangıç"] + [n for _, n in simulation["removed_nodes"]]

    ax2.plot(steps, simulation["remaining_flow_pct"], "o-", color=COLORS["danger"], lw=2, ms=8, label="Akış %")
    ax2.plot(steps, simulation["remaining_edges_pct"], "s--", color=COLORS["primary"], lw=2, ms=6, label="Kenar %")
    ax2.fill_between(steps, simulation["remaining_flow_pct"], alpha=0.1, color=COLORS["danger"])
    ax2.set_xticks(list(steps))
    ax2.set_xticklabels(labels, rotation=45, ha="right", fontsize=6)
    ax2.set_ylabel("Yüzde (%)")
    ax2.set_title("Darboğaz Simülasyonu", fontsize=12, fontweight="bold")
    ax2.legend(fontsize=8)
    ax2.set_facecolor(COLORS["light_bg"])
    ax2.grid(alpha=0.3)
    ax2.set_ylim(0, 105)

    for i, (flow, name) in enumerate(zip(simulation["remaining_flow_pct"][1:],
                                          [n for _, n in simulation["removed_nodes"]])):
        prev = simulation["remaining_flow_pct"][i]
        drop = prev - flow
        if drop > 0:
            ax2.annotate(f"-{drop:.1f}%", xy=(i+1, flow), xytext=(i+1, flow-7),
                        fontsize=7, ha="center", color=COLORS["danger"], fontweight="bold")

    # Panel 3: PageRank, düpedüz saymaktan ne kadar ayrılıyor?
    ax3 = fig.add_subplot(gs[1, 0])
    trips = centrality["Yolculuk"]
    by_score, by_trips = core.ranks(scores), core.ranks(trips)
    ax3.scatter([trips[n] / 1e6 for n in scores], list(scores.values()), s=28, color=COLORS["primary"], alpha=0.6, edgecolors="white")
    busy = [n for n in scores if min(by_score[n], by_trips[n]) <= 30]
    apart = [max(busy, key=lambda n: side * (by_score[n] - by_trips[n])) for side in (1, -1)]  # iki yönde en çok ayrılan
    for n in dict.fromkeys(sorted(scores, key=scores.get, reverse=True)[:3] + apart):
        ax3.annotate(f"{config.get_zone_name(n)} ({by_score[n]}. / {by_trips[n]}.)", xy=(trips[n] / 1e6, scores[n]), xytext=(5, 5),
                     textcoords="offset points", ha="left" if trips[n] < 0.7 * max(trips.values()) else "right", fontsize=7, fontweight="bold")
    ax3.set_ylim(top=1.1 * max(scores.values()))
    ax3.set_xlabel("Yolculuk (milyon)")
    ax3.set_ylabel("PageRank")
    ax3.set_title("PageRank ve yolculuk sayısı (sıra: PageRank / yolculuk)", fontsize=12, fontweight="bold")
    ax3.set_facecolor(COLORS["light_bg"])
    ax3.grid(alpha=0.3)

    # Panel 4: Topluluk
    ax4 = fig.add_subplot(gs[1, 1])
    comm_sizes = sorted([len(c) for c in communities["louvain"]], reverse=True)
    comm_colors = plt.cm.Set3(np.linspace(0, 1, len(comm_sizes)))
    wedges, _, _ = ax4.pie(comm_sizes, labels=None, autopct=lambda p: f"{p:.1f}%" if p > 5 else "",
                            colors=comm_colors, startangle=90, pctdistance=0.75,
                            wedgeprops=dict(edgecolor="white", linewidth=2))
    ax4.add_patch(plt.Circle((0, 0), 0.55, fc="white"))
    ax4.text(0, 0, f"{len(communities['louvain'])}\nTopluluk", ha="center", va="center",
             fontsize=14, fontweight="bold", color=COLORS["dark"])
    ax4.set_title(f"Trafik Toplulukları: {config.name}", fontsize=12, fontweight="bold")
    leg_labels = [f"T{i+1} ({s} bölge)" for i, s in enumerate(comm_sizes[:8])]
    ax4.legend(wedges[:8], leg_labels, loc="center left", bbox_to_anchor=(1.0, 0.5), fontsize=8, frameon=False)

    plt.savefig(os.path.join(output_dir, "01_dashboard.png"), dpi=150, facecolor="white")
    plt.close()
    print("  [OK] 01_dashboard.png")

    # --- VIZ 2: Ağ Topolojisi ---
    fig, ax = plt.subplots(1, 1, figsize=(18, 14))
    fig.suptitle(f"{config.name} Trafik Ağı Topolojisi", fontsize=16, fontweight="bold")

    top_n = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:40]
    top_set = {n for n, _ in top_n}
    G_sub = G.subgraph(top_set).copy()

    # Koordinat varsa kullan, yoksa spring layout
    if config.coordinates and any(n in config.coordinates for n in G_sub.nodes()):
        pos = {}
        for n in G_sub.nodes():
            if n in config.coordinates:
                lat, lon = config.coordinates[n]
                pos[n] = (lon, lat)  # matplotlib x=lon, y=lat
            else:
                # Rastgele konumla
                pos[n] = (np.random.normal(29.0, 0.05), np.random.normal(41.0, 0.05))
    else:
        pos = nx.spring_layout(G_sub, k=2.5, iterations=80, weight="weight", seed=42)

    node_sizes = [scores.get(n, 0) * 30000 for n in G_sub.nodes()]

    # Topluluk renkleri
    node_comm = {}
    for i, comm in enumerate(communities["louvain"]):
        for n in comm:
            node_comm[n] = i
    node_colors = [node_comm.get(n, 0) for n in G_sub.nodes()]

    edge_ws = [G_sub[u][v]["weight"] for u, v in G_sub.edges()]
    max_w = max(edge_ws) if edge_ws else 1
    edge_widths = [0.5 + (w / max_w) * 3 for w in edge_ws]
    edge_alphas = [0.1 + (w / max_w) * 0.4 for w in edge_ws]

    for (u, v), width, alpha in zip(G_sub.edges(), edge_widths, edge_alphas):
        ax.annotate("", xy=pos[v], xytext=pos[u],
                    arrowprops=dict(arrowstyle="->", color="gray", alpha=alpha, lw=width,
                                   connectionstyle="arc3,rad=0.1"))

    nx.draw_networkx_nodes(G_sub, pos, ax=ax, node_size=node_sizes, node_color=node_colors,
                           cmap=plt.cm.Set2, alpha=0.85, edgecolors="white", linewidths=1.5)

    top15 = {n for n, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)[:15]}
    labels = {n: config.get_zone_name(n) for n in G_sub.nodes() if n in top15}
    nx.draw_networkx_labels(G_sub, pos, labels, ax=ax, font_size=6, font_weight="bold")

    ax.set_facecolor("#f0f2f5")
    ax.axis("off")

    plt.savefig(os.path.join(output_dir, "02_network_topology.png"), dpi=150, facecolor="white")
    plt.close()
    print("  [OK] 02_network_topology.png")

    # --- VIZ 3: Simülasyon Detay ---
    fig, axes = plt.subplots(1, 3, figsize=(18, 6))
    fig.suptitle(f"Darboğaz Simülasyonu: {config.name}", fontsize=14, fontweight="bold", y=1.02)
    labels = ["Başlangıç"] + [n for _, n in simulation["removed_nodes"]]

    ax = axes[0]
    ax.bar([s-0.15 for s in steps], simulation["remaining_flow_pct"], 0.3, color=COLORS["danger"], alpha=0.8, label="Akış")
    ax.bar([s+0.15 for s in steps], simulation["remaining_edges_pct"], 0.3, color=COLORS["primary"], alpha=0.8, label="Kenar")
    ax.set_xticks(list(steps)); ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=6)
    ax.set_ylabel("%"); ax.set_title("Kalan Kapasite"); ax.legend(fontsize=8); ax.grid(axis="y", alpha=0.3)

    ax = axes[1]
    # Parça sayısı tek başına yanıltır: tek bölgelik parça da parça sayılır. Eksende bu yüzden
    # kopan bölgelerdeki yolculuğun payı var, parça sayısı yalnız etiket.
    share = simulation["cut_share_pct"]
    ax.plot(steps, share, "o-", color=COLORS["primary"], lw=2, ms=8)
    for i in range(1, len(share)):
        if simulation["num_components"][i] != simulation["num_components"][i - 1]:
            ax.annotate(f"{simulation['num_components'][i]} parça, yolculuğun %{share[i]:.2f}'i".replace(".", ","),
                        xy=(i, share[i]), xytext=(0, 14), textcoords="offset points", ha="center", fontsize=9)
    ax.set_ylim(0, max(1.0, 1.3 * max(share)))
    ax.set_xticks(list(steps)); ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=6)
    ax.set_ylabel("Yolculuk payı (%)"); ax.set_title("Ana ağdan kopan bölgeler"); ax.grid(alpha=0.3)

    ax = axes[2]
    paths = [p if p != float("inf") else None for p in simulation["avg_path_length"]]
    vs = [(s, p) for s, p in zip(steps, paths) if p is not None]
    if vs:
        ax.plot([x[0] for x in vs], [x[1] for x in vs], "o-", color=COLORS["success"], lw=2, ms=8)
    ax.set_xticks(list(steps)); ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=6)
    ax.set_ylim(1, 1 + 1.6 * (max(p for _, p in vs) - 1) if vs else None)  # 1 adım alt sınırdır, eksen oradan başlar
    ax.set_ylabel("Ortalama adım"); ax.set_title("Ortalama en kısa yol"); ax.grid(alpha=0.3)

    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "03_simulation_detail.png"), dpi=150, facecolor="white")
    plt.close()
    print("  [OK] 03_simulation_detail.png")

    # --- VIZ 4: Merkezilik Heatmap ---
    fig, ax = plt.subplots(figsize=(14, 8))
    top20 = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:20]
    top20_nodes = [n for n, _ in top20]
    top20_names = [config.get_zone_name(n) for n in top20_nodes]

    # Her sütun kendi en yüksek değerine bölünür. En yüksek bölge ilk 20'de olmayabilir, o zaman 1,00 görünmez.
    metrics = {name: [values[n] / (max(values.values()) or 1) for n in top20_nodes] for name, values in {"PageRank": scores, **centrality}.items()}

    sns.heatmap(pd.DataFrame(metrics, index=top20_names), annot=True, fmt=".2f",
                cmap="YlOrRd", linewidths=0.5, ax=ax, cbar_kws={"label": "Normalize (0-1)"})
    ax.set_title(f"Merkezilik Karşılaştırması: {config.name} (köprü sütunları uzaklık tanımına göre değişiyor)", fontsize=13, fontweight="bold")

    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "04_centrality_heatmap.png"), dpi=150, facecolor="white")
    plt.close()
    print("  [OK] 04_centrality_heatmap.png")

    # --- VIZ 5: Dağılımlar ---
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    fig.suptitle(f"Ağ İstatistikleri: {config.name}", fontsize=14, fontweight="bold", y=1.02)

    weights = [d["weight"] for _, _, d in G.edges(data=True)]
    ax1.hist(weights, bins=50, color=COLORS["primary"], alpha=0.7, edgecolor="white")
    ax1.set_xlabel("Yolculuk Sayısı"); ax1.set_ylabel("Frekans")
    ax1.set_title("Kenar Ağırlık Dağılımı"); ax1.set_yscale("log"); ax1.grid(alpha=0.3)
    ax1.axvline(np.median(weights), color=COLORS["danger"], ls="--", label=f"Medyan: {np.median(weights):,.0f}")
    ax1.legend()

    degrees = [d for _, d in G.degree()]
    ax2.hist(degrees, bins=30, color=COLORS["success"], alpha=0.7, edgecolor="white")
    ax2.set_xlabel("Derece"); ax2.set_ylabel("Frekans"); ax2.set_title("Derece Dağılımı"); ax2.grid(alpha=0.3)
    ax2.axvline(np.mean(degrees), color=COLORS["danger"], ls="--", label=f"Ort: {np.mean(degrees):.1f}")
    ax2.legend()

    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "05_distributions.png"), dpi=150, facecolor="white")
    plt.close()
    print("  [OK] 05_distributions.png")

    # --- VIZ 6 (BONUS): Coğrafi harita (koordinat varsa) ---
    if config.coordinates and len(config.coordinates) > 5:
        create_geo_visualization(G, scores, communities, config, output_dir)


def create_geo_visualization(G, scores, communities, config, output_dir):
    """Coğrafi koordinatlar üzerinde çizge görselleştirmesi."""
    fig, ax = plt.subplots(figsize=(16, 12))
    fig.suptitle(f"{config.name}: Coğrafi Trafik Haritası", fontsize=16, fontweight="bold")

    # Topluluk renkleri
    node_comm = {}
    for i, comm in enumerate(communities["louvain"]):
        for n in comm:
            node_comm[n] = i
    cmap = plt.cm.Set2
    n_comms = max(node_comm.values()) + 1 if node_comm else 1

    # Düğümleri çiz
    for node in G.nodes():
        if node not in config.coordinates:
            continue
        lat, lon = config.coordinates[node]
        pr = scores.get(node, 0)
        size = max(pr * 50000, 30)
        comm_id = node_comm.get(node, 0)
        color = cmap(comm_id / max(n_comms, 1))

        ax.scatter(lon, lat, s=size, c=[color], alpha=0.7, edgecolors="white", linewidths=1, zorder=3)

        # Sadece yüksek PR skorlu düğümleri etiketle
        sorted_pr = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        top10_ids = {n for n, _ in sorted_pr[:10]}
        if node in top10_ids:
            ax.annotate(config.get_zone_name(node), xy=(lon, lat),
                       xytext=(5, 5), textcoords="offset points",
                       fontsize=6, fontweight="bold",
                       bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.8))

    # Kenarları çiz (top ağırlıklı)
    edge_data = [(u, v, G[u][v]["weight"]) for u, v in G.edges()
                 if u in config.coordinates and v in config.coordinates]
    edge_data.sort(key=lambda x: x[2], reverse=True)
    max_w = edge_data[0][2] if edge_data else 1

    for u, v, w in edge_data[:200]:  # En yoğun 200 kenar
        lat1, lon1 = config.coordinates[u]
        lat2, lon2 = config.coordinates[v]
        alpha = 0.05 + (w / max_w) * 0.3
        width = 0.3 + (w / max_w) * 2
        ax.annotate("", xy=(lon2, lat2), xytext=(lon1, lat1),
                    arrowprops=dict(arrowstyle="->", color="gray", alpha=alpha, lw=width))

    ax.set_xlabel("Boylam (Longitude)")
    ax.set_ylabel("Enlem (Latitude)")
    ax.set_facecolor("#f0f2f5")
    ax.grid(alpha=0.2)

    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "06_geo_map.png"), dpi=150, facecolor="white")
    plt.close()
    print("  [OK] 06_geo_map.png (Coğrafi harita)")


# =============================================================================
# SONUÇ RAPORU
# =============================================================================
def print_report(G, scores, communities, simulation, config):
    top5 = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:5]
    print(f"""
{'='*70}
  SONUÇ RAPORU: {config.name}
{'='*70}
  Ağ: {G.number_of_nodes()} düğüm, {G.number_of_edges()} kenar
  Toplam yolculuk: {sum(d['weight'] for _,_,d in G.edges(data=True)):,}

  En Kritik 5 Bölge:
    1. {config.get_zone_name(top5[0][0]):<35} ({top5[0][1]:.5f})
    2. {config.get_zone_name(top5[1][0]):<35} ({top5[1][1]:.5f})
    3. {config.get_zone_name(top5[2][0]):<35} ({top5[2][1]:.5f})
    4. {config.get_zone_name(top5[3][0]):<35} ({top5[3][1]:.5f})
    5. {config.get_zone_name(top5[4][0]):<35} ({top5[4][1]:.5f})

  Simülasyon:
    İlk düğüm çıkarıldığında akış kaybı: {100 - simulation['remaining_flow_pct'][1]:.1f}%
    5 düğüm çıkarıldığında akış kaybı:   {100 - simulation['remaining_flow_pct'][-1]:.1f}%
    Ana ağdan kopan bölgelerin yolculuk payı: %{simulation['cut_share_pct'][-1]:.3f}
      ({simulation['num_components'][0]} parçadan {simulation['num_components'][-1]} parçaya, sayı veriye ve kenar eşiğine bağlı, bkz. findings.py)

  Topluluk: {len(communities['louvain'])} adet
""")


# =============================================================================
# MAIN
# =============================================================================
def main():
    parser = argparse.ArgumentParser(description="Generic Trafik Darboğazı Analizi")
    parser.add_argument("--city", type=str, default="istanbul", help="Şehir (istanbul/nyc/ankara)")
    parser.add_argument("--config", type=str, default=None, help="JSON config dosyası (opsiyonel)")
    parser.add_argument("--data", type=str, default=None, help="Gerçek veri: CSV/Parquet yolu ya da glob deseni")
    parser.add_argument("--trips", type=int, default=2_000_000, help="Sentetik yolculuk sayısı")
    parser.add_argument("--top-k", type=int, default=5, help="Simülasyonda çıkarılacak düğüm")
    parser.add_argument("--min-trips", type=int, default=None, help=f"kenar için en az yolculuk, --data ile varsayılan {core.MIN_TRIPS}")
    args = parser.parse_args()

    # Config yükle
    if args.config:
        config = load_config_from_json(args.config)
    else:
        config = get_city_config(args.city)

    print(f"\n{'='*70}")
    print(f"  TRAFİK DARBOĞAZI ANALİZİ: {config.name.upper()}")
    print(f"{'='*70}")
    print(config.summary())

    results_dir = ROOT_DIR / "results" / slugify(config.name)
    data_file = find_trips(config, args.data, args.trips)
    print(f"\n[INFO] Veri: {data_file}")

    t0 = time.time()

    od = core.od_table(load_trips(data_file, config)[0], exclude=config.pseudo_zones)
    G = build_graph(od, config, edge_threshold(args))
    scores = run_pagerank(G, config)
    cent = compute_centrality(G)
    comms = detect_communities(G, config)
    sim = simulate_bottleneck(G, scores, config, od, top_k=args.top_k)
    create_visualizations(G, scores, cent, comms, sim, config, results_dir)
    print_report(G, scores, comms, sim, config)

    print(f"  Toplam süre: {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
