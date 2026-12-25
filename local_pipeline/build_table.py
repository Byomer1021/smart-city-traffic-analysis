"""
Ham yolculuk dosyalarını saat kırılımlı tek tabloya indirger. Sonraki bütün komutlar bunu okur.

TLC'nin dosyaları indirildiği gibi okunur, dönüştürmek gerekmez:
  python local_pipeline/build_table.py --output data/nyc/by_hour_2023.parquet \
      --input "data/nyc/yellow_tripdata_2023-*.parquet" "data/nyc/green_tripdata_2023-*.parquet" "data/nyc/fhvhv_tripdata_2023-*.parquet"

Başka bir şehrin verisi önce convert_data.py'den geçer, bkz. docs/DATA_FORMAT.md.
Veri tek makineye sığmıyorsa aynı tabloyu spark_pipeline/spark_traffic_pipeline.py üretir.
"""
import argparse
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from local_pipeline import core


def main() -> None:
    ap = argparse.ArgumentParser(description="Ham yolculuklardan saat kırılımlı tablo")
    ap.add_argument("--input", required=True, nargs="+", help="CSV/Parquet yolları ya da glob desenleri")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    t0 = time.time()
    by_hour, count = core.trips_by_hour(core.read_batches(args.input))
    core.write_table(by_hour, count, args.output)
    print(f"[OK] {args.output}: {count['raw']:,} ham satır, {count['kept']:,} temiz satır, {len(by_hour):,} satırlık tablo ({time.time()-t0:.0f} s)")


if __name__ == "__main__":
    main()
