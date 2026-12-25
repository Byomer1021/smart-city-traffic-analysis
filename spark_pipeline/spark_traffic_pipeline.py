"""
Aynı analiz, ham veri tek makineye sığmadığında.

Dağıtmaya değen iş ham satırları okuyup toplamak: 271,6 milyon satır, 2,4 milyon satırlık bir tabloya
iniyor. Geri kalanı 258 bölgelik bir çizge ve her makineye sığıyor. Spark bu yüzden yalnız ilk işi
yapar, ölçülerin hepsi lokal koşuyla aynı koddan (local_pipeline/core.py) çıkar.

v1'de bütün analiz burada GraphFrames ile ikinci kez yazılıydı ve başka bir çizge üretiyordu:
  - temizlikte iki ek filtre vardı (ücret > 0, yolcu > 0): 9.990 yerine 9.183 kenar
  - GraphFrames'in pageRank'i kenar ağırlığı almaz, yılda 50 yolculukla 250 bin yolculuk eşit sayılıyordu
  - topluluklar Louvain yerine etiket yayılımıyla bulunuyordu
tests/test_spark_parity.py artık iki yolun tablosunu satır satır karşılaştırıyor.

Kullanım (Python kodu yalnız sürücüde çalışır, işçilere paket kurmak gerekmez):
  spark-submit spark_pipeline/spark_traffic_pipeline.py \
      --input "data/nyc/yellow_tripdata_2023-*.parquet" "data/nyc/green_tripdata_2023-*.parquet" "data/nyc/fhvhv_tripdata_2023-*.parquet" \
      --output results/new_york_city/by_hour.parquet

  # sonra diğer üç komut ham veri yerine bu tabloyu alır:
  python local_pipeline/traffic_analysis_generic.py --city nyc --data results/new_york_city/by_hour.parquet
"""
import argparse
import glob
import sys
import time
from functools import reduce
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from local_pipeline import core


def clean(df: DataFrame) -> DataFrame:
    """core.clean_mask'in Spark karşılığı. Sınır değerler oradan okunur."""
    distance, minutes = F.col("trip_distance"), F.col("trip_duration_minutes")
    same_zone = F.col("PULocationID") == F.col("DOLocationID")
    # Spark'ta NaN bütün sayılardan büyüktür, yani `distance > 0` NaN'ı geçirir. Pandas'ta elenir.
    return df.filter(~F.isnan(distance) & (distance > core.MIN_DISTANCE) & (minutes > 0) & (minutes <= core.MAX_MINUTES)
                     & ~(same_zone & (distance < core.SAME_ZONE_MIN_DISTANCE)))


def trips_by_hour(raw: DataFrame) -> DataFrame:
    """core.trips_by_hour ile aynı tablo: (biniş, iniş, hafta sonu mu, saat) kırılımında toplamlar."""
    return (
        clean(raw)
        .withColumn("weekend", F.expr("weekday(pickup_datetime) >= 5"))   # 0 pazartesi, 5 cumartesi
        .withColumn("hour", F.hour("pickup_datetime").cast("bigint"))
        .withColumn("seconds", F.rint(F.col("trip_duration_minutes") * 60).cast("bigint"))
        .groupBy(*core.KEYS)
        .agg(F.count("*").alias("trips"), F.sum("seconds").alias("seconds"))
        .select(*core.KEYS, *core.SUMS)
    )


TYPES = {"pickup_datetime": "timestamp_ntz", "PULocationID": "bigint", "DOLocationID": "bigint"}  # gerisi double


def list_files(spark: SparkSession, pattern: str) -> list:
    """Yerel deseni Python açar: Windows'ta Hadoop'un klasör taraması hadoop.dll ister, yoksa koşu asılı kalır."""
    local = sorted(glob.glob(pattern))
    if local:
        return local
    path = spark._jvm.org.apache.hadoop.fs.Path(pattern)
    found = path.getFileSystem(spark._jsc.hadoopConfiguration()).globStatus(path)
    if not found:
        raise FileNotFoundError(f"Veri dosyası bulunamadı: {pattern}")
    return sorted(f.getPath().toString() for f in found)


def standard(df: DataFrame) -> DataFrame:
    """core.read_batches'in Spark karşılığı: hangi TLC dosyası olursa olsun core.COLUMNS kolonları."""
    layout = core.raw_layout(df.columns)
    if layout:
        pickup, dropoff, distance = layout
        clock = lambda c: F.col(c).cast("timestamp").cast("double")   # saniye
        df = df.select(F.col(pickup).alias("pickup_datetime"), "PULocationID", "DOLocationID", F.col(distance).alias("trip_distance"),
                       ((clock(dropoff) - clock(pickup)) / 60).alias("trip_duration_minutes"))
    return df.select(*[F.col(c).cast(TYPES.get(c, "double")) for c in core.COLUMNS])


def read_raw(spark: SparkSession, *patterns: str) -> DataFrame:
    """Dosyalar tek tek okunur: TLC'nin Ocak 2023 dosyasında bölge kimliği 64 bit, diğer aylarda 32 bit.
    Hepsi tek okumada istenince Spark ilk dosyanın şemasını dayatıyor ve ikinci ayda duruyor."""
    return reduce(DataFrame.unionByName, [standard(spark.read.parquet(f)) for p in patterns for f in list_files(spark, p)])


def session(name: str = "smart-city") -> SparkSession:
    # Saat duvar saatidir. Oturum dilimi sabit olmazsa hour() makinenin saat dilimine göre kayabilir.
    return (SparkSession.builder.appName(name)
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.adaptive.enabled", "true")
            .getOrCreate())


def main() -> None:
    ap = argparse.ArgumentParser(description="Ham yolculukları Spark ile saat kırılımlı tabloya indirger")
    ap.add_argument("--input", required=True, nargs="+", help="Parquet yolları ya da glob desenleri (yerel, S3, GCS, HDFS)")
    ap.add_argument("--output", required=True, help="yazılacak tablo, ör. results/new_york_city/by_hour.parquet")
    args = ap.parse_args()

    spark = session()
    t0 = time.time()
    raw = read_raw(spark, *args.input)
    table = trips_by_hour(raw).toPandas()
    count = {"raw": raw.count(), "kept": int(table["trips"].sum())}
    core.write_table(table, count, args.output)
    print(f"[OK] {args.output}: {count['raw']:,} ham satır, {count['kept']:,} temiz satır, {len(table):,} satırlık tablo ({time.time()-t0:.0f} s)")
    spark.stop()


if __name__ == "__main__":
    main()
