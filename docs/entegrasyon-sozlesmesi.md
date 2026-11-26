# Entegrasyon Sözleşmesi (Modül A ↔ Modül B)

**Proje:** E02 – KapıdaRota  
**Hazırlayan:** Volkan DENİZ (241602005 — Modül A & Modül B)  
**Güncelleme:** 1. Hafta Sonu (4. Hafta Doğrulandı)

## 1. Veri Akışı Özeti

`Öğrenci A (Müşteri Siparişi & Slot Rezervasyonu)` → **Ortak SQLite (`orders`, `time_slots`, `vehicles`, `drivers`)** → `Öğrenci B (Mesafe Matrisi & VRP Rotalama Motoru)` → **Ortak SQLite (`route_plans`, `routes`, `route_stops`)** → `Öğrenci A (Sürücü Mobil Ekranı, Teslimat Olayları & OTIF Analizi)`

## 2. Tablo ve Veri Sözleşmesi

| Arayüz | Üreten Modül | Tüketen Modül | Ortak Tablo / Fonksiyon | Zorunlu Alanlar ve Biçim |
|---|---|---|---|---|
| **Sipariş & Slot Girdisi** | Öğrenci A (`delivery_service.py`, `slot_service.py`) | Öğrenci B (`vrp_service.py`) | `orders` + `addresses` + `time_slots` → `StopInput` | `order_id (int)`, `order_no (str)`, `lat/lon (float)`, `total_boxes (float > 0)`, `total_weight_kg (float > 0)`, `slot_start_min (int, 0–1440)`, `slot_end_min (int > start)` |
| **Filo Kapasite Girdisi** | Öğrenci A (`vehicles`, `drivers`) | Öğrenci B (`vrp_service.py`) | `vehicles` + `drivers` → `VehicleInput` | `vehicle_id`, `capacity_boxes`, `capacity_weight_kg`, `cost_per_km`, `daily_fixed_cost`, `driver_id`, `driver_hourly_wage` |
| **Rota Planı Çıktısı** | Öğrenci B (`vrp_service.py`, `app.py`) | Öğrenci A (`delivery_service.py`, `analytics_service.py`) | `route_plans` (`is_approved=1`), `routes`, `route_stops` | `route_id`, `driver_id`, `vehicle_id`, `stop_sequence (1..m)`, `planned_arrival_min (float)`, `tw_feasible (0/1)` |
| **Teslimat Geribildirimi** | Öğrenci A (`record_delivery_event`) | Ortak Dashboard & Slot Kapasitesi | `delivery_events` + `routes` | `actual_arrival_min`, `outcome ('DELIVERED'/'PARTIAL'/'FAILED')`, `missing_items_count`, `failure_reason`, `total_duration_min / total_stops` |

## 3. REST API Uç Noktası Sözleşmesi

- `POST /api/customer/orders` (Modül A): Atomik `BEGIN IMMEDIATE` kilidi ile `time_slots.reserved_count` artırır ve `status='PENDING'` siparişi oluşturur.
- `POST /api/vrp/run` & `POST /api/vrp/plans/{id}/approve` (Modül B): Seçilen tarih/dalgadaki siparişleri `StopInput` olarak okur, `NN / CW / CW+2opt / OR-Tools` çalıştırır; onaylanan planın duraklarını `route_stops` tablosuna yazar ve siparişleri `PLANNED` yapar.
- `POST /api/routes/move-stop` (Modül B): Durak taşındığında hem `routes` özetini hem `route_stops` varış zamanlarını günceller; Modül A'nın sürücü ekranı anında güncel sırayı çeker.
- `GET /api/driver/my-route` & `POST /api/driver/deliver` (Modül A): Yalnızca oturumdaki `driver_id`'ye ait onaylı `route_stops` kayıtlarını döner ve gerçekleşen teslimatları `delivery_events` tablosuna yazar.
