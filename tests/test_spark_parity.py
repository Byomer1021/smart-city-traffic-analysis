"""
Spark ile Pandas aynı ham veriden aynı tabloyu çıkarmalı.

v1'de çıkarmıyordu: Spark sürümü iki ek filtre kazanmış, bunu kimse fark etmemişti.
pyspark (ve Java 17) yoksa atlanır.
"""
import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from local_pipeline import core

pytest.importorskip("pyspark")
from spark_pipeline import spark_traffic_pipeline as sp  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    s = sp.SparkSession.builder.master("local[2]").appName("parity").config("spark.sql.session.timeZone", "UTC") \
        .config("spark.ui.enabled", "false").config("spark.sql.shuffle.partitions", "4").getOrCreate()
    yield s
    s.stop()


@pytest.fixture(scope="module")
def raw():
    """Kuralların her sınırına yakın değerler, boşluklar, hafta sonu geçişleri. Sıfır ücret ve sıfır yolcu elenmemeli."""
    rng = np.random.default_rng(0)
    n = 5000
    return pd.DataFrame({
        "pickup_datetime": pd.Series(pd.Timestamp("2023-01-05") + pd.to_timedelta(rng.integers(0, 8 * 24 * 3600, n), unit="s")).astype("datetime64[us]"),
        "PULocationID": rng.integers(1, 6, n), "DOLocationID": rng.integers(1, 6, n),
        "trip_distance": rng.choice([0.0, 0.05, 0.0999, 0.1, 0.5, 3.0, np.nan], n),
        "trip_duration_minutes": rng.choice([-1.0, 0.0, 0.5, 12.25, 300.0, 300.01, np.nan], n),
        "fare_amount": rng.choice([-5.0, 0.0, 7.5, 60.0], n), "passenger_count": rng.integers(0, 3, n),  # v1'in ek filtreleri
    })


def same(spark, path, expected):
    """Son yolculuğa ve son saniyeye kadar aynı."""
    got = sp.trips_by_hour(sp.read_raw(spark, str(path))).toPandas()
    got = got.sort_values(core.KEYS, ignore_index=True)
    pd.testing.assert_frame_equal(got, expected.sort_values(core.KEYS, ignore_index=True), check_dtype=False, check_exact=True)


def test_same_table_as_pandas(spark, raw, tmp_path):
    # Gerçek dosyalardaki gibi: ilk ayda bölge kimliği 64 bit, ikincide 32 bit
    raw[:3000].to_parquet(tmp_path / "month_01.parquet", index=False)
    raw[3000:].astype({"PULocationID": "int32", "DOLocationID": "int32"}).to_parquet(tmp_path / "month_02.parquet", index=False)
    expected, count = core.trips_by_hour(core.read_batches(tmp_path / "month_*.parquet"))
    assert 0 < count["kept"] < count["raw"] == len(raw)
    same(spark, tmp_path / "month_*.parquet", expected)


def test_raw_tlc_files_of_three_kinds(spark, raw, tmp_path):
    """Sarı, yeşil ve uygulama dosyaları bir arada, dönüştürülmeden."""
    good = raw.dropna(subset=["trip_duration_minutes"]).reset_index(drop=True)
    for i, (pickup, dropoff, distance) in enumerate(core.RAW_LAYOUTS):
        part = good[i::3]
        pd.DataFrame({pickup: part["pickup_datetime"], dropoff: part["pickup_datetime"] + pd.to_timedelta(part["trip_duration_minutes"], unit="min"),
                      distance: part["trip_distance"], "PULocationID": part["PULocationID"], "DOLocationID": part["DOLocationID"]}) \
            .astype({pickup: "datetime64[us]", dropoff: "datetime64[us]"}).to_parquet(tmp_path / f"kind_{i}.parquet", index=False)
    expected, count = core.trips_by_hour(core.read_batches(tmp_path / "kind_*.parquet"))
    assert 0 < count["kept"] < count["raw"] == len(good)
    same(spark, tmp_path / "kind_*.parquet", expected)


@pytest.mark.skipif(sys.platform == "win32", reason="Hadoop klasör taraması Windows'ta hadoop.dll ister")
def test_remote_patterns_go_through_hadoop(spark, raw, tmp_path):
    """file:// adresi S3 ya da HDFS ile aynı yoldan geçer. Bulut adresinin kendisi denenmedi."""
    raw[:10].to_parquet(tmp_path / "month_01.parquet", index=False)
    raw[10:30].to_parquet(tmp_path / "month_02.parquet", index=False)
    assert sp.read_raw(spark, f"file://{tmp_path}/month_*.parquet").count() == 30
    with pytest.raises(FileNotFoundError):
        sp.read_raw(spark, f"file://{tmp_path}/yok_*.parquet")


def test_nan_is_dropped_like_null(spark, raw, tmp_path):
    """Spark'ta NaN > 0 doğrudur, Pandas'ta yanlış. Dosyada null yerine NaN varsa ikisi ayrışabilirdi."""
    pq.write_table(pa.Table.from_pandas(raw, preserve_index=False), tmp_path / "null.parquet")
    kept_as_nan = pa.table({c: pa.array(raw[c].to_numpy(), from_pandas=False) for c in raw.columns})
    pq.write_table(kept_as_nan, tmp_path / "nan.parquet")
    assert pq.read_table(tmp_path / "nan.parquet")["trip_distance"].null_count == 0
    expected, _ = core.trips_by_hour([raw])
    same(spark, tmp_path / "null.parquet", expected)
    same(spark, tmp_path / "nan.parquet", expected)
