"""
NYC taksi bölgelerinin komşuluk tablosunu üretir.

Bitişiklik centroid uzaklığından değil, poligonların kendisinden hesaplanır. JFK gibi
büyük bölgelerde centroid komşudan kilometrelerce uzakta kalır, centroid'e bakmak onu
olduğundan da yalnız gösterirdi.

Kullanım (taxi_zones.shp için önce build_nyc_centroids.py --download):
  pip install pyshp shapely
  python local_pipeline/build_nyc_neighbors.py
Çıktı: data/nyc/nyc_zone_neighbors.csv (zone_a, zone_b, gap_m)

Dosya 1 km'ye kadar olan çiftleri tutar, "bitişik" sayılacak boşluğu okuyan taraf seçer
(core.load_neighbours, varsayılan 30 m). Böylece sonucun bu tanıma ne kadar bağlı olduğu ölçülebilir.
"""
import argparse
import csv
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
FEET_TO_M = 1200 / 3937  # EPSG:2263, US survey foot


def main() -> None:
    ap = argparse.ArgumentParser(description="Bitişik taksi bölgelerini bul")
    ap.add_argument("--shapes", default=str(ROOT_DIR / "data/nyc/taxi_zones"), help="taxi_zones.shp'nin bulunduğu klasör")
    ap.add_argument("--max-gap-m", type=float, default=1000.0, help="Dosyaya yazılacak en büyük boşluk")
    ap.add_argument("--output", default=str(ROOT_DIR / "data/nyc/nyc_zone_neighbors.csv"))
    args = ap.parse_args()

    import shapefile
    from shapely.geometry import shape

    shp = next(Path(args.shapes).rglob("taxi_zones.shp"), None)
    if shp is None:
        raise FileNotFoundError(f"taxi_zones.shp yok: {args.shapes}")
    zones = {}
    for rec in shapefile.Reader(str(shp)).iterShapeRecords():
        zone, poly = int(rec.record["LocationID"]), shape(rec.shape.__geo_interface__).buffer(0)
        zones[zone] = zones[zone].union(poly) if zone in zones else poly  # aynı kimlik birden çok kayıtta olabilir

    ids, rows = sorted(zones), []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            gap = zones[a].distance(zones[b]) * FEET_TO_M
            if gap <= args.max_gap_m:
                rows.append((a, b, round(gap, 1)))
    with open(args.output, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["zone_a", "zone_b", "gap_m"])
        w.writerows(rows)
    print(f"[OK] {len(ids)} bölge, {len(rows)} yakın çift -> {args.output}")


if __name__ == "__main__":
    main()
