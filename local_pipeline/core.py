"""
Ortak çekirdek: temizlik kuralları, çizge ve ölçüler tek yerde.

v1'de aynı ETL üç dosyada ayrı ayrı yazılıydı. Spark sürümü zamanla iki ek filtre
kazandı ve fark edilmeden başka bir çizge üretmeye başladı. Kurallar artık burada bir
kez duruyor. Lokal pipeline, harita üreticisi ve Spark aynı sabitleri okuyor,
tests/test_core.py ile tests/test_spark_parity.py de bunu denetliyor.

İki kelime bu dosyada ayrı tutulur, çünkü v1'deki asıl hata ikisini karıştırmaktı:
  ağırlık (weight)  : büyüdükçe bağ güçlenir. Yolculuk sayısı böyledir. PageRank ve Louvain ister.
  uzaklık (distance): büyüdükçe bağ zayıflar. Dakika böyledir. En kısa yol ve betweenness ister.
"""
from __future__ import annotations

import csv
import glob
from pathlib import Path
from typing import Dict, Iterable, Iterator, Optional, Set, Tuple, Union

import networkx as nx
import numpy as np
import pandas as pd

# ------------------------------------------------------------------ temizlik kuralları
MIN_DISTANCE = 0.0            # trip_distance bundan büyük olmalı
MAX_MINUTES = 300.0           # beş saatten uzun taksi yolculuğu kayıt hatası sayılır
SAME_ZONE_MIN_DISTANCE = 0.1  # aynı bölge içinde bundan kısa kayıt ölçüm gürültüsüdür

# Çizgeye kenar olarak girmek için yıllık alt sınır: günde ortalama bir yolculuk. Bir sonucu
# bu sayı belirliyorsa o sonuç bulgu değildir, threshold_sweep() bunu görmek için var.
MIN_TRIPS = 365

# Poligonlar arası bu kadar boşluk sayısallaştırma payı sayılır, bölgeler bitişiktir.
TOUCHING_M = 30.0

COLUMNS = ["pickup_datetime", "PULocationID", "DOLocationID", "trip_distance", "trip_duration_minutes"]
KEYS = ["PULocationID", "DOLocationID", "weekend", "hour"]
SUMS = ["trips", "seconds"]   # süre tam saniye: toplamı ne okuma sırasına ne de araca (Pandas, Spark) bağlı

# TLC her araç türünü başka kolon adlarıyla yayınlıyor: (biniş, iniş, mesafe).
RAW_LAYOUTS = [
    ("tpep_pickup_datetime", "tpep_dropoff_datetime", "trip_distance"),   # sarı taksi
    ("lpep_pickup_datetime", "lpep_dropoff_datetime", "trip_distance"),   # yeşil taksi
    ("pickup_datetime", "dropoff_datetime", "trip_miles"),                # Uber ve Lyft
]

# Betweenness'ın üç makul okuması. Hiçbiri yolculuk sayısını uzaklık saymaz.
DISTANCES = {"hops": None, "minutes": "minutes", "inv_trips": "inv_trips"}


# ------------------------------------------------------------------ ETL
def clean_mask(df: pd.DataFrame) -> pd.Series:
    """Kalacak satırlar. Boş (NaN) değer hiçbir karşılaştırmayı geçmez, yani elenir."""
    distance, minutes = df["trip_distance"], df["trip_duration_minutes"]
    same_zone = df["PULocationID"] == df["DOLocationID"]
    return ((distance > MIN_DISTANCE) & (minutes > 0) & (minutes <= MAX_MINUTES)
            & ~(same_zone & (distance < SAME_ZONE_MIN_DISTANCE)))


def raw_layout(columns: Iterable[str]) -> Optional[Tuple[str, str, str]]:
    """TLC'nin ham dosyasıysa (biniş, iniş, mesafe) kolonları. Projenin kendi biçimindeyse None."""
    columns = set(columns)
    if set(COLUMNS) <= columns:
        return None
    for layout in RAW_LAYOUTS:
        if set(layout) <= columns:
            return layout
    raise ValueError(f"Tanınmayan kolonlar: {', '.join(sorted(columns))}. Beklenen: {', '.join(COLUMNS)}")


