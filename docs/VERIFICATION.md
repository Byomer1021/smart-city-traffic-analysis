# Sayılar nereden geliyor, ne kadar dayanıklı

README'deki her sayı depodaki iki tablodan çıkıyor ve `pytest` onları her koşuda baştan hesaplıyor. Bu belge iki soruya cevap veriyor: bulguları bozmak için ne denendi ve v1'in sayıları neden değişti?

v1'in kendi kontrol kaydı [VERIFICATION_V1.md](VERIFICATION_V1.md) içinde duruyor. Buradaki ölçümler 25 Aralık 2026'da, altı çekirdekli ve 16 GB bellekli bir dizüstünde yapıldı.

## 1. Veri: 271,6 milyon satırdan çizgeye

Kaynak, TLC'nin 2023 için yayımladığı 36 dosya. Sarı taksi, yeşil taksi, bir de Uber ve Lyft, on ikişer ay.

| Adım | Yolculuk |
|---|---:|
| Ham satır (sarı 38.310.226, yeşil 787.060, Uber ve Lyft 232.490.020) | 271.587.306 |
| Temizlikten geçen | 270.537.978 |
| İki ucu da şehirde olan | 260.413.753 |
| Farklı iki bölge arasında olan | 243.535.546 |
| Yılda en az 365 yolculuk yapılmış rotalarda olan, yani çizgeye giren | 239.877.117 |

Temizlik üç şeyi eliyor: mesafesi sıfır olan kayıt, süresi sıfır ya da beş saatten uzun olan kayıt, aynı bölgenin içinde 0,1 milden kısa kalan kayıt. "Bilinmeyen" (264) ve "New York dışı" (265) kimlikleri bir yer olmadığı için çizgede yok. JFK'den şehir dışına giden bir yolculuk yine de JFK'nin yükünden sayılıyor.

Çizgede 258 bölge ve 30.870 yönlü rota var.

## 2. Bulgular ve onları bozma denemeleri

### JFK ve LaGuardia komşularının yükünü ikiye katlar

Bir bölgede başlayan ya da biten yolculuklar, bitişik bölgelerin toplamına bölünüyor. Sonuç 1'in üstündeyse komşuların yükü ikiye katlanıyor demek. JFK'de 11.810.301 yolculuk var, beş bitişik bölgesinin toplamı 4.484.221. LaGuardia'da 11.034.706, altı bitişik bölgesinde 7.469.663.

| Ne değişti | JFK | LaGuardia | 1'i geçen başka bölge |
|---|---:|---:|---|
| Yayımlanan ayar | 2,63 | 1,48 | yok |
| Komşuluk sınırı 30 m yerine 800 m | 1,46 | 1,29 | yok |
| "Büyük bölge" sınırı %0,5 yerine %0,25 | 2,63 | 1,48 | Far Rockaway 1,17 |
| "Büyük bölge" sınırı hiç yok | 2,63 | 1,48 | Far Rockaway 1,17 ve Broad Channel 21 |
| Yalnız sarı taksi | 29,4 | 5,3 | yok |

Broad Channel'a günde 62 yolculuk dokunuyor, tek komşusu da neredeyse ıssız. O 21 bir şey anlatmıyor. Newark, City Island, Roosevelt Adası ve Governor's Island'ın bitişik bölgesi olmadığı için oranları hesaplanamıyor.

Sarı takside çıkan 29 kat, şehrin değil veri seçiminin sonucu. JFK'deki yolculukların %19,6'sını sarı taksiler yapıyor, bitişik bölgelerdekinin yalnız %1,8'ini. Kesrin üstü beşte bire inerken altı neredeyse yok oluyor.

### Louvain ilçeleri buluyor

ARI iki gruplamanın ne kadar örtüştüğünü ölçer. 1 birebir aynı, 0 rastgele demek.

