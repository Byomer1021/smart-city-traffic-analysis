"""
Çekirdek ölçülerin testleri. Hepsi elle kurulmuş küçük tablolar üzerinde, veri indirmeden çalışır.

v1'de bulunan her hatanın burada bir testi var. Hatayı geri koyarsan ilgili test kırılır.
"""
import numpy as np
import pandas as pd
import pytest

from local_pipeline import core


def trips(rows):
    """(biniş, iniş, saat, adet[, dakika]) satırlarından ham yolculuk tablosu. 2023-01-02 pazartesi."""
    out = []
    for pu, do, hour, n, *minutes in rows:
        out += [(f"2023-01-02 {hour:02d}:15", pu, do, 2.0, minutes[0] if minutes else 10.0)] * n
    df = pd.DataFrame(out, columns=core.COLUMNS)
    df["pickup_datetime"] = pd.to_datetime(df["pickup_datetime"])
    return df


def table(rows):
    return core.trips_by_hour([trips(rows)])[0]


# ------------------------------------------------------------------ temizlik
def test_cleaning_rules_at_their_edges():
    df = pd.DataFrame({
        "PULocationID": [1, 1, 1, 1, 1, 1, 1], "DOLocationID": [2, 2, 2, 2, 1, 1, 2],
        "trip_distance":         [0.0, 1.0, 1.0, 1.0, 0.09, 0.1, np.nan],
        "trip_duration_minutes": [5.0, 0.0, 300.0, 300.1, 5.0, 5.0, 5.0],
    })
    assert core.clean_mask(df).tolist() == [False, False, True, False, False, True, False]


def test_batches_give_the_same_table_as_one_read():
    df = trips([(1, 2, 8, 5), (2, 1, 9, 3), (1, 2, 8, 4, 30.0), (3, 3, 23, 2)])
    whole, n1 = core.trips_by_hour([df])
    parts, n2 = core.trips_by_hour([df.iloc[:6], df.iloc[6:7], df.iloc[7:]])
    assert n1 == n2 == {"raw": 14, "kept": 14}
    pd.testing.assert_frame_equal(whole, parts)


@pytest.mark.parametrize("pickup,dropoff,distance", core.RAW_LAYOUTS)
def test_raw_tlc_files_need_no_conversion(tmp_path, pickup, dropoff, distance):
    """Sarı, yeşil ve uygulama dosyalarının kolon adları farklı, tablo aynı."""
    df = trips([(1, 2, 8, 5, 12.25), (2, 1, 9, 3, 30.0)])
    raw = pd.DataFrame({pickup: df["pickup_datetime"], dropoff: df["pickup_datetime"] + pd.to_timedelta(df["trip_duration_minutes"], unit="min"),
                        distance: df["trip_distance"], "PULocationID": df["PULocationID"], "DOLocationID": df["DOLocationID"], "tips": 1.0})
    raw.to_parquet(tmp_path / "raw_01.parquet", index=False)
    got, count = core.trips_by_hour(core.read_batches([tmp_path / "raw_*.parquet", tmp_path / "raw_01.parquet"]))
    want, _ = core.trips_by_hour([df, df])
    pd.testing.assert_frame_equal(got, want)
    assert count == {"raw": 16, "kept": 16}


def test_unknown_columns_are_refused(tmp_path):
    pd.DataFrame({"binis": [1], "inis": [2]}).to_parquet(tmp_path / "x.parquet", index=False)
    with pytest.raises(ValueError, match="Tanınmayan kolonlar"):
        list(core.read_batches(tmp_path / "x.parquet"))


def test_weekend_flag():
    df = trips([(1, 2, 8, 1)] * 2)
    df["pickup_datetime"] = pd.to_datetime(["2023-01-06 23:00", "2023-01-07 00:30"])  # cuma, cumartesi
    t, _ = core.trips_by_hour([df])
    assert t.set_index("hour")["weekend"].to_dict() == {23: False, 0: True}


# ------------------------------------------------------------------ tablolar
def test_od_table_averages_and_drops_trips_inside_a_zone():
    od = core.od_table(table([(1, 2, 8, 1, 10.0), (1, 2, 20, 3, 30.0), (1, 1, 8, 9)]))
    assert len(od) == 1
    assert od.loc[0, "trip_count"] == 4
    assert od.loc[0, "avg_duration"] == pytest.approx(25.0)