def read_batches(paths: Union[str, Path, Iterable], rows: int = 2_000_000) -> Iterator[pd.DataFrame]:
    """Parquet ya da CSV'yi parça parça okur, hep COLUMNS kolonlarını verir. Birden çok yol ya da glob deseni olabilir."""
    for path in [paths] if isinstance(paths, (str, Path)) else paths:
        files = sorted(glob.glob(str(path)))
        if not files:
            raise FileNotFoundError(f"Veri dosyası bulunamadı: {path}")
        for name in files:
            if name.lower().endswith(".parquet"):
                import pyarrow.parquet as pq
                f = pq.ParquetFile(name)
                layout = raw_layout(f.schema_arrow.names)
                wanted = COLUMNS if layout is None else [*layout, "PULocationID", "DOLocationID"]
                for batch in f.iter_batches(batch_size=rows, columns=wanted):
                    yield _standard(batch.to_pandas(), layout)
            else:
                yield from pd.read_csv(name, usecols=COLUMNS, parse_dates=["pickup_datetime"], chunksize=rows)


def _standard(df: pd.DataFrame, layout: Optional[Tuple[str, str, str]]) -> pd.DataFrame:
    if layout is None:
        return df
    pickup, dropoff, distance = layout
    return pd.DataFrame({"pickup_datetime": df[pickup], "PULocationID": df["PULocationID"], "DOLocationID": df["DOLocationID"],
                         "trip_distance": df[distance], "trip_duration_minutes": (df[dropoff] - df[pickup]).dt.total_seconds() / 60})


def trips_by_hour(batches: Iterable[pd.DataFrame]) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """Yolculukları (biniş, iniş, hafta sonu mu, saat) kırılımında toplar.

    Sonraki her ölçü bu tablodan çıkar, ham veri bir kez ve parça parça okunur.
    Döner: tablo ve {"raw": ham satır, "kept": temizlikten geçen satır}.
    """
    total, raw, kept = None, 0, 0
    for df in batches:
        raw += len(df)
        df = df[clean_mask(df)]
        kept += len(df)
        when = pd.to_datetime(df["pickup_datetime"])
        part = pd.DataFrame({
            "PULocationID": df["PULocationID"].astype("int64"),
            "DOLocationID": df["DOLocationID"].astype("int64"),
            "weekend": when.dt.day_of_week >= 5,
            "hour": when.dt.hour.astype("int64"),
            "trips": 1,
            "seconds": (df["trip_duration_minutes"] * 60).round().astype("int64"),
        }).groupby(KEYS, as_index=False)[SUMS].sum()
        total = part if total is None else pd.concat([total, part]).groupby(KEYS, as_index=False)[SUMS].sum()
    if total is None:
        raise ValueError("Okunacak satır yok")
    return total, {"raw": raw, "kept": kept}


def write_table(by_hour: pd.DataFrame, count: Dict[str, int], path) -> None:
    """Toplanmış tabloyu, okunan satır sayılarıyla birlikte tek Parquet dosyasına yazar."""
    by_hour = by_hour.sort_values(KEYS, ignore_index=True)
    by_hour.attrs = {"rows": count}
    by_hour.to_parquet(path, index=False, compression="zstd")


def read_table(path) -> Optional[Tuple[pd.DataFrame, Dict[str, int]]]:
    """write_table'ın yazdığı dosya. `path` ham yolculuk verisiyse None döner."""
    if not (str(path).lower().endswith(".parquet") and Path(path).is_file()):
        return None
    import pyarrow.parquet as pq
    if pq.read_schema(path).names != KEYS + SUMS:
        return None
    by_hour = pd.read_parquet(path)
    return by_hour, by_hour.attrs["rows"]


