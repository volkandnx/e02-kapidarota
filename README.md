# KapıdaRota (E02) – Market Zinciri için Son Kilometre Teslimat, Zaman Dilimi ve Araç Rotalama Sistemi

**Ders:** BSM2501 Tedarik Zinciri ve Lojistik (2026–2027 Güz Yarıyılı)  
**Öğrenci (Modül A + Modül B):** Volkan DENİZ — **Öğrenci No:** 241602005  
**Proje Kodu:** E02 – KapıdaRota (*Menteşe Market* Son Kilometre Karar Destek Sistemi)  
**GitHub Deposu:** https://github.com/volkandnx/e02-kapidarota

---

## 1. Proje Amacı

Muğla merkezde 5 mağazasıyla hizmet veren yerel market zinciri **Menteşe Market**, günlük 120–180 çevrim içi siparişi 6 soğutmalı panelvan araçla Kampüs çevresi, Kötekli, Orhaniye, Emirbeyazıt, Muslihittin ve Karamehmet mahallelerine iki saatlik zaman dilimlerinde (slot) dağıtmaktadır. Mevcut elle rota planlama sürecinde düşük araç doluluğu, uzun toplam mesafe, özellikle 18:00–20:00 akşam slotunda yüksek gecikme oranı ve başarısız teslimatların kayıtsız kalması temel problemlerdir.

**KapıdaRota**, müşteri siparişi ve eş zamanlı slot rezervasyonundan başlayarak mesafe matrisi oluşturma, kapasite ve zaman penceresi kısıtlı araç rotalama (CVRPTW), harita üzerinde rota gösterimi ve elle durak düzenleme, mobil sürücü teslimat kanıtı (dijital imza), OTIF performans analizi ve 4 haftalık filo/slot politikası senaryo simülasyonuna kadar tüm son kilometre sürecini uçtan uca yöneten bütünleşik bir karar destek yazılımıdır.

---

## 2. Kullanılan Teknolojiler ve Gerekçesi

- **Backend:** Python 3.12 + **FastAPI** + Uvicorn *(ek derleme adımı gerektirmeden katmanlı mimari `src/data`, `src/services`, `src/ui` ile hızlı ve okunabilir REST API sunması için seçildi).*
- **Veritabanı:** **SQLite 3** (`PRAGMA foreign_keys = ON`, `WAL` modu, `BEGIN IMMEDIATE` atomik kilitleme) *(tek dosya ile sıfır kurulum maliyeti, tam ilişkisel bütünlük ve eş zamanlı slot kilidi desteği için seçildi).*
- **Ön Yüz & Harita:** HTML5 / CSS3 / Vanilla JavaScript + **Leaflet.js (OpenStreetMap)** + **Chart.js** *(Node.js bağımlılığı olmadan mobil uyumlu sürücü ekranı ve etkileşimli harita sunmak için).*
- **Optimizasyon & Doğrulama:** Saf Python sezgisel algoritmaları (**NN, Clarke–Wright, 2-opt**), Bonus karşılaştırma için **Google OR-Tools**, birim testler için **pytest**, çapraz kontrol için **openpyxl** (`.xlsx`).

---

## 3. Kurulum ve Çalıştırma

Temiz bir bilgisayarda (Python 3.10+ kurulu):

```powershell
# 1. Depo klasörüne girin
cd kapidarota

# 2. Gerekli Python paketlerini kurun
pip install -r requirements.txt

# 3. Uygulamayı başlatın (data/kapidarota.db yoksa otomatik sentetik Muğla verisi üretilir)
python run.py
```

Uygulama `http://127.0.0.1:8000` adresinde açılır.

### Testleri ve Excel Çapraz Kontrolünü Çalıştırma

```powershell
# Birim, eş zamanlılık ve 180 sipariş performans testleri
pytest -v

# 6 duraklı elle/Excel çapraz kontrol dosyasını yeniden üretme ve doğrulama
python excel-kontrol/generate_excel_check.py
```

---

## 4. Kullanıcı Rolleri ve Demo Giriş Bilgileri

