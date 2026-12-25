# Modüller

Hangi dosya ne yapar, ne okur, ne yazar. Bulgular [README](../README.md) içinde, nasıl sınandıkları [VERIFICATION.md](VERIFICATION.md) içinde.

```
ham TLC dosyaları ──> build_table.py ya da spark_traffic_pipeline.py ──> saat kırılımlı tablo
                                                                                │
                        ┌───────────────────────────────┬───────────────────────┤
                        ▼                               ▼                       ▼
                   findings.py            traffic_analysis_generic.py   export_map_data.py
              findings.json, şekil 08-11          şekil 01-06             map_data.json
                                                                                │
                                                                                ▼
                                                                     index.html + web/map.js
```

Ham satırlar bir kez okunur. Sonraki her komut `--data` ile tabloyu alır. Tablo yerine ham dosya ya da glob deseni de verilebilir, o zaman ham veri o komutun içinde okunur.

## Çekirdek: `local_pipeline/core.py`

Temizlik kuralları, çizge ve bütün ölçüler burada. Diğer dosyalar kural ya da formül yazmaz, buradan okur. v1'de aynı temizlik üç dosyada ayrı ayrı yazılıydı ve zamanla ayrışmıştı.

| Sabit | Değer | Anlamı |
|---|---|---|
| `MIN_DISTANCE` | 0 | Mesafe bundan büyük olmalı |
| `MAX_MINUTES` | 300 | Beş saatten uzun yolculuk kayıt hatası sayılır |
| `SAME_ZONE_MIN_DISTANCE` | 0,1 | Aynı bölge içinde bundan kısa kayıt elenir |
| `MIN_TRIPS` | 365 | Bir rotanın çizgeye girmesi için yıllık alt sınır |
| `TOUCHING_M` | 30 | Çokgenler arasında bu kadar boşluk varsa bölgeler bitişik sayılır |

| Fonksiyon | Cevapladığı soru |
|---|---|
| `trips_by_hour` | (biniş, iniş, hafta sonu mu, saat) kırılımında kaç yolculuk, toplam kaç saniye? |
| `zone_load`, `closure_table` | Bölge kapanırsa bitişik bölgelerin yükü kaç katına çıkmalı? |
| `pagerank`, `flow_lost`, `random_flow_lost` | En önemli bölgeler hangileri, çıkarmak rastgele çıkarmaktan ne kadar pahalı? |
| `louvain_runs`, `communities` | Hangi bölgeler birlikte hareket ediyor, tohum değişince de mi? |
| `betweenness` | Köprü hangisi? Uzaklık olarak yolculuk sayısı verilirse hata verir |
| `fragmentation`, `threshold_sweep` | Bölge çıkınca kaç parça kalıyor, sayıyı kenar eşiği mi belirliyor? |
| `profile_similarity` | Hangi bölgenin yolculukları hangisininkine benziyor? |

## Komutlar

### `local_pipeline/build_table.py`

Ham dosyaları okuyup tabloyu yazar. 271,6 milyon satır için 262 saniye sürüyor.

| Seçenek | |
|---|---|
| `--input` | Bir ya da daha çok dosya yolu ya da glob deseni |
| `--output` | Yazılacak Parquet dosyası |

### `spark_pipeline/spark_traffic_pipeline.py`

Aynı seçenekler, aynı tablo, Spark ile. Yalnız ham satırların toplanması dağıtılıyor, çünkü sonrası 258 bölgelik bir çizge ve her makineye sığıyor. PySpark 3.5 ve Java 17 ister.

```bash
spark-submit spark_pipeline/spark_traffic_pipeline.py --output by_hour.parquet \
    --input "data/nyc/yellow_tripdata_2023-*.parquet" "data/nyc/green_tripdata_2023-*.parquet" "data/nyc/fhvhv_tripdata_2023-*.parquet"
```

### `local_pipeline/findings.py`

README'deki bulguları ve onları sınayan ölçüleri hesaplar. `results/<şehir>/findings.json` ile 08-11 numaralı şekilleri yazar, yaklaşık 40 saniye.

| Seçenek | |
|---|---|
| `--city` | `nyc`, `istanbul` ya da `ankara` |
| `--data` | Tablo |
| `--part`, `--part-name` | Aynı verinin bir parçasından yapılmış tablo. Verilirse aynı sorular ona da sorulur |
| `--min-trips` | Kenar eşiği, varsayılan 365 |

### `local_pipeline/traffic_analysis_generic.py`

Herhangi bir şehir için genel rapor. Altı şekil yazar: özet panel, ağ topolojisi, çıkarma denemesi, merkezilik karşılaştırması, dağılımlar, coğrafi harita.

| Seçenek | |
|---|---|
| `--city` ya da `--config` | Kayıtlı şehir ya da kendi JSON dosyan |
| `--data` | Tablo ya da yolculuk dosyası. Verilmezse sentetik veri üretilir |
| `--trips` | Sentetik yolculuk sayısı |
| `--top-k` | Sırayla çıkarılacak bölge sayısı, varsayılan 5 |
| `--min-trips` | Kenar eşiği, gerçek veride 365, sentetik veride 1 |

### `local_pipeline/export_map_data.py`

Haritanın okuduğu `map_data.json` dosyasını yazar: her bölgenin 24 saatlik yükü (hafta içi ve hafta sonu ayrı), bitişik bölgeleri ve en yoğun 300 rota.

## Harita: `index.html`, `web/map.js`, `web/map.css`

Bölge kapatma hesabı tarayıcıda çalışır, yani `core.closure_table` kuralı bir kez de JavaScript'te yazılı. `tests/test_map.py` ikisinin aynı oranı verdiğini, hiçbir yolculuğun kaybolmadığını denetler. Sayfanın tek dış bağımlılığı Leaflet. `fetch` dosya sisteminden çalışmadığı için yerelde `python -m http.server` ile açılır.

`visualization/viewer.html` yalnız eski bağlantılar kırılmasın diye duruyor, ana sayfaya yönlendirir.

## Veri hazırlığı

Üçünün de çıktısı depoda, yeniden çalıştırmak gerekmez.

| Dosya | Çıktısı |
|---|---|
| `local_pipeline/build_nyc_centroids.py` | Bölge merkezleri, `nyc_zone_centroids.csv` (geopandas ister) |
| `local_pipeline/build_nyc_neighbors.py` | 1 km'den yakın bölge çiftleri, `nyc_zone_neighbors.csv` (shapely ister) |
| `config/city_config.py` | Şehir tanımları: bölge adları, ilçeler, koordinatlar, yer olmayan kimlikler |

Kendi verini bağlamak için `convert_data.py` ve `auto_config_builder.py` var, ikisi de [DATA_FORMAT.md](DATA_FORMAT.md) içinde anlatılıyor. `generate_data.py` ise gerçek veri yokken sentetik yolculuk üretir.

## Testler

| Dosya | Neyi denetler |
|---|---|
| `tests/test_core.py` | Kurallar ve ölçüler, küçük elle kurulmuş tablolarda. v1'de bulunan her hatanın bir testi var |
| `tests/test_published_numbers.py` | README ile VERIFICATION.md'deki sayılar, depodaki tablolardan baştan |
| `tests/test_map.py` | JavaScript ile Python aynı sonucu veriyor mu? Node ister, yoksa atlanır |
| `tests/test_spark_parity.py` | Spark ile Pandas aynı tabloyu veriyor mu? PySpark ister, yoksa atlanır |

`pytest` hızlı testleri çalıştırır, yaklaşık bir dakika. `pytest -m slow` iki tabloyu ham dosyalardan yeniden üretip depodakilerle karşılaştırır.