def od_table(by_hour: pd.DataFrame, exclude: Iterable[int] = ()) -> pd.DataFrame:
    """Bölgeler arası yıllık tablo, eşiksiz. `exclude`: yer olmayan kimlikler (ör. NYC 264 ve 265)."""
    t = by_hour[by_hour["PULocationID"] != by_hour["DOLocationID"]]
    t = without(t, exclude)
    t = t.groupby(["PULocationID", "DOLocationID"], as_index=False)[SUMS].sum()
    return pd.DataFrame({
        "PULocationID": t["PULocationID"], "DOLocationID": t["DOLocationID"],
        "trip_count": t["trips"],
        "avg_duration": t["seconds"] / 60 / t["trips"],
    })


def during(by_hour: pd.DataFrame, weekend: Optional[bool] = None, hours: Optional[Iterable[int]] = None) -> pd.DataFrame:
    """Tablonun yalnız bu günleri ve saatleri. Saat biniş saatidir."""
    t = by_hour
    if weekend is not None:
        t = t[t["weekend"] == weekend]
    if hours is not None:
        t = t[t["hour"].isin(list(hours))]
    return t


def zone_load(by_hour: pd.DataFrame, exclude: Iterable[int] = ()) -> pd.Series:
    """Bölgenin yükü: orada başlayan ya da biten yolculuk. Bölge içi yolculuk bir kez sayılır.

    `exclude` kimliklerinin kendisi listeye girmez. Öbür ucu orada olan yolculuk ise sayılır:
    JFK'den şehir dışına giden de JFK'nin yüküdür.
    """
    out = by_hour.groupby("PULocationID")["trips"].sum()
    arrivals = by_hour[by_hour["PULocationID"] != by_hour["DOLocationID"]].groupby("DOLocationID")["trips"].sum()
    load = out.add(arrivals, fill_value=0).astype("int64").drop(list(exclude), errors="ignore")
    load.index.name = "zone"
    return load.sort_index()


def zone_trips(by_hour: pd.DataFrame, exclude: Iterable[int] = ()) -> int:
    """En az bir ucu gerçek bir bölge olan yolculuk sayısı. zone_load paylarının paydası."""
    exclude = list(exclude)
    nowhere = by_hour["PULocationID"].isin(exclude) & by_hour["DOLocationID"].isin(exclude)
    return int(by_hour.loc[~nowhere, "trips"].sum())


def without(t: pd.DataFrame, exclude: Iterable[int]) -> pd.DataFrame:
    """İki ucu da gerçek bölge olan yolculuklar. Çizge bunlardan kurulur."""
    exclude = list(exclude)
    return t[~t["PULocationID"].isin(exclude) & ~t["DOLocationID"].isin(exclude)]


# ------------------------------------------------------------------ çizge
def build_graph(od: pd.DataFrame, min_trips: int = MIN_TRIPS) -> nx.DiGraph:
    """Yönlü çizge. Her kenar hem ağırlığı (weight) hem uzaklıkları (minutes, inv_trips) taşır."""
    od = od[od["trip_count"] >= min_trips]
    if od.empty:
        raise ValueError(f"En az {min_trips} yolculuk yapılmış rota yok, eşiği --min-trips ile düşür")
    G = nx.DiGraph()
    # Sıralı ekleme: Louvain düğüm sırasına duyarlı, sonuç koşudan koşuya değişmesin.
    G.add_nodes_from(sorted(set(od["PULocationID"]) | set(od["DOLocationID"])))
    for r in od.itertuples(index=False):
        G.add_edge(int(r.PULocationID), int(r.DOLocationID), weight=int(r.trip_count),
                   minutes=float(r.avg_duration), inv_trips=1.0 / int(r.trip_count))
    return G


def total_flow(G: nx.DiGraph) -> int:
    return sum(w for _, _, w in G.edges(data="weight"))


def pagerank(G: nx.DiGraph, alpha: float = 0.85) -> Dict[int, float]:
    return nx.pagerank(G, alpha=alpha, max_iter=100, weight="weight")