Uygulama 4 rolü sıkı yetki sınırlarıyla destekler (*Sürücü yalnızca kendi rotasını, Müşteri yalnızca kendi siparişlerini görür*). Üst çubuktaki **Aktif Rol** seçicisiyle veya **Giriş Yap** ekranından geçiş yapılabilir:

| Rol | Kullanıcı Adı | Şifre | Erişim Kapsamı |
|---|---|---|---|
| **Yönetici** | `yonetici` | `demo123` | Tüm 10 modül, 5 rapor, dinamik parametreler, senaryo analizi, CSV yükleyici |
| **Sevk Planlayıcı** | `planlayici` | `demo123` | Rotalama motoru, harita & elle durak taşıma, slot yönetimi, raporlar |
| **Sürücü** | `surucu1` / `surucu2` | `demo123` | Yalnızca kendi atanmış rotası, mobil teslimat ve dijital imza kanıtı |
| **Müşteri** | `musteri1` / `musteri2` | `demo123` | Adres/harita seçimi, sepet, canlı slot rezervasyonu, kendi sipariş & tahmini varış takibi |

---

## 5. Temel Fonksiyonlar ve Modül Dağılımı

- **Öğrenci A (Talep, Slot ve Operasyon — `ogrenci-a` dalı):** Müşteri sipariş & haritadan adres seçimi, canlı tahmini varış bildirimi, dinamik slot kapasitesi hesabı, eş zamanlı rezervasyon kilidi, 14 günlük doluluk ısı haritası, araç/sürücü/depo yönetimi, mobil sürücü ekranı + dijital imza kanıtı + başarısız teslimatın ertesi güne otomatik aktarımı, OTIF & varış sapması analizi, Rapor 3 ve Rapor 4.
- **Öğrenci B (Optimizasyon ve Harita — `ogrenci-b` dalı):** Haversine × $k_{\text{dolanma}}$ mesafe/süre matrisi, Bonus OSRM karşılaştırması, En Yakın Komşu (NN), Clarke–Wright Tasarruf Algoritması, zaman penceresi korumalı 2-opt, Bonus OR-Tools karşılaştırması, Leaflet haritasında renkli rotalar ve elle durak taşıma + anlık kısıt yeniden hesaplama, Rapor 1 ve Rapor 2.
- **Ortak Sorumluluklar (`main` dalı):** 16 tablolu normalize SQLite şeması, 8 KPI'lı Dashboard, 4 haftalık (4–8 araç & akşam ek ücret) Senaryo Analizi + Rapor 5, Savunma Canlı CSV Yükleyici, sentetik Muğla veri üretici (`data/seed_generator.py`), birim testleri ve dokümantasyon.

---

## 6. Kullanılan Lojistik Kavramları ve Sistemde Hesaplanma Biçimleri

1. **Mesafe ve Süre Matrisi (`src/services/distance_service.py`):**
   - $d_{ij} = 2R\arcsin\sqrt{\sin^2(\Delta\varphi/2)+\cos\varphi_1\cos\varphi_2\sin^2(\Delta\lambda/2)} \times k_{\text{dolanma}}$ ($R=6371\text{ km}$, $k_{\text{dolanma}}=1.35$ ayarlardan değiştirilebilir).
   - $\text{Süre}_{ij} = (d_{ij} / v_{\text{dalga}}) \times 60$ (Sabah 32, Öğle 30, Akşam 24 km/sa parametrik).
2. **Kapasiteli ve Zaman Pencereli Araç Rotalama – CVRPTW (`src/services/vrp_service.py`):**
   - **En Yakın Komşu (NN):** Depodan başlayarak kapasite ve zaman penceresine uyan en yakın durağa ilerler.
   - **Clarke–Wright (CW):** Her $(i,j)$ çifti için $s_{ij} = d_{0i} + d_{0j} - d_{ij}$ tasarrufu hesaplanır; büyükten küçüğe kapasite ve zaman penceresi kontrolüyle uç birleştirmesi yapılır.
   - **2-opt İyileştirmesi:** Yalnızca toplam mesafeyi kısaltan ve zaman penceresi ihlali oluşturmayan kenar değişimleri kabul edilir.
   - **Zaman Penceresi:** $a_k = \max(a_{k-1} + \text{servis}_{k-1} + \text{seyahat}_{k-1,k},\; \text{slot\_başlangıç})$, $\text{servis} = 4 + 0.5 \times \text{koli}$.
