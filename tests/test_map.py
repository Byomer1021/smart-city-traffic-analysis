"""
Haritadaki kapatma hesabı (web/map.js) ile core.closure_table aynı sonucu vermeli.

Kural iki dilde yazılı, çünkü tarayıcıda Python yok. Bu dosya ikisinin ayrışmasını engeller.
Node yoksa atlanır.
"""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from config.city_config import CityConfig
from local_pipeline import core
from local_pipeline.export_map_data import map_data

ROOT = Path(__file__).resolve().parents[1]
YEAR = {"day": "all", "hour": None}

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node yok")


def js(expression, data):
    """`expression` içinde m = web/map.js, d = harita verisi, byId = kimlikten bölgeye."""
    code = ("const m = require(process.argv[1]);"
            "const d = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
            "const byId = Object.fromEntries(d.nodes.map((n) => [n.id, n]));"
            "const plain = (k, v) => v === Infinity ? 'inf' : v;"
            f"console.log(JSON.stringify({expression}, plain));")
    done = subprocess.run(["node", "-e", code, str(ROOT / "web/map.js")], input=json.dumps(data), capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def town():
    """On bölgelik rastgele bir şehir. 9 ve 10'un komşusu yok."""
    rng = np.random.default_rng(3)
    n = 4000
    df = pd.DataFrame({
        "pickup_datetime": pd.Timestamp("2023-01-01") + pd.to_timedelta(rng.integers(0, 14 * 24 * 60, n), unit="min"),
        "PULocationID": rng.integers(1, 11, n), "DOLocationID": rng.integers(1, 11, n),
        "trip_distance": 2.0, "trip_duration_minutes": rng.uniform(5, 40, n)})
    by_hour, count = core.trips_by_hour([df])
    near = {}
    for a, b in ((1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (1, 8), (2, 5)):
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    names = {z: f"Bölge {z}" for z in range(1, 11)}
    config = CityConfig(name="Deneme", country="-", zones=names, hotspots=[], secondary_hotspots=[], transport_hubs=[],
                        coordinates={z: (41 + z / 100, 29.0) for z in names})
    return by_hour, near, map_data(by_hour, count, config, near, min_trips=1)


@pytest.mark.parametrize("day,hour", [("all", None), ("weekday", None), ("weekend", 3), ("all", 17)])
def test_ratio_matches_python(town, day, hour):
    by_hour, near, data = town
    load = core.zone_load(core.during(by_hour, {"all": None, "weekday": False, "weekend": True}[day], None if hour is None else [hour]))
    python = core.closure_table(load, near).set_index("zone")["ratio"]
    browser = js(f"d.nodes.map((n) => [n.id, m.ratio(byId, n.id, {json.dumps({'day': day, 'hour': hour})})])", data)
    for zone, ratio in browser:
        assert float(ratio) == pytest.approx(python[zone])


def test_city_total_matches_python(town):
    by_hour, _, data = town
    assert js(f"m.trips(d.trips, {json.dumps(YEAR)})", data) == core.zone_trips(by_hour)


def test_no_trip_appears_or_disappears(town):
    """Kapanan yolculuklar ya komşuya gider ya ortada kalır. Toplam değişmez."""
    _, _, data = town
    r = js(f"m.close(byId, new Set([1, 2, 8, 9]), {json.dumps(YEAR)})", data)
    own = js(f"[1, 2, 8, 9].map((z) => m.trips(byId[z], {json.dumps(YEAR)}))", data)
    assert sum(r["extra"].values()) == pytest.approx(r["moved"])
    assert r["moved"] + r["stranded"] == sum(own)
    assert r["stranded"] == own[3]                      # 9'un komşusu yok
    assert not {"1", "2", "8", "9"} & set(r["extra"])   # kapalı bölge yük almaz


def test_a_closed_neighbour_passes_the_load_on(town):
    """1'in komşuları 2 ve 8. İkisi de kapalıysa yük bir sonraki halkaya, 3, 5 ve 7'ye geçer."""
    _, _, data = town
    r = js(f"m.close(byId, new Set([1, 2, 8]), {json.dumps(YEAR)})", data)
    assert r["stranded"] == 0 and sorted(r["receivers"]) == [3, 5, 7]


def test_published_map_says_what_findings_say():
    """Repodaki harita verisi ile findings.json aynı koşudan mı?"""
    folder = ROOT / "results/new_york_city"
    data = json.loads((folder / "map_data.json").read_text(encoding="utf-8"))
    found = json.loads((folder / "findings.json").read_text(encoding="utf-8"))
    rows = found["whole"]["closure"]["top"]
    browser = js(f"{json.dumps([r['zone'] for r in rows])}.map((z) => m.ratio(byId, z, {json.dumps(YEAR)}))", data)
    assert browser == pytest.approx([r["ratio"] for r in rows], abs=0.0006)
    assert data["stats"]["total_flow"] == found["whole"]["graph"]["trips"]
    assert js(f"m.trips(d.trips, {json.dumps(YEAR)})", data) == found["whole"]["trips"]