def test_pseudo_zones_leave_the_graph():
    """v1: 'Unknown' (264) ve 'Outside of NYC' (265) çizgede birer bölgeydi."""
    t = table([(1, 2, 8, 60), (1, 264, 8, 90), (265, 2, 8, 70)])
    G = core.build_graph(core.od_table(t, exclude=[264, 265]), 50)
    assert sorted(G) == [1, 2]
    assert core.without(t, [264, 265])["trips"].sum() == 60


def test_a_trip_out_of_town_still_loads_the_zone():
    """1'den şehir dışına giden 90 yolculuk 1'in yüküdür, iki ucu da bilinmeyen 5 yolculuk hiç kimsenin."""
    t = table([(1, 2, 8, 60), (1, 265, 8, 90), (264, 265, 8, 5)])
    assert core.zone_load(t, exclude=[264, 265]).to_dict() == {1: 150, 2: 60}
    assert core.zone_trips(t, exclude=[264, 265]) == 150


def test_zone_load_counts_each_trip_once_per_zone():
    t = table([(1, 2, 8, 5), (2, 1, 9, 3), (1, 1, 10, 4)])
    assert core.zone_load(t).to_dict() == {1: 12, 2: 8}
    assert core.zone_load(core.during(t, hours=range(8, 9))).to_dict() == {1: 5, 2: 5}
    assert core.zone_load(core.during(t, weekend=True)).empty


# ------------------------------------------------------------------ köprü rolü
@pytest.fixture
def busy_hub():
    """1 -> 9 -> 2 yoğun bir hat, 1 -> 2 doğrudan ama ıssız."""
    return core.build_graph(core.od_table(table([(1, 9, 8, 900), (9, 2, 8, 900), (1, 2, 8, 55)])), 50)


def test_the_busy_hub_is_the_bridge_when_trips_are_a_strength(busy_hub):
    b = core.betweenness(busy_hub, "inv_trips")
    assert b[9] > 0 and b[1] == b[2] == 0


def test_a_threshold_nothing_passes_is_explained():
    with pytest.raises(ValueError, match="--min-trips"):
        core.build_graph(core.od_table(table([(1, 2, 8, 3)])), 365)


def test_trip_count_as_a_distance_is_refused(busy_hub):
    """v1: yolculuk sayısı uzaklık diye geçiliyordu, ıssız rota 'kısa yol' sayılıyordu."""
    import networkx as nx
    assert nx.betweenness_centrality(busy_hub, weight="weight")[9] == 0  # v1'in gördüğü: köprü yok
    with pytest.raises(ValueError, match="uzaklık değil"):
        core.betweenness(busy_hub, "weight")


def test_undirected_graph_adds_both_directions():
    """v1: to_undirected() iki yönün yolculuklarından yalnız birini tutuyordu."""
    G = core.build_graph(core.od_table(table([(1, 2, 8, 100), (2, 1, 8, 60)])), 50)
    assert core.undirected(G)[1][2]["weight"] == 160
    assert G.to_undirected()[1][2]["weight"] != 160


def test_communities_come_from_the_best_of_many_seeds():
    """İki sıkı üçgen, aralarında zayıf bir bağ. Seçilen çözüm, bütün koşuların en yüksek modülerliklisi."""
    rows = [(a, b, 8, 90) for trio in ((1, 2, 3), (4, 5, 6)) for a in trio for b in trio if a != b] + [(3, 4, 8, 2)]
    G = core.build_graph(core.od_table(table(rows)), 1)
    runs = core.louvain_runs(G, seeds=8)
    assert core.communities(G, seeds=8) == runs[0][1] == [{1, 2, 3}, {4, 5, 6}]
    assert runs[0][0] == max(q for q, _ in runs)