3. **Araç Kapasitesi ve Doluluk:** Hacim (koli) ve ağırlık (kg) kısıtları eşzamanlı denetlenir; $\text{Doluluk} = \max(\text{Hacim Kullanımı},\; \text{Ağırlık Kullanımı})$.
4. **Son Kilometre Slot Kapasitesi (`src/services/slot_service.py`):**
   - $\text{Slot Kapasitesi} = \lfloor (\text{Slottaki Araç Sayısı} \times 120) / \text{Ort. Teslimat Süresi} \rfloor$. Doluluk $\ge \%85$ ise **Kısıtlı**, $\%100$ ise **Dolu/Kapalı**.
5. **Teslimat Performansı ve OTIF (`src/services/analytics_service.py`):**
   - $\text{OTIF} = \text{Zamanında ve Eksiksiz Teslimat} / \text{Toplam Teslimat Denemesi}$; ayrıca ilk denemede başarı, başarısızlık nedenleri Pareto dağılımı ve planlanan–gerçekleşen varış sapması hesaplanır.
6. **Dağıtım Maliyeti:** $\text{Rota Maliyeti} = \text{km} \times c_{\text{km}} + (\text{süre}/60) \times w_{\text{sürücü}} + c_{\text{sabit}}$.
7. **Filo Kapasitesi ve Senaryo Analizi (`src/services/scenario_service.py`):** 4 haftalık (3.600+ sipariş) veri üzerinde 4–8 araçlık filolar ve akşam slotuna ek ücret (+29,90 TL, %25 kayma) senaryoları yeniden rotalanarak karşılaştırılır.

---

## 7. Depo Klasör Yapısı

```text
kapidarota/
├── README.md
├── requirements.txt
├── run.py
├── src/
│   ├── app.py              # FastAPI uygulaması ve REST API uçları
│   ├── data/               # schema.sql, db.py (SQLite & atomik kilit)
│   ├── services/           # Tüm lojistik formülleri ve optimizasyon motorları
│   └── ui/                 # Responsive arayüz, Leaflet harita, Chart.js
├── tests/                  # 14 pytest birim, eş zamanlılık ve performans testi
├── data/                   # seed_generator.py, kapidarota.db, savunma_ornek_6_durak.csv
├── excel-kontrol/          # Canlı Excel formüllü kapidarota_capraz_kontrol.xlsx
└── docs/                   # er-diyagrami.png, wireframes/, screenshots/, rapor.pdf, savunma-rehberi.md
```

---

## 8. Yapay Zekâ Kullanım Beyanı

Bu projenin geliştirme sürecinde **Google Antigravity / Gemini** yapay zekâ asistanından yararlanılmıştır. Yapay zekâ aracı; katmanlı FastAPI/SQLite proje iskeletinin oluşturulması, ön yüz arayüz bileşenlerinin (Leaflet harita, Chart.js grafikleri, mobil sürücü imza kanvası) kodlanması, hata ayıklama, sentetik Muğla veri üreticisinin yazılması ve dokümantasyon şablonlarının düzenlenmesinde destekleyici araç olarak kullanılmıştır. Lojistik karar mantığı (Haversine dolanma katsayısı, CVRPTW zaman penceresi kısıtları, Clarke–Wright tasarruf ve 2-opt koruması, dinamik slot kapasitesi formülü, OTIF ve senaryo varsayımları) ders müfredatı ve proje yönergesi doğrultusunda belirlenmiştir. Üretilen tüm hesaplama fonksiyonları 6 duraklı elle çözülmüş referans örneği, canlı formüllü Excel çapraz kontrol dosyası (`excel-kontrol/kapidarota_capraz_kontrol.xlsx`) ve 14 otomatik birim testi (`pytest`) ile bağımsız olarak doğrulanmıştır. Teslim edilen tüm kod ve formüllerin sorumluluğu öğrenciye aittir.
