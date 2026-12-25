# Bir bölge kapanırsa New York'ta ne olur?

New York'un 2023'teki bütün taksi, Uber ve Lyft yolculukları (271,6 milyon kayıt) tek bir çizge olarak. Proje şu üç soruya cevap arıyor: en önemli bölgeler hangileri, biri kapanırsa yükü kime kalır, şehrin yolculuklara göre gerçek parçaları nerede?

**[Haritayı aç](https://byomer1021.github.io/smart-city-traffic-analysis/)**, bir bölgeyi kapat, yükünün hangi komşulara bindiğini gör.

## Bulgular

### 1. Kapanınca komşularının yükünü ikiye katlayacak iki büyük bölge var

İkisi de havalimanı. JFK kapanıp yolculukları bitişik bölgelere geçse o bölgelerin yükü %263 artar, LaGuardia'da artış %148 olur. Üçüncü sıradaki Long Island City'de %78. Ölçü hiçbir eşik kullanmıyor, bitişikliği de bölgelerin gerçek çokgenlerinden alıyor.

![Kapanma oranı, ilk on bölge](results/new_york_city/08_closure.png)

### 2. Şehrin ilçeleri yolculuklardan çıkıyor

Louvain algoritması haritayı görmedi. Yalnız bölge çiftleri arasındaki yolculuk sayısına baktı ve 258 bölgenin 240'ını (%93) gerçek ilçesiyle aynı gruba koydu. Ayrıldığı yerler de rastgele değil. Harlem ve Washington Heights Bronx'la birlikte çıkıyor, köprüyle Queens'e bağlı olan Roosevelt Adası Queens'le, LaGuardia ise Manhattan'la.

![Yolculuklardan çıkan topluluklar ve gerçek ilçeler](results/new_york_city/11_districts.png)

### 3. En önemli bölge saate göre değişiyor

Hafta içi 04-06 arasında şehirdeki yolculukların dörtte biri (%26) JFK ya da LaGuardia'ya dokunuyor. Sabah iş saatinde LaGuardia ile Midtown Center başta. Hafta sonu gecesi birinci sıra East Village'ın.

![Üç bölgenin saatlik payı](results/new_york_city/09_hours.png)

### 4. PageRank burada saymaktan fazlasını söylemiyor

PageRank'in seçtiği beş bölge çıkarılınca bölgeler arası akışın %16,9'u kayboluyor. En çok yolculuk yapılan beş bölge çıkarılınca %17,5'i. Rastgele beş bölgenin ortalaması %3,8.

## v1'de ne yanlıştı

İlk sürüm yalnız sarı taksiye bakıyordu. Bütün yolculuklar eklenip kod gözden geçirilince öne çıkardığı bulguların hiçbiri ayakta kalmadı.

| v1 ne diyordu | Doğrusu |
|---|---|
| En kritik bölge Upper East Side North | Birinci JFK. Sarı taksi kayıtlı yolculukların %14'ü ve yükünün %90'ı Manhattan'da, yani soruyu soran veri cevabı da seçmişti |
| JFK çıkınca ağ 16 parçaya bölünüyor | Ağ tek parça kalıyor. 16 sayısını, eksik veri ile seçilen kenar eşiği birlikte üretmişti |
| Beş bölge kapanınca akışın %34,1'i gidiyor | %16,9 |
| En güçlü köprü East Harlem South | Kod hatası. Yolculuk sayısı uzaklık diye okunuyordu, yani en boş rotalar en kısa sayılıyordu |
| Şehirde üç topluluk var | Beş tane var ve ilçelere denk geliyorlar |
| Node2Vec, JFK'ye benzeyen bölgeleri buluyor | Aynı ayarla iki koşunun ilk beş komşusu %29 örtüşüyordu. Modül kaldırıldı |
| Büyük veri için Spark ve GraphFrames | Spark kodu gerçek dosyalarda hata verip duruyordu. Şimdi çalışıyor ve Pandas ile aynı tabloyu üretiyor |

Yeni sürümün ilk manşeti de aynı tuzağa düşmüştü: yalnız sarı takside JFK'nin oranı 2,6 değil 29 kat çıkıyor. Hepsinin ölçümü [docs/VERIFICATION.md](docs/VERIFICATION.md) içinde.

## Çalıştır

Ham veriyi indirmek gerekmiyor. 271,6 milyon satırın saat kırılımlı toplamı (10 MB) depoda duruyor, buradaki bütün sayılar ondan çıkıyor.

```bash
pip install -r requirements.txt

# bulgular ve şekiller, yaklaşık 40 saniye
python local_pipeline/findings.py --city nyc --data data/nyc/by_hour_2023.parquet \
    --part data/nyc/by_hour_2023_yellow.parquet --part-name "yalnız sarı taksi"

# harita: http://localhost:8000
python -m http.server 8000

# testler, yukarıdaki sayıları da baştan hesaplar
pytest
```

Ham veriden başlamak istersen `setup_and_run.sh` TLC'nin 36 dosyasını (6,1 GB) indirip bütün adımları sırayla çalıştırır. Dosyalar zaten `data/nyc/` altındaysa tabloyu şu komut üretir:

```bash
python local_pipeline/build_table.py --output data/nyc/by_hour_2023.parquet \
    --input "data/nyc/yellow_tripdata_2023-*.parquet" "data/nyc/green_tripdata_2023-*.parquet" "data/nyc/fhvhv_tripdata_2023-*.parquet"
```

Altı çekirdekli, 16 GB bellekli bir dizüstünde 4 dakika 22 saniye sürüyor. `spark_pipeline/` altındaki Spark sürümü aynı makinede 2 dakika 57 saniyede bitiriyor ve son saniyesine kadar aynı tabloyu veriyor.

## Nasıl çalışıyor

Pahalı olan tek iş ham satırları okumak. O yüzden bir kez yapılıyor: 271,6 milyon satır, (biniş bölgesi, iniş bölgesi, hafta sonu mu, saat) kırılımında 2,4 milyon satırlık bir tabloya iniyor. Geri kalan her şey bu tablodan hesaplanıyor.

| Dosya | İşi |
|---|---|
| `local_pipeline/core.py` | Temizlik kuralları, çizge ve bütün ölçüler. Diğer dosyalar buradan okur |
| `local_pipeline/build_table.py` | Ham dosyalardan tablo |
| `spark_pipeline/spark_traffic_pipeline.py` | Aynı tablo, Spark ile |
| `local_pipeline/findings.py` | Yukarıdaki bulgular ve onları sınayan ölçüler |
| `local_pipeline/traffic_analysis_generic.py` | Herhangi bir şehir için genel rapor ve altı şekil |
| `local_pipeline/export_map_data.py`, `web/map.js` | Haritanın verisi ve kendisi |

Seçenekleriyle birlikte tam liste [docs/MODULES.md](docs/MODULES.md) içinde. Haritadaki kapatma hesabı JavaScript'te, gerisi Python'da. Bir test ikisinin aynı sonucu verdiğini denetliyor.

## Sınırlar

- Kapanma oranı bir talep modeli değil. Yolcunun gerçekten yan bölgeye gideceğini söylemez, yan bölgelerin bugün ne kadar yük taşıdığını gösterir.
- Veride yalnız kayıtlı yolculuklar var. Özel araç, otobüs, metro ve kamyon yok. Uber ve Lyft dışındaki kiralık araçlar da yok, çünkü TLC onların mesafesini yayınlamıyor.
- "Büyük bölge" yolculukların en az %0,5'ine dokunan bölge demek. Bu sınır kalkınca Far Rockaway (1,17 kat) ve Broad Channel da listeye giriyor, ikisinin de tek komşusu var. Newark ise New Jersey'de, haritada komşusu olmadığı için hesapta yok.
- Louvain rastgele bir tohumla başlıyor. Yayınlanan sonuç, 50 koşunun modülerliği en yüksek olanı. 14 koşu Staten Island'ı Queens'e katıp dört topluluk buldu.
- Spark yalnız yerel makinede denendi, S3 ve HDFS denenmedi. `setup_and_run.sh`'in v2 hâli de henüz bir sunucuda çalıştırılmadı.

## Başka bir şehir

Genel rapor şehirden bağımsız. Bölge listesi `config/city_config.py` içinde ya da bir JSON dosyasında tanımlanır, veri [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md) içindeki beş kolona çevrilir. İstanbul ve Ankara tanımları hazır ama verileri sentetik, yani çıktıları o şehirler hakkında bir şey söylemez.

```bash
python local_pipeline/traffic_analysis_generic.py --city ankara --trips 500000
```

## Geçmişi

İlk sürüm CSE458 Introduction to Big Data Analytics dersi için Ömer Can Atlı ve Kamil Duru tarafından yapıldı. Teslim edilen rapor [docs/FINAL_REPORT.md](docs/FINAL_REPORT.md) içinde, o günkü sayılarıyla duruyor.

Kod [MIT lisansı](LICENSE) ile yayımlanıyor. Yolculuk verisi [NYC TLC](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) tarafından yayımlanıyor ve bu lisansın dışında.