| Ne değişti | Topluluklar | Kendi ilçesinin grubunda | ARI |
|---|---|---:|---:|
| Yayımlanan ayar (kenar eşiği 365) | 67, 62, 56, 53, 20 | 240 / 258 | 0,847 |
| Kenar eşiği 1 | 68, 62, 58, 53, 20 | 242 / 261 | 0,841 |
| Kenar eşiği 50 | 68, 62, 57, 52, 20 | 240 / 259 | 0,842 |
| Kenar eşiği 3.650 | 62, 61, 56, 52, 18 | 229 / 249 | 0,821 |
| 50 tohumun ilçelere en az benzeyeni | | | 0,725 |
| Yalnız sarı taksi | 165, 33, 27 | 122 / 225 | 0,225 |

Yayımlanan çözüm 50 koşunun modülerliği en yüksek olanı. İlçelere benzerliğe bakılarak seçilmedi. Koşuların 36'sı beş topluluk buluyor, 14'ü Staten Island'ı Queens'e katıp dörtte kalıyor. Koşular birbirleriyle ortalama 0,939 örtüşüyor.

İlçesinden ayrılan 18 bölge var. Harlem'den Inwood'a kadar kuzey Manhattan'ın 14 bölgesi Bronx'la çıkıyor. Ridgewood Brooklyn'e, Roosevelt Adası Queens'e, LaGuardia ile Newark da Manhattan'a katılıyor.

### En önemli bölge saate göre değişiyor

Yüzdeler, o dilimdeki yolculukların ne kadarının bölgede başladığını ya da bittiğini gösteriyor.

| Dilim | 1. | 2. | 3. |
|---|---|---|---|
| Bütün yıl | JFK %4,4 | LaGuardia %4,1 | Midtown Center %3,2 |
| Hafta içi 04-06 | JFK %13,6 | LaGuardia %12,6 | Newark %3,4 |
| Hafta içi 07-10 | LaGuardia %4,3 | Midtown Center %4,0 | JFK %3,5 |
| Hafta içi 16-19 | LaGuardia %4,2 | JFK %4,1 | Midtown Center %4,0 |
| Hafta sonu 00-04 | East Village %6,9 | Lower East Side %5,5 | Bushwick South %3,9 |

Şafakta ve hafta sonu gecesi fark açık. İş saatlerinde ilk üç birbirine çok yakın, o yüzden sıralarına fazla anlam yüklenmemeli.

### PageRank burada saymaktan fazlasını söylemiyor

| Çıkarılan beş bölge | Kaybolan akış |
|---|---:|
| PageRank'in ilk beşi | %16,9 |
| En çok yolculuk yapılan beş bölge | %17,5 |
| Rastgele beş bölge, 2.000 çekilişin ortalaması | %3,8 |
| Rastgele beş bölge, 95. yüzdelik | %6,9 |

İki sıralamanın Spearman korelasyonu 0,924. PageRank'in ilk beşi 1, 50, 365 ve 3.650 eşiklerinde aynı beş bölge. Göze çarpan tek fark Crown Heights North: yolculuk sayısında 16., PageRank'te 4.

Kaybolan akış, çıkan bölgelere dokunan yolculukların payı. Yolcunun başka bir yere gitmesi hesaba katılmıyor, yani bu bir üst sınır.

## 3. Ölçülen ama bulgu diye yazılmayanlar

**Köprü sırası.** Betweenness bir uzaklık ister, hangi uzaklığın doğru olduğu ise bu veriden belli değil. Üç makul tanım üç ayrı birinci veriyor.

| Uzaklık | İlk üç | East Harlem South |
|---|---|---:|
| Adım sayısı | JFK, Bay Ridge, LaGuardia | 31. |
| Ortalama dakika | Bay Ridge, Sunset Park West, Financial District South | 107. |
| 1 / yolculuk sayısı | LaGuardia, JFK, Park Slope | 20. |

**JFK çıkınca kalan parça sayısı.** v1'in 16'sı ikinci satırda, 50 eşiğinin altında duruyor. Kopan 15 bölgenin bütün yolculukları sarı taksi akışının %0,02'si kadar.

| Kenar eşiği (yılda) | 1 | 10 | 50 | 100 | 365 | 1.000 | 3.650 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Bütün yolculuklar | 1 | 2 | 2 | 1 | 1 | 1 | 1 |
| Yalnız sarı taksi | 1 | 2 | 16 | 16 | 27 | 54 | 41 |