def betweenness(G: nx.DiGraph, distance: str = "minutes") -> Dict[int, float]:
    """Köprü rolü. `distance` DISTANCES içinden seçilir.

    v1 burada weight="weight" geçiyordu. NetworkX o parametreyi UZAKLIK olarak okur, yani
    en yoğun rotalar en uzun, yılda 50 yolculuklu rotalar en kısa sayılıyordu. East Harlem
    South'un birinciliği bundan geliyordu.
    """
    if distance not in DISTANCES:
        raise ValueError(f"'{distance}' bir uzaklık değil. Seçenekler: {', '.join(DISTANCES)}")
    n = G.number_of_nodes()
    sample = {} if n <= 1000 else {"k": 500, "seed": 42}  # büyük çizgede örnekleme, tohum sabit
    return nx.betweenness_centrality(G, weight=DISTANCES[distance], **sample)


def undirected(G: nx.DiGraph) -> nx.Graph:
    """Yönsüz çizge, iki yönün yolculukları TOPLANARAK.

    G.to_undirected() iki yönde de kenar varsa ağırlıkları toplamaz, birini tutar. v1'de
    Louvain bu yüzden her bölge çiftinin yolculuklarının yalnız bir yönünü görüyordu.
    """
    H = nx.Graph()
    H.add_nodes_from(G)
    for u, v, w in G.edges(data="weight"):
        H.add_edge(u, v, weight=w + (H[u][v]["weight"] if H.has_edge(u, v) else 0))
    return H


def louvain_runs(G: nx.DiGraph, seeds: int = 50) -> list:
    """Her tohumun çözümü, iyiden kötüye: [(modülerlik, topluluklar), ...]. Topluluklar büyükten küçüğe."""
    H = undirected(G)
    runs = []
    for seed in range(seeds):
        found = nx.community.louvain_communities(H, weight="weight", seed=seed)
        runs.append((nx.community.modularity(H, found, weight="weight"), sorted(found, key=lambda c: (-len(c), min(c)))))
    return sorted(runs, key=lambda run: -run[0])


def communities(G: nx.DiGraph, seeds: int = 50) -> list:
    """Louvain toplulukları. Yöntem rastgele tohumla başlar, o yüzden tek koşu değil modülerliği en yüksek koşu alınır."""
    return louvain_runs(G, seeds)[0][1]


def mean_hops(G: nx.DiGraph) -> float:
    """En büyük parçada, yön gözetmeden ortalama en kısa yol (adım sayısı)."""
    H = nx.Graph(G.to_undirected(as_view=True))
    if H.number_of_nodes() < 2:
        return float("inf")
    return nx.average_shortest_path_length(H.subgraph(max(nx.connected_components(H), key=len)))


def ranks(scores) -> Dict[int, int]:
    """Skor sözlüğünden sıralama, 1 en yüksek. Eşitlikte küçük kimlik önce gelir."""
    items = scores.items()
    return {z: i for i, (z, _) in enumerate(sorted(items, key=lambda kv: (-kv[1], kv[0])), 1)}


# ------------------------------------------------------------------ bulguyu sınayan ölçüler
def flow_lost(G: nx.DiGraph, zones: Iterable[int]) -> float:
    """Bu bölgeler çıkınca kaybolan akış, yüzde. Yeniden yönlenme yok, yani bir üst sınır."""
    zones = set(zones)
    lost = sum(w for u, v, w in G.edges(data="weight") if u in zones or v in zones)
    return 100.0 * lost / total_flow(G)


def random_flow_lost(G: nx.DiGraph, k: int, draws: int = 2000, seed: int = 0) -> np.ndarray:
    """Rastgele k bölge çıkarmanın bedeli. 'En kritik beş' iddiası bununla kıyaslanır."""
    nodes = np.array(sorted(G))
    rng = np.random.default_rng(seed)
    edges = np.array([(u, v, w) for u, v, w in G.edges(data="weight")])
    out = np.empty(draws)
    for i in range(draws):
        picked = rng.choice(nodes, k, replace=False)
        out[i] = edges[np.isin(edges[:, 0], picked) | np.isin(edges[:, 1], picked), 2].sum()
    return 100.0 * out / edges[:, 2].sum()