# ------------------------------------------------------------------ parçalanma ve eşik
@pytest.fixture
def hub_with_quiet_zones():
    """9 numaralı merkez on sakin bölgeye yılda 60 yolculukla bağlı. Sakin bölgelerin çekirdekle
    de bağı var ama yılda 20 yolculuk, yani 50 eşiğinin altında kalıyor."""
    rows = [(1, 2, 8, 4000), (2, 9, 8, 4000), (9, 1, 8, 4000)]
    for z in range(100, 110):
        rows += [(9, z, 8, 60), (1, z, 8, 20)]
    return core.od_table(table(rows))


def test_component_count_comes_with_what_is_inside(hub_with_quiet_zones):
    od = hub_with_quiet_zones
    f = core.fragmentation(core.build_graph(od, 50), od, [9])
    assert f["components"] == 11 and f["cut_zones"] == 10
    assert f["cut_trips"] == 800 and f["cut_share_pct"] == pytest.approx(100 * 800 / 12800)


def test_threshold_sweep_exposes_the_artefact(hub_with_quiet_zones):
    """v1'in manşeti: 'JFK çıkınca ağ 16 parça'. Aynı çıkarma, düşük eşikte tek parça."""
    sweep = core.threshold_sweep(hub_with_quiet_zones, 9, [1, 50]).set_index("min_trips")["components"]
    assert sweep.to_dict() == {1: 1, 50: 11}


def test_nothing_removed_means_one_piece(hub_with_quiet_zones):
    od = hub_with_quiet_zones
    f = core.fragmentation(core.build_graph(od, 50), od, [])
    assert (f["components"], f["cut_trips"]) == (1, 0)


# ------------------------------------------------------------------ yük ve kapanma
def test_closure_compares_a_zone_with_its_neighbours():
    load = pd.Series({1: 1000, 2: 40, 3: 10, 4: 500, 5: 7})
    t = core.closure_table(load, {1: {2, 3}, 4: {1}}).set_index("zone")
    assert t.loc[1, "ratio"] == pytest.approx(20.0)
    assert t.loc[4, "ratio"] == pytest.approx(0.5)
    assert np.isinf(t.loc[5, "ratio"])  # komşusu olmayan bölgenin yedeği de yok
    assert list(core.closure_table(load, {1: {2, 3}}, min_load=500)["zone"]) == [4, 1]


def test_flow_lost_and_its_random_baseline(busy_hub):
    assert core.flow_lost(busy_hub, [9]) == pytest.approx(100 * 1800 / 1855)
    draws = core.random_flow_lost(busy_hub, 1, draws=300)
    assert draws.min() >= 0 and draws.max() <= 100
    assert np.array_equal(draws, core.random_flow_lost(busy_hub, 1, draws=300))  # tohum sabit


def test_ranks_break_ties_by_id():
    assert core.ranks({7: 0.5, 3: 0.5, 1: 0.9}) == {1: 1, 3: 2, 7: 3}


# ------------------------------------------------------------------ benzerlik
def test_zones_with_the_same_destinations_look_alike():
    """1 ve 2 aynı yerlere, aynı oranda gidiyor. 5 bambaşka bir yere."""
    s = core.profile_similarity(core.od_table(table([(1, 3, 8, 30), (1, 4, 8, 10), (2, 3, 8, 6), (2, 4, 8, 2), (5, 6, 8, 9)])))
    assert s.loc[1, 2] == pytest.approx(1.0)
    assert s.loc[1, 5] == pytest.approx(0.0)
    assert np.allclose(s, s.T)


# ------------------------------------------------------------------ hazır tablo
def test_table_survives_a_round_trip(tmp_path):
    by_hour, count = core.trips_by_hour([trips([(1, 2, 8, 5), (2, 1, 9, 3)])])
    core.write_table(by_hour, count, tmp_path / "by_hour.parquet")
    back, rows = core.read_table(tmp_path / "by_hour.parquet")
    pd.testing.assert_frame_equal(back, by_hour)
    assert rows == {"raw": 8, "kept": 8}


def test_raw_trips_are_not_mistaken_for_a_table(tmp_path):
    trips([(1, 2, 8, 5)]).to_parquet(tmp_path / "raw.parquet", index=False)
    assert core.read_table(tmp_path / "raw.parquet") is None
    assert core.read_table(tmp_path / "month_*.parquet") is None
