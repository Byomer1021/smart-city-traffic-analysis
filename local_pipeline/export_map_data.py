"""
Haritanın verisini yazar: results/<şehir>/map_data.json

Kullanım:
  python local_pipeline/export_map_data.py --city nyc --data data/nyc/by_hour_2023.parquet

Sayıların hepsi core.py'den gelir. Harita (web/map.js) yalnız kapatma hesabını kendisi yapar,
çünkü hangi bölgenin kapanacağını okuyan seçer. O hesabı da tests/test_map.py denetler.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import networkx as nx

from config.city_config import get_city_config
from local_pipeline import core
from local_pipeline.traffic_analysis_generic import edge_threshold, find_trips, load_trips, slugify

TOP_ROUTES = 300  # haritada çizilen rota. Hesaplar bütün kenarlarla yapılır.


def by_clock(series) -> dict:
    """{'weekday': [24 sayı], 'weekend': [24 sayı]}. `series(hafta sonu mu, saat)` bir sayı döner."""
    return {name: [int(series(flag, h)) for h in range(24)] for name, flag in (("weekday", False), ("weekend", True))}


def map_data(by_hour, count, config, neighbours, min_trips: int = core.MIN_TRIPS) -> dict:
    G = core.build_graph(core.od_table(by_hour, config.pseudo_zones), min_trips)
    pr = core.pagerank(G)
    pr_rank = core.ranks(pr)

    year = core.zone_load(by_hour, config.pseudo_zones)
    slots = {(w, h): core.during(by_hour, w, [h]) for w in (False, True) for h in range(24)}
    load = {slot: core.zone_load(t, config.pseudo_zones) for slot, t in slots.items()}
    city = {slot: core.zone_trips(t, config.pseudo_zones) for slot, t in slots.items()}

    # Çizgeye giremeyen birkaç bölge de yazılır: yükleri azdır ama komşu toplamına girerler.
    nodes = []
    for z in sorted((z for z in year.index if z in config.coordinates), key=lambda z: (pr_rank.get(z, 10**6), z)):
        lat, lon = config.coordinates[z]
        nodes.append({
            "id": int(z), "name": config.get_zone_name(z), "lat": round(lat, 5), "lon": round(lon, 5),
            "pagerank": round(pr.get(z, 0), 6), "rank": pr_rank.get(z),
            "near": sorted(int(n) for n in neighbours.get(z, ()) if n in year.index),
            **by_clock(lambda w, h: load[w, h].get(z, 0)),
        })
    if not nodes:
        raise ValueError(f"{config.name} için koordinat yok, harita çizilemez")

    routes = sorted(G.edges(data="weight"), key=lambda e: -e[2])
    routes = [e for e in routes if e[0] in config.coordinates and e[1] in config.coordinates][:TOP_ROUTES]
    middle = lambda key: round(sum(n[key] for n in nodes) / len(nodes), 4)
    return {
        "city": {"name": config.name, "center_lat": middle("lat"), "center_lon": middle("lon"), "zoom": 11},
        "stats": {**count, "total_nodes": G.number_of_nodes(), "total_edges": G.number_of_edges(),
                  "total_flow": core.total_flow(G), "density": round(nx.density(G), 4), "min_trips": min_trips},
        "trips": by_clock(lambda w, h: city[w, h]),
        "nodes": nodes,
        "edges": [{"src": int(u), "dst": int(v), "weight": int(w)} for u, v, w in routes],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="İnteraktif haritanın verisi")
    ap.add_argument("--city", default="istanbul")
    ap.add_argument("--data", default=None, help="CSV/Parquet yolu ya da glob deseni, verilmezse sentetik veri")
    ap.add_argument("--trips", type=int, default=2_000_000, help="sentetik yolculuk sayısı")
    ap.add_argument("--min-trips", type=int, default=None, help=f"kenar için en az yolculuk, --data ile varsayılan {core.MIN_TRIPS}")
    args = ap.parse_args()

    config = get_city_config(args.city)
    by_hour, count = load_trips(find_trips(config, args.data, args.trips), config)
    near = core.load_neighbours(ROOT_DIR / "data" / args.city / f"{args.city}_zone_neighbors.csv")
    data = map_data(by_hour, count, config, near, edge_threshold(args))

    out = ROOT_DIR / "results" / slugify(config.name) / "map_data.json"
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[OK] {out} ({out.stat().st_size / 1024:.0f} KB): {len(data['nodes'])} bölge, {len(data['edges'])} rota")


if __name__ == "__main__":
    main()