def fragmentation(G: nx.DiGraph, od: pd.DataFrame, removed: Iterable[int]) -> Dict[str, float]:
    """Bölge çıkınca ağ kaç parçaya bölünüyor ve kopan parçalarda ne kadar yolculuk var?

    Parça sayısı tek başına yanıltır: tek bölgelik bir parça da bir parçadır. Bu yüzden
    kopan bölgelerin eşiksiz tablodaki bütün yolculukları da sayılır.
    """
    removed = set(removed)
    H = G.copy()
    H.remove_nodes_from(removed)
    parts = sorted(nx.weakly_connected_components(H), key=len, reverse=True)
    cut: Set[int] = set().union(*parts[1:]) if len(parts) > 1 else set()
    trips = int(od.loc[od["PULocationID"].isin(cut) | od["DOLocationID"].isin(cut), "trip_count"].sum())
    return {"components": len(parts), "cut_zones": len(cut), "cut_trips": trips,
            "cut_share_pct": 100.0 * trips / int(od["trip_count"].sum())}


def profile_similarity(od: pd.DataFrame) -> pd.DataFrame:
    """İki bölgenin gidiş ve geliş dağılımı ne kadar benzer? Kosinüs, 1 birebir aynı demek.

    v1 bunu Node2Vec ile soruyordu. Aynı ayarla iki koşunun ilk beş komşusu ortalama yüzde 29
    örtüşüyordu, yani cevap koşuya bağlıydı. Burada rastgelelik yok.
    """
    zones = sorted(set(od["PULocationID"]) | set(od["DOLocationID"]))
    out = od.pivot(index="PULocationID", columns="DOLocationID", values="trip_count")
    out = out.reindex(index=zones, columns=zones).fillna(0).to_numpy(float)
    v = np.hstack([m / np.maximum(m.sum(axis=1, keepdims=True), 1) for m in (out, out.T)])
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    return pd.DataFrame(v @ v.T, index=zones, columns=zones)


def threshold_sweep(od: pd.DataFrame, remove: int, thresholds: Iterable[int]) -> pd.DataFrame:
    """Aynı çıkarma, farklı kenar eşiği. Sonuç eşikle değişiyorsa eşiği anlatıyordur, şehri değil."""
    rows = []
    for t in thresholds:
        if od["trip_count"].max() < t:
            break
        G = build_graph(od, t)
        if remove in G:
            rows.append({"min_trips": t, "edges": G.number_of_edges(), **fragmentation(G, od, [remove])})
    return pd.DataFrame(rows)


def closure_table(load: pd.Series, neighbours: Dict[int, Set[int]], min_load: float = 0.0) -> pd.DataFrame:
    """Bölge kapanıp yolcusu bitişik bölgelere geçerse, o bölgelerin bugünkü yükü kaç katına çıkmalı?

    ratio = bölgenin yükü / bitişik bölgelerin toplam yükü. 0,2 demek komşular yüzde 20 fazlasını
    kaldırırsa yeter demek. 29 demek kaldıracak kimse yok demek. Eşik kullanmaz. Talep modeli
    değildir: yolcunun gerçekten komşu bölgeye gideceğini söylemez, yedek kapasiteyi ölçer.
    """
    rows = []
    for z, own in load.items():
        if own < min_load:
            continue
        near = sorted(neighbours.get(z, ()))
        spare = int(load.reindex(near).fillna(0).sum())
        rows.append({"zone": z, "load": int(own), "neighbours": len(near), "neighbour_load": spare,
                     "ratio": own / spare if spare else float("inf")})
    return pd.DataFrame(rows).sort_values("ratio", ascending=False, ignore_index=True)


def load_neighbours(path, max_gap_m: float = TOUCHING_M) -> Dict[int, Set[int]]:
    """build_nyc_neighbors.py çıktısını okur. Dosya yoksa boş sözlük döner (ör. sentetik şehirler)."""
    path = Path(path)
    out: Dict[int, Set[int]] = {}
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if float(r["gap_m"]) <= max_gap_m:
                    a, b = int(r["zone_a"]), int(r["zone_b"])
                    out.setdefault(a, set()).add(b)
                    out.setdefault(b, set()).add(a)
    return out