Bütün yolculuklarda görülen ikinci parça tek bir bölge: 10 eşiğinde Governor's Island, 50 eşiğinde Jamaica Bay.

**Birbirine benzeyen bölgeler.** JFK'ye en çok benzeyen bölge LaGuardia (0,81). LaGuardia'ya en çok benzeyen ise Penn Station (0,85), JFK onun ilk üçüne giremiyor. Yani "havalimanları birbirine benziyor" cümlesi yarım doğru.

## 4. v1 neden yanıldı

| Hata | Ne yaptı |
|---|---|
| Yalnız sarı taksi okunuyordu | Kayıtlı yolculukların %13,7'si. Yükünün %90'ı Manhattan'da, bütün yolculuklarda bu pay %47 |
| Betweenness'a yolculuk sayısı uzaklık diye veriliyordu | En yoğun rota en uzun, yılda 50 yolculuklu rota en kısa sayıldı. East Harlem South'un birinciliği buradan |
| `G.to_undirected()` iki yönün yolculuklarını toplamıyor, birini tutuyor | Louvain yolculukların %48,5'ini hiç görmedi |
| 264 ve 265 çizgede birer bölgeydi | 296.167 yolculuk gerçek olmayan bir düğüme bağlandı |
| Kenar eşiğinin sonucu değiştirip değiştirmediğine bakılmadı | "16 parça" manşet oldu |
| Node2Vec tek koşuyla raporlandı | Aynı ayarla sekiz koşuda ilk beş komşu ortalama %29 örtüşüyor. LaGuardia, JFK'nin listesinde 4. ile 52. sıra arasında geziyor |
| Spark sürümü ayrıca yazılmıştı | İki ek filtre, ağırlıksız PageRank, Louvain yerine etiket yayılımı. Üstelik 12 aylık dosyada hata verip duruyordu |

Veri aynı kalıp yalnız kod düzelseydi ne olurdu? Sarı takside doğru uzaklıkla birinci JFK ya da LaGuardia çıkıyor, East Harlem South üç tanımda 3., 5. ve 10. oluyor. Upper East Side North ise yine birinci kalıyor, 16 parça da yine 16. Yani hatanın bir kısmı koddaydı, bir kısmı veride, bir kısmı da eşikte.

v1'in sayıları bugünkü kodla hâlâ üretilebiliyor: 258 bölge, 9.990 kenar, 35.420.777 yolculuk, aynı ilk beş, %34,1. Bunu `test_v1_graph_is_still_reproduced` denetliyor. Çekirdek yeniden yazılırken başka bir şeyin kaymadığı böyle biliniyor.

## 5. Pandas ve Spark aynı tabloyu veriyor

İki yol da 271,6 milyon satırdan 2.420.211 satırlık tabloyu çıkarıyor. Tablolar son yolculuğa ve son saniyeye kadar aynı.

| | Süre |
|---|---:|
| Pandas, dosyaları parça parça okuyarak | 262 sn |
| Spark 3.5.7, yerel, 8 iş parçacığı, 6 GB bellek | 177 sn |

Spark'ın açılışı eklenince 185 saniye oluyor. `tests/test_spark_parity.py` aynı karşılaştırmayı küçük bir örnekle her test koşusunda yapıyor. O örnekte kuralların tam sınırına düşen değerler ve boş kayıtlar da var.

## 6. Doğrulanmayanlar

- Kapanma oranı gerçek bir kapanmayla karşılaştırılmadı.
- Spark bir kümede, S3'te ya da HDFS'te çalıştırılmadı.
- `setup_and_run.sh`'in yeni hâli bir sunucuda denenmedi.
- Bütün sayılar 2023'ten. Başka bir yılda aynı iki bölgenin öne çıkıp çıkmadığına bakılmadı.

## 7. Baştan üretmek için

```bash
pip install -r requirements.txt
pytest            # bütün sayılar depodaki iki tablodan
pytest -m slow    # iki tablo ham dosyalardan, 6,1 GB indirilmiş olmalı
```

Ham dosyaları `setup_and_run.sh` indiriyor. Tek tek indirmek isteyen için adresler [TLC'nin sayfasında](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page).
