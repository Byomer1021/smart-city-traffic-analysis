#!/usr/bin/env bash
# ╔══════════════════════════════════════════════════════════════════════╗
# ║   Smart City Traffic Analysis — AWS EC2 Kurulum & Çalıştırma      ║
# ║   v1 Ubuntu 22.04 üzerinde denendi, v2 henüz sunucuda denenmedi    ║
# ║                                                                      ║
# ║   Kullanım:                                                          ║
# ║     chmod +x setup_and_run.sh                                        ║
# ║     ./setup_and_run.sh                                               ║
# ╚══════════════════════════════════════════════════════════════════════╝

set -euo pipefail   # hata olursa dur, tanımsız değişkende dur

# ══════════════════════════════════════════════════════════════════════
# PARAMETRELER — ihtiyaca göre değiştir
# ══════════════════════════════════════════════════════════════════════
REPO_URL="https://github.com/Byomer1021/smart-city-traffic-analysis.git"
REPO_DIR="smart-city-traffic-analysis"
YEAR=2023
MONTHS=12         # 1-12 arası; yayınlanan sayılar 12 ayın tamamından
KINDS="yellow green fhvhv"   # sarı taksi, yeşil taksi, Uber ve Lyft. Üçü birden 6,1 GB
CITY="nyc"
TOP_K=5
LOG_FILE="run_$(date +%Y%m%d_%H%M%S).log"

# ══════════════════════════════════════════════════════════════════════
# RENKLER & YARDIMCI FONKSİYONLAR
# ══════════════════════════════════════════════════════════════════════
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'

log()   { echo -e "${CYAN}[$(date +%H:%M:%S)]${NC} $*" | tee -a "$LOG_FILE"; }
ok()    { echo -e "${GREEN}[OK]${NC} $*"                | tee -a "$LOG_FILE"; }
warn()  { echo -e "${YELLOW}[UYARI]${NC} $*"            | tee -a "$LOG_FILE"; }
die()   { echo -e "${RED}[HATA]${NC} $*"                | tee -a "$LOG_FILE"; exit 1; }

step() {
  echo "" | tee -a "$LOG_FILE"
  echo -e "${BOLD}${CYAN}══════════════════════════════════════${NC}" | tee -a "$LOG_FILE"
  echo -e "${BOLD}  ADIM $*${NC}" | tee -a "$LOG_FILE"
  echo -e "${BOLD}${CYAN}══════════════════════════════════════${NC}" | tee -a "$LOG_FILE"
}

timer_start() { _T0=$(date +%s); }
timer_end()   { echo -e "  ${YELLOW}Süre: $(($(date +%s)-_T0))s${NC}" | tee -a "$LOG_FILE"; }

# ══════════════════════════════════════════════════════════════════════
# BAŞLANGIÇ
# ══════════════════════════════════════════════════════════════════════
echo -e "${BOLD}"
echo "╔══════════════════════════════════════════════════════════╗"
echo "║   Smart City Traffic Bottleneck Analysis                ║"
echo "║   AWS EC2 Kurulum Scripti                               ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo -e "${NC}"
echo "Log dosyası: $LOG_FILE"
echo "Parametreler: YEAR=$YEAR | MONTHS=$MONTHS | CITY=$CITY | TOP_K=$TOP_K"
echo ""

# ══════════════════════════════════════════════════════════════════════
# ADIM 1 — SUNUCU HAZIRLIK
# ══════════════════════════════════════════════════════════════════════
step "1/7 — Sistem Paketleri Kurulumu"
timer_start

log "apt güncelleniyor..."
sudo apt-get update -qq

log "Gerekli paketler kuruluyor..."
sudo apt-get install -y -qq \
  git \
  python3-pip \
  python3-venv \
  unzip \
  curl \
  htop \
  tree

ok "Sistem paketleri kuruldu."
timer_end

# ══════════════════════════════════════════════════════════════════════
# ADIM 2 — REPO + PYTHON ORTAMI
# ══════════════════════════════════════════════════════════════════════
step "2/7 — Repo & Python Ortamı"
timer_start

if [ -d "$REPO_DIR" ]; then
  warn "Repo zaten mevcut, güncelleniyor..."
  cd "$REPO_DIR" && git pull && cd ..
else
  log "Repo klonlanıyor: $REPO_URL"
  git clone "$REPO_URL" "$REPO_DIR"
fi

cd "$REPO_DIR"
log "Virtual environment oluşturuluyor..."
python3 -m venv .venv

log "Paketler kuruluyor (requirements.txt)..."
source .venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q

ok "Python ortamı hazır."
python3 --version
pip show pandas | grep Version
timer_end

# ══════════════════════════════════════════════════════════════════════
# ADIM 3 — NYC VERİSİ İNDİR
# ══════════════════════════════════════════════════════════════════════
step "3/7 — NYC Verisi İndirme ($KINDS, $MONTHS ay)"
timer_start

mkdir -p data/nyc

BASE_URL="https://d37ci6vzurychx.cloudfront.net/trip-data"

