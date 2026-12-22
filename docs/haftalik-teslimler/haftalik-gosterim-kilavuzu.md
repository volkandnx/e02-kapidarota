# Haftalık Kontrol Noktaları ve Ayrı Ayrı Gösterim Kılavuzu

Bu proje **4 haftalık çalışma planına** ve **Öğrenci A / Öğrenci B** ayrımına tam uyumlu olarak geliştirilmiştir. Hem tüm sistemi tek seferde final sürümü olarak gösterebilir, hem de istediğiniz herhangi bir haftanın kontrol noktasını veya Öğrenci A / Öğrenci B katkısını ayrı ayrı sunabilirsiniz.

## 1. Git Üzerinden Haftalık Sürümleri ve Dalları Gösterme

```powershell
# Tüm 4 haftalık dallı commit grafiğini ve etiketleri görüntüle:
git log --graph --oneline --decorate --all

# Sadece Öğrenci A commit'lerini göster:
git log --oneline ogrenci-a

# Sadece Öğrenci B commit'lerini göster:
git log --oneline ogrenci-b

# İsterseniz herhangi bir haftanın anlık görüntüsüne geçin:
git checkout hafta-1   # 1. Hafta: Analiz, ER, Wireframe, 6 duraklı elle çözüm
git checkout hafta-2   # 2. Hafta: Şema, Sentetik Veri, Slot & NN
git checkout hafta-3   # 3. Hafta: CW, 2-opt, Harita, Sürücü, OTIF, Dashboard
git checkout main      # 4. Hafta: Final sürümü (Senaryo, Testler, Excel, Rapor)
```

## 2. Haftalık Teslim Dosyaları

- **1. Hafta Kontrol Noktası:** `docs/haftalik-teslimler/hafta1-kontrol-noktasi.pdf` (1 sayfalık tam özet PDF) + `docs/er-diyagrami.png` + `docs/wireframes/` + `docs/elle-cozum-clarke-wright.md` + `docs/entegrasyon-sozlesmesi.md`
- **2. Hafta Canlı Gösterim:** `python run.py` → Müşteri Sipariş & Slot, Araç/Sürücü/Depo CRUD, Mesafe Matrisi, NN Rotalama, 4.036 kayıtlı SQLite veritabanı (`data/kapidarota.db`).
- **3. Hafta Canlı Gösterim:** Rotalama Karşılaştırması (`NN / CW / CW+2-opt / OR-Tools`), Harita & Elle Durak Taşıma, Sürücü Mobil Ekranı + Dijital İmza, OTIF Analizi, 8 KPI'lı Dashboard, Raporlar 1–4.
- **4. Hafta Final Teslimi:** Senaryo Analizi (4–8 araç & akşam ek ücret) + Rapor 5, `pytest -v` (14 test + 180 sipariş performans), `excel-kontrol/kapidarota_capraz_kontrol.xlsx`, `docs/screenshots/`, `docs/rapor.pdf` (10–15 sayfa), `docs/savunma-rehberi.md` ve doldurulmuş Öğrenci A / Öğrenci B ek dosyaları (`OgrenciA_Calisma_Dosyasi_Ekler.pdf`, `OgrenciB_Calisma_Dosyasi_Ekler.pdf`).
