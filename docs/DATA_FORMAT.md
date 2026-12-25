# Veri formatı

Pipeline her yolculuk için beş kolon okur, gerisini yok sayar. Dosya CSV ya da Parquet olabilir.

| Kolon | Tip | Not |
|---|---|---|
| `pickup_datetime` | tarih ve saat | Gün ve saat dilimleri buna göre |
| `PULocationID` | tam sayı | Binilen bölge |
| `DOLocationID` | tam sayı | İnilen bölge |
| `trip_distance` | ondalık | Birimi fark etmez. Yalnız aynı bölgenin içinde 0,1'den kısa kalan kayıt eleniyor |
| `trip_duration_minutes` | ondalık | Yoksa `convert_data.py` iniş saatinden hesaplar |

## NYC TLC dosyaları

Dönüştürmek gerekmez. Sarı taksi, yeşil taksi ve Uber/Lyft (`fhvhv`) dosyalarının kolon adları farklı ama hem `build_table.py` hem Spark kodu üçünü de tanıyor.

TLC'nin diğer kiralık araç dosyaları (`fhv`) kullanılamıyor, çünkü içlerinde mesafe yok.

## Başka bir şehir

Üç adım var. Kolon adlarını eşle, bölgeleri tanımla, raporu çalıştır.

**1. Kolonları eşle.** Hedef ad solda, kaynaktaki ad sağda:

```json
{
  "pickup_datetime": "BINIS_TARIH",
  "dropoff_datetime": "INIS_TARIH",
  "PULocationID": "BINIS_BOLGE",
  "DOLocationID": "INIS_BOLGE",
  "trip_distance": "MESAFE_KM"
}
```

```bash
python local_pipeline/convert_data.py --input ham.csv --output izmir.parquet --mapping esleme.json
```

CSV, TSV, Parquet ve JSON okunuyor. Excel için ayrıca `openpyxl` kurmak gerekir. Yalnız kontrol etmek istersen `--validate-only` ekle.

**2. Bölgeleri tanımla.** Elinde bir bölge listesi varsa (`id,name,lat,lon,hub`, son kolon isteğe bağlı) yapılandırma veriden çıkar:

```bash
python local_pipeline/auto_config_builder.py --input izmir.parquet --zones-csv bolgeler.csv \
    --city-name "Izmir" --output config/izmir.json
```

Elle yazmak için örnek: [config/example_city_london.json](../config/example_city_london.json). Koordinat verilmezse coğrafi harita çizilmez, diğer şekiller çizilir.

**3. Raporu çalıştır.**

```bash
python local_pipeline/traffic_analysis_generic.py --config config/izmir.json --data izmir.parquet --min-trips 1
```

`--min-trips` bir rotanın çizgeye girmesi için gereken en az yolculuk. Varsayılanı 365, yani bir yıllık veride günde bir. Veri daha kısa bir dönemi kapsıyorsa düşürmek gerekir.

Kapanma oranı ve etkileşimli harita şimdilik yalnız New York için hazır. İkisi de bölgelerin hangilerinin bitişik olduğunu gösteren bir dosya istiyor: `data/<şehir>/<şehir>_zone_neighbors.csv`, kolonları `zone_a,zone_b,gap_m`.