for kind in $KINDS; do
  for m in $(seq -w 1 "$MONTHS"); do
    FNAME="${kind}_tripdata_${YEAR}-${m}.parquet"
    DEST="data/nyc/$FNAME"

    if [ -f "$DEST" ]; then
      warn "$FNAME zaten mevcut, atlanıyor."
      continue
    fi

    log "İndiriliyor: $FNAME"
    # Yarıda kalan indirme tam dosya sanılmasın diye önce .part adıyla iner.
    curl -fL --progress-bar --retry 3 --retry-delay 5 "$BASE_URL/$FNAME" -o "$DEST.part" \
      || die "$FNAME indirilemedi."
    mv "$DEST.part" "$DEST"
    ok "$FNAME indirildi ($(du -h "$DEST" | cut -f1))"
  done
done

# Zone lookup tablosu
if [ ! -f "data/nyc/taxi_zone_lookup.csv" ]; then
  log "taxi_zone_lookup.csv indiriliyor..."
  curl -L "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv" \
       -o data/nyc/taxi_zone_lookup.csv
  ok "taxi_zone_lookup.csv indirildi."
fi

log "İndirilen dosyalar:"
ls -lh data/nyc/*.parquet
timer_end

# ══════════════════════════════════════════════════════════════════════
# ADIM 4 — ZONE COORDİNAT (CENTROID) ÜRETİMİ
# ══════════════════════════════════════════════════════════════════════
step "4/7 — Zone Centroid Üretimi"
timer_start

if [ -f "data/nyc/nyc_zone_centroids.csv" ]; then
  warn "Centroid dosyası zaten mevcut, atlanıyor."
else
  log "Shapefile indiriliyor ve centroid hesaplanıyor..."
  pip install geopandas -q
  python3 local_pipeline/build_nyc_centroids.py --download \
    || die "build_nyc_centroids.py başarısız oldu."
  ok "Centroid CSV oluşturuldu: data/nyc/nyc_zone_centroids.csv"
fi

ZONE_COUNT=$(wc -l < data/nyc/nyc_zone_centroids.csv)
log "Toplam zone: $((ZONE_COUNT - 1))"
timer_end

# ══════════════════════════════════════════════════════════════════════
# ADIM 5 — SAAT KIRILIMLI TABLOLAR
# ══════════════════════════════════════════════════════════════════════
step "5/7 — Ham Dosyalardan Tablo"
timer_start

TABLE="data/nyc/by_hour_${YEAR}.parquet"
YELLOW_TABLE="data/nyc/by_hour_${YEAR}_yellow.parquet"
INPUTS=()
for kind in $KINDS; do INPUTS+=("data/nyc/${kind}_tripdata_${YEAR}-*.parquet"); done

python3 local_pipeline/build_table.py --input "${INPUTS[@]}" --output "$TABLE" \
  || die "build_table.py başarısız oldu."
python3 local_pipeline/build_table.py --input "data/nyc/yellow_tripdata_${YEAR}-*.parquet" --output "$YELLOW_TABLE" \
  || die "build_table.py (sarı taksi) başarısız oldu."
timer_end

# ══════════════════════════════════════════════════════════════════════
# ADIM 6 — ANALİZ VE BULGULARIN SINANMASI
# ══════════════════════════════════════════════════════════════════════
step "6/7 — Analiz"
timer_start

# Sonuç klasörü şehir anahtarı değil, şehrin adıdır: nyc → results/new_york_city
RESULTS=$(python3 -c "
from config.city_config import get_city_config
from local_pipeline.traffic_analysis_generic import slugify
print('results/' + slugify(get_city_config('$CITY').name))")

python3 local_pipeline/traffic_analysis_generic.py --city "$CITY" --data "$TABLE" --top-k "$TOP_K" \
  || die "traffic_analysis_generic.py başarısız oldu."
python3 local_pipeline/findings.py --city "$CITY" --data "$TABLE" --part "$YELLOW_TABLE" --part-name "yalnız sarı taksi" \
  || die "findings.py başarısız oldu."
timer_end

# ══════════════════════════════════════════════════════════════════════
# ADIM 7 — HARİTA VERİSİ
# ══════════════════════════════════════════════════════════════════════
step "7/7 — İnteraktif Harita Verisi"
timer_start
python3 local_pipeline/export_map_data.py --city "$CITY" --data "$TABLE" \
  || die "export_map_data.py başarısız oldu."
timer_end

# ══════════════════════════════════════════════════════════════════════
# ÖZET
# ══════════════════════════════════════════════════════════════════════
echo ""
echo -e "${BOLD}${GREEN}"
echo "╔══════════════════════════════════════════════════════════╗"
echo "║              TÜM ADIMLAR TAMAMLANDI ✓                   ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo -e "${NC}"

echo -e "${BOLD}Sonuçlar:${NC}"
echo "  📊 Görseller  : $RESULTS/"
echo "  🔎 Bulgular   : $RESULTS/findings.json"
echo "  🗺️  Harita JSON: $RESULTS/map_data.json"
echo "  📋 Log        : $LOG_FILE"
echo ""

echo -e "${BOLD}Oluşturulan dosyalar:${NC}"
find "$RESULTS" -type f | sort | while read -r f; do
  echo "  $(basename "$f") ($(du -h "$f" | cut -f1))"
done

echo ""
echo -e "${YELLOW}Sonraki adım — Dosyaları S3'e yükle:${NC}"
echo "  aws s3 cp $RESULTS/ s3://BUCKET_ADIN/$RESULTS/ --recursive"
echo "  aws s3 cp $TABLE s3://BUCKET_ADIN/data/"
