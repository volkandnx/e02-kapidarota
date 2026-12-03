# Haftalık Çalışma ve Planlama Toplantı Notları

**Proje:** E02 – KapıdaRota · **Öğrenci:** Volkan DENİZ (241602005)

## 1. Hafta
- **Hafta Başı Planlama:** Menteşe Market senaryosu incelendi. Teknoloji yığını Python 3.12 + FastAPI + SQLite + Leaflet.js olarak belirlendi. Modül A (talep, slot, sürücü, OTIF) ve Modül B (mesafe matrisi, VRP, harita) ayrımı ve 16 tablolu ER diyagramı kararlaştırıldı.
- **Hafta Sonu Entegrasyon:** 6 duraklı Muğla Menteşe referans örneği Clarke–Wright ile elle çözüldü (`C1–C2` Kötekli–Kampüs çifti en yüksek tasarruf). `docs/entegrasyon-sozlesmesi.md`, wireframe'ler ve 1. Hafta kontrol PDF'i tamamlandı.

## 2. Hafta
- **Hafta Başı Planlama:** Ortak SQLite şeması (`schema.sql`), 4 rol kimlik doğrulama altyapısı ve 4 haftalık sentetik Muğla veri üretme betiği (`seed_generator.py`) planlandı.
- **Hafta Sonu Entegrasyon & Test:** 4.036 sentetik sipariş ve 2.874 teslimat olayı üretildi. Müşteri sipariş ekranındaki atomik slot kilidi ve En Yakın Komşu (NN) rotalaması uçtan uca bir sipariş üzerinde test edildi.

## 3. Hafta
- **Hafta Başı Planlama:** Modül A için mobil sürücü ekranı (dijital imza ve ertesi gün aktarımı) ve OTIF motoru; Modül B için Clarke–Wright, zaman penceresi korumalı 2-opt, OR-Tools bonusu ve haritada elle durak taşıma özellikleri planlandı.
- **Hafta Sonu Entegrasyon & Test:** 8 KPI'lı ortak Dashboard, dinamik Ayarlar ekranı ve Savunma CSV Yükleyicisi birleştirildi. 6 duraklı CSV yüklenerek harita ve sürücü ekranı uçtan uca doğrulandı.

## 4. Hafta
- **Hafta Başı Planlama:** 28 günlük veri üzerinde 4–8 araç filo ve %25 akşam ek ücret senaryo simülasyonu, 14 birim testi (eş zamanlılık ve 180 sipariş performans testi dahil) ve canlı formüllü Excel çapraz kontrol dosyası planlandı.
- **Hafta Sonu Final Doğrulama:** Tüm testler (`14/14 PASSED`, 180 sipariş < 1s) ve Excel doğrulaması (`Fark < 1e-6`) geçti. Ekran görüntüleri, 12+ sayfalık `docs/rapor.pdf` ve `docs/savunma-rehberi.md` tamamlandı.
