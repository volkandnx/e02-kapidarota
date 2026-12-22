# Ek A – Haftalık İlerleme Günlüğü ve Ek B – Yapay Zekâ Kullanım Günlüğü

**Öğrenci Ad Soyad:** Volkan DENİZ  
**Öğrenci Numarası:** 241602005  
**Proje:** E02 – KapıdaRota (Öğrenci A + Öğrenci B)

---

## Ek A – Haftalık İlerleme Günlüğü

| Hafta | Tamamlananlar | Kalanlar / Sorunlar | Commit Sayısı |
|---|---|---|---|
| **1. Hafta** | Problem analizi, aktör–süreç akışı, 16 tablolu ER diyagramı, 6 ekran taslağı (3 A + 3 B), entegrasyon sözleşmesi, 6 duraklı elle çözülmüş Clarke–Wright referansı ve 1. Hafta kontrol PDF'i tamamlandı. | Muğla mahalle koordinat sınırlarının gerçekçi belirlenmesi için OpenStreetMap koordinatları doğrulandı. | 4 |
| **2. Hafta** | SQLite veritabanı şeması (FK/CHECK/UNIQUE), 4 rol yetkilendirmesi, 4.036 siparişlik sentetik Muğla veri üreticisi, müşteri sipariş & atomik slot kilidi, araç/sürücü/depo yönetimi, Haversine mesafe matrisi ve En Yakın Komşu (NN) tamamlandı. | Eş zamanlı rezervasyonda SQLite kilit çakışması `BEGIN IMMEDIATE` ve `busy_timeout=10000` ile çözüldü. | 4 |
| **3. Hafta** | Clarke–Wright tasarruf algoritması, zaman penceresi korumalı 2-opt, Bonus OR-Tools & OSRM karşılaştırmaları, Leaflet harita & elle durak taşıma, mobil sürücü ekranı (dijital imza & ertesi gün aktarımı), OTIF analizi, Dashboard (8 KPI) ve Savunma CSV yükleyici tamamlandı. | 2-opt'un mesafeyi düşürürken zaman penceresini bozması engellenerek ihlal koruması eklendi. | 4 |
| **4. Hafta** | 4 haftalık filo (4–8 araç) ve akşam ek ücret senaryo analizi, 5 zorunlu rapor + CSV dışa aktarma, 14 birim testi (10 thread yarış testi & 180 sipariş performans testi), canlı formüllü Excel çapraz kontrol dosyası, ekran görüntüleri, final PDF raporu ve savunma rehberi tamamlandı. | Kalan iş yok; tüm teslim kontrol listesi maddeleri doğrulandı. | 4 |

---

## Ek B – Yapay Zekâ Kullanım Günlüğü

| Tarih | Araç | Ne İçin Kullandım | Nasıl Doğruladım |
|---|---|---|---|
| 1. Hafta | Google Antigravity / Gemini | 16 tablolu normalize SQLite şeması (`schema.sql`) ve ER diyagramı tasarımı | Yabancı anahtar, benzersizlik ve CHECK kısıtları `PRAGMA foreign_keys=ON` ile test edildi. |
| 2. Hafta | Google Antigravity / Gemini | Haversine mesafe matrisi ve atomik SQLite slot rezervasyon kilidi iskeleti | 6 duraklı elle hesap ve 10 iş parçacıklı eş zamanlılık testi (`test_slot_concurrency.py`) ile doğrulandı. |
| 3. Hafta | Google Antigravity / Gemini | Clarke–Wright, 2-opt, OR-Tools sarmalayıcısı ve Leaflet/Chart.js ön yüz kodlaması | `excel-kontrol/kapidarota_capraz_kontrol.xlsx` canlı Excel formülleriyle (`Fark < 1e-6`) çapraz kontrol edildi. |
| 4. Hafta | Google Antigravity / Gemini | 28 günlük senaryo simülasyonu, 14 pytest testi, rapor ve savunma rehberi düzenlemesi | `pytest -v` (14/14 geçer), canlı sunucu API testleri ve PDF sayfa/görsel incelemesi ile doğrulandı. |
