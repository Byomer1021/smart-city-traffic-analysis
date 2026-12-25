"""
README, VERIFICATION.md ve sitede yazan sayılar, depodaki iki tablodan yeniden hesaplanarak.

  by_hour_2023.parquet         sarı ve yeşil taksi, Uber, Lyft: 271,6 milyon satırın saat kırılımlı toplamı
  by_hour_2023_yellow.parquet  yalnız sarı taksi, v1'in baktığı parça

Tabloların ham veriden çıktığını denetleyen test yavaştır ve 6,1 GB ister: pytest -m slow
"""
import glob
import json
from pathlib import Path

import pandas as pd
import pytest

from config.city_config import get_city_config
from local_pipeline import core

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/nyc"
JFK, LAGUARDIA, MIDTOWN_CENTER, EAST_VILLAGE, EAST_HARLEM_SOUTH, UPPER_EAST_SIDE_NORTH = 132, 138, 161, 79, 75, 236


@pytest.fixture(scope="module")
def cfg():
    return get_city_config("nyc")


@pytest.fixture(scope="module")
def every():
    return core.read_table(DATA / "by_hour_2023.parquet")


@pytest.fixture(scope="module")
def yellow():
    return core.read_table(DATA / "by_hour_2023_yellow.parquet")


@pytest.fixture(scope="module")
def G(every, cfg):
    return core.build_graph(core.od_table(every[0], cfg.pseudo_zones))


def closure(by_hour, cfg):
    big = 0.005 * core.zone_trips(by_hour, cfg.pseudo_zones)
    near = core.load_neighbours(DATA / "nyc_zone_neighbors.csv")
    t = core.closure_table(core.zone_load(by_hour, cfg.pseudo_zones), near, min_load=big)
    return t[t["neighbours"] > 0].reset_index(drop=True)  # Newark New Jersey'de, haritada komşusu yok


# ------------------------------------------------------------------ v2'nin bulguları
def test_rows(every, G):
    assert every[1] == {"raw": 271_587_306, "kept": 270_537_978}
    assert (G.number_of_nodes(), G.number_of_edges(), core.total_flow(G)) == (258, 30_870, 239_877_117)


def test_only_two_zones_would_double_the_load_next_door(every, cfg):
    t = closure(every[0], cfg)
    assert len(t) == 125 and t["zone"].tolist()[:2] == [JFK, LAGUARDIA]
    assert t["ratio"].round(2).tolist()[:3] == [2.63, 1.48, 0.78]


def test_the_top_five_do_not_depend_on_the_threshold(every, cfg):
    od = core.od_table(every[0], cfg.pseudo_zones)
    first5 = {frozenset(sorted((pr := core.pagerank(core.build_graph(od, t))), key=lambda n: -pr[n])[:5]) for t in (1, 50, 365, 3650)}
    assert first5 == {frozenset({JFK, LAGUARDIA, MIDTOWN_CENTER, 61, 230})}  # 61 Crown Heights North, 230 Times Sq


def test_counting_trips_finds_costlier_zones_than_pagerank(G):
    pr, trips = core.pagerank(G), {n: G.in_degree(n, "weight") + G.out_degree(n, "weight") for n in G}
    first5 = lambda s: sorted(s, key=lambda n: -s[n])[:5]
    assert core.flow_lost(G, first5(pr)) == pytest.approx(16.9, abs=0.05)
    assert core.flow_lost(G, first5(trips)) == pytest.approx(17.5, abs=0.05)


def test_louvain_draws_the_boroughs(G, cfg):
    from sklearn.metrics import adjusted_rand_score
    runs = core.louvain_runs(G)
    assert [len(c) for c in runs[0][1]] == [67, 62, 56, 53, 20]
    zones = sorted(G)
    fit = [adjusted_rand_score([cfg.districts[n] for n in zones], [next(i for i, c in enumerate(run) if n in c) for n in zones]) for _, run in runs]
    assert fit[0] == pytest.approx(0.847, abs=0.001) and min(fit) == pytest.approx(0.725, abs=0.001)
    same = sum(max(pd.Series([cfg.districts[n] for n in c]).value_counts()) for c in runs[0][1])
    assert same == 240


def test_the_first_zone_changes_with_the_hour(every, cfg):
    def first(weekend, hours):
        t = core.during(every[0], weekend, hours)
        load = core.zone_load(t, cfg.pseudo_zones)
        return load.idxmax(), round(100 * load.max() / core.zone_trips(t, cfg.pseudo_zones), 1)
    assert first(None, None) == (JFK, 4.4)
    assert first(False, range(4, 6)) == (JFK, 13.6)
    assert first(False, range(7, 10)) == (LAGUARDIA, 4.3)
    assert first(True, range(0, 4)) == (EAST_VILLAGE, 6.9)


def test_bridge_ranks_depend_on_the_definition(G):
    """Bu yüzden köprü sıralaması bulgu diye yazılmıyor."""
    rank = {d: core.ranks(core.betweenness(G, d)) for d in core.DISTANCES}
    assert {d: min(r, key=r.get) for d, r in rank.items()} == {"hops": JFK, "minutes": 14, "inv_trips": LAGUARDIA}  # 14 Bay Ridge
    assert [r[EAST_HARLEM_SOUTH] for r in rank.values()] == [31, 107, 20]


# ------------------------------------------------------------------ v1'in cümleleri
def test_v1_graph_is_still_reproduced(yellow):
    """Çekirdek yeniden yazılırken v1'in sayıları kaymadı: fark yalnız bilerek değiştirilenlerde."""
    by_hour, count = yellow
    G = core.build_graph(core.od_table(by_hour), 50)
    assert count == {"raw": 38_310_226, "kept": 37_401_069}
    assert (G.number_of_nodes(), G.number_of_edges(), core.total_flow(G)) == (258, 9_990, 35_420_777)
    top5 = sorted(core.pagerank(G).items(), key=lambda kv: -kv[1])[:5]
    assert [(z, round(s, 5)) for z, s in top5] == [
        (UPPER_EAST_SIDE_NORTH, 0.02573), (237, 0.02382), (MIDTOWN_CENTER, 0.02345), (JFK, 0.02260), (170, 0.01918)]
    assert core.flow_lost(G, [z for z, _ in top5]) == pytest.approx(34.1, abs=0.05)


def test_sixteen_pieces_came_from_the_data_and_the_threshold(every, yellow, cfg):
    pieces = {name: core.threshold_sweep(core.od_table(t[0], cfg.pseudo_zones), JFK, [1, 50, 1000])["components"].tolist()
              for name, t in (("bütün", every), ("sarı", yellow))}
    assert pieces == {"bütün": [1, 2, 1], "sarı": [1, 16, 54]}


def test_twenty_nine_times_is_a_yellow_taxi_number(every, yellow, cfg):
    t = closure(yellow[0], cfg)
    assert t["zone"].tolist()[:2] == [JFK, LAGUARDIA] and t["ratio"].round(1).tolist()[:2] == [29.4, 5.3]
    near = sorted(core.load_neighbours(DATA / "nyc_zone_neighbors.csv")[JFK])
    a, b = core.zone_load(every[0], cfg.pseudo_zones), core.zone_load(yellow[0], cfg.pseudo_zones)
    assert round(100 * b[JFK] / a[JFK], 1) == 19.6 and round(100 * b[near].sum() / a[near].sum(), 1) == 1.8


# ------------------------------------------------------------------ dosyalar birbirini tutuyor mu
def test_findings_file_is_from_this_code(every, cfg):
    found = json.loads((ROOT / "results/new_york_city/findings.json").read_text(encoding="utf-8"))
    assert found["min_trips"] == core.MIN_TRIPS and found["whole"]["rows"] == every[1]
    t = closure(every[0], cfg)
    assert [r["zone"] for r in found["whole"]["closure"]["top"]] == t["zone"].tolist()[:12]


@pytest.mark.slow
@pytest.mark.parametrize("table,kinds", [("by_hour_2023_yellow", ["yellow"]), ("by_hour_2023", ["yellow", "green", "fhvhv"])])
def test_tables_come_from_the_raw_files(table, kinds):
    patterns = [str(DATA / f"{kind}_tripdata_2023-*.parquet") for kind in kinds]
    if any(len(glob.glob(p)) != 12 for p in patterns):
        pytest.skip("NYC 2023 ham verisi yerelde yok")
    fresh, count = core.trips_by_hour(core.read_batches(patterns))
    saved, saved_count = core.read_table(DATA / f"{table}.parquet")
    assert count == saved_count
    pd.testing.assert_frame_equal(fresh.sort_values(core.KEYS, ignore_index=True), saved, check_dtype=False, check_exact=True)
