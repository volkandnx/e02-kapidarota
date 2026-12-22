# E02 – KapıdaRota Proje Savunma Rehberi

Bu rehber, Bölüm 2 Madde 19'daki **5 zorunlu savunma sorusunun** matematiksel ve kod düzeyindeki eksiksiz yanıtlarını, canlı parametre değişikliği tahmin tablosunu ve 5 dakikalık canlı kod değişikliği noktalarını içerir.

---

## 1. Beş Savunma Sorusunun Yanıtları ve Kod Referansları

### Soru 1: Clarke–Wright tasarruf formülünde iki müşteri depoya çok uzak ama birbirine çok yakınsa tasarruf neden büyük çıkar? Bu çift zaman penceresi yüzünden birleştirilemiyorsa algoritmanız ne yapıyor? Kodda gösterin.
- **Lojistik & Matematiksel Yanıt:** Tasarruf formülü $s_{ij} = d_{0i} + d_{0j} - d_{ij}$ şeklindedir. $i$ ve $j$ depoya çok uzaksa ($d_{0i}$ ve $d_{0j}$ büyük) her ikisini ayrı ayrı depodan ziyaret etmek $2(d_{0i}+d_{0j})$ mesafe gerektirir; birbirine çok yakınsalar ($d_{ij} \approx 0$) tek bir gidiş-dönüşle ikisi birden ziyaret edilerek $d_{0i}+d_{0j}-d_{ij}$ kadar büyük bir mesafe kazanılır. Örneğin Menteşe Depo'dan Kötekli (`C1`, 7,31 km) ve Kampüs (`C2`, 6,67 km) arası yalnızca `1,28 km` olduğu için $s_{1,2} = 12,70\text{ km}$ ile en yüksek tasarrufu verir.
- **Zaman Penceresi Çakışmasında Algoritma Davranışı:** Birleştirme aday yönelimlerinin (`R_a + R_b`, `R_b + R_a` vb.) her biri `_check_route_tw_only(...)` fonksiyonundan geçirilir. Hiçbir yönelim $a_k \le \text{slot\_bitişi}$ koşulunu sağlamazsa birleştirme **reddedilir**, `rejected_merges` listesine `reason="TIME_WINDOW"` olarak kaydedilir ve algoritma tasarruf listesindeki bir sonraki çifte geçer.
- **Kodda Gösterilecek Yer:** `src/services/vrp_service.py` → `solve_clarke_wright()` fonksiyonu, `best_merged is None` bloğu ve `rejected_merges.append(...)`.

### Soru 2: 2-opt toplam km'yi %4 azaltırken zaman penceresi ihlali oluşturabilir mi? Sisteminiz bunu nasıl engelliyor?
- **Lojistik Yanıt:** **Evet, kesinlikle oluşturabilir!** 2-opt bir rotadaki `[i..j]` alt dizisini ters çevirir. Ters çevirme işlemi toplam yolu kısaltsa bile eskiden erken ziyaret edilen `i` durağını daha sonraya iter; eğer `i` durağının zaman penceresi dar ise (`a_i > slot_bitişi`) zaman penceresi ihlali doğar.
- **Sistemin Engelleme Mekanizması:** `improve_route_with_2opt()` iç döngüsünde önce mesafe kazancı (`cand_km < best_km - 1e-6`) kontrol edilir, hemen ardından `_check_route_tw_only(candidate, ...)` çağrılır. Yalnızca `cand_viol <= base_violations` ise değişim kabul edilir; aksi halde swap reddedilir ve `blocked_tw` sayacı artırılır.
- **Doğrulama Testi:** `tests/test_vrp_constraints_and_edges.py` → `test_2opt_blocks_swap_that_violates_time_window` testi bu senaryoyu doğrudan kanıtlar.

### Soru 3: Araç kapasitesini %20 artırın. Araç sayısı, km ve zamanında teslim oranı nasıl değişti? Kapasite artışı her zaman maliyeti düşürür mü?
- **Beklenen Değişim:** Kapasite %20 arttığında (ör. 45→54, 60→72, 75→90 koli) hacim/ağırlık kısıtı gevşer; aynı dalgada daha fazla durak tek araçta birleşebilir → **araç sayısı ve toplam km azalır** (veya sabit kalır). Ancak zaman penceresi (2 saatlik slot) darboğaza girerse bir araca daha fazla durak sığmayabilir ve zamanında teslim oranı iyileşmez.
- **Kapasite Artışı Her Zaman Maliyeti Düşürür mü?** **Hayır.** İki nedeni vardır: (1) Daha büyük araçların günlük sabit maliyeti (`daily_fixed_cost`) ve km yakıt maliyeti (`cost_per_km`) daha yüksektir; (2) Dar 2 saatlik zaman pencereleri yüzünden araç kapasitesi tam dolamadan süre dolduğu için büyük araç yarı boş döner ve sipariş başı maliyet artabilir.

### Soru 4: Akşam slotuna ek ücret senaryosunda müşterilerin %25'inin kaydığını varsaydınız. Bu varsayım sonucu ne kadar etkiliyor? Gerçek kayma oranını sistemde hangi veriyle ölçebilirsiniz?
- **Varsayımın Etkisi:** 4 haftalık simülasyonda %25 kayma ile zaman penceresi ihlali `263 → 194` (-69 ihlal, -%26,2) düşerken toplam dağıtım maliyeti `434.855 TL → 406.990 TL`'ye iner. Kayma oranı %10'a düşerse ihlal kazancı küçülür ama ek ücret geliri artar; %40'a çıkarsa ihlaller daha da düşer fakat öğle dalgası yoğunlaşır. (Arayüzdeki Senaryo Analizi ekranından kayma oranı canlı değiştirilebilir.)
- **Gerçek Kayma Oranını Ölçme Verisi:** Sistemde (a) **A/B testi veya politika öncesi–sonrası `time_slots` rezervasyon dağılımı** (`18:00-20:00` payının ek ücret öncesi vs sonrası düşüşü), (b) müşterinin slot seçim ekranındaki **sepet terk oranı** ve (c) ek ücretli slottan vazgeçip `16:00-18:00` seçen tekrarlı müşterilerin sipariş geçmişi (`orders.customer_id` + `time_slots.slot_label`) ile ölçülür.

### Soru 5: Haversine × 1,35 ile hesaplanan mesafeler Muğla'nın engebeli mahallelerinde hangi yönde hata yapar? Bu hata rota sırasını mı, toplam maliyeti mi, zaman penceresi kontrolünü mü daha çok etkiler?
- **Hata Yönü:** Muğla merkez ile Kötekli/Kampüs arasındaki yükselti farkı, virajlı yollar ve tek yönlü sokaklar nedeniyle sabit `1.35` katsayısı engebeli/eğimli bölgelerde gerçek karayolu mesafesini ve özellikle yokuş çıkarken seyahat süresini **olduğundan düşük (underestimate)** tahmin eder (OSRM/topografya karşılaştırma modülümüzde +%8–15 sapma gözlenir).
- **En Çok Etkilenen Çıktı:** En kritik etki **zaman penceresi kontrolündedir**! Çünkü her duraktaki küçük süre eksiklikleri rota boyunca **kümülatif olarak birikir** ($a_k = \max(a_{k-1} + s_{k-1} + t_{k-1,k}, \text{slot\_başlangıç})$) ve son duraklarda planlanan varış uygun görünürken sahada geç teslimata (OTIF düşüşüne) yol açar. İkinci sırada km bazlı toplam maliyet, en az ise yerel komşuluk ilişkileri büyük ölçüde korunduğu için rota sırası etkilenir.

---

## 2. Canlı Parametre Değişikliği Tahmin Tablosu (Savunma Adım 3)

| Değiştirilen Parametre | Yön | Beklenen Sonuç ve Nedeni |
|---|---|---|
| `detour_factor` ($k_{\text{dolanma}}$) | `1.35 → 1.55` (+%15) | Toplam km ve seyahat süresi +%15 artar; daha dar zaman pencerelerinde araç sayısı veya ihlal artabilir; km maliyeti yükselir. |
| `speed_evening_kmh` | `24 → 18 km/sa` | Mesafe (km) **değişmez**, ancak seyahat süresi +%33 artar → akşam dalgasında zaman penceresi ihlalleri ve sürücü saat maliyeti artar. |
| `service_base_min` | `4 → 8 dk` | Her durakta +4 dk eklenir; 10 duraklı rotada +40 dk → tek araca sığan durak sayısı azalır, daha fazla araç veya ihlal gerekir. |
| `slot_warning_threshold` | `0.85 → 0.70` | Isı haritasında ve müşteri ekranında "Kısıtlı" uyarısı veren slot sayısı artar; toplam kapasite değişmez. |
| `evening_shift_rate` | `%25 → %40` | Akşam dalgasındaki ZP ihlalleri daha fazla azalır; akşam ek ücret geliri düşer, öğle dalgası doluluğu artar. |

---

## 3. 5 Dakikalık Canlı Kod Değişikliği Haritası (Savunma Adım 5)

- **Yeni slot uyarı eşiği veya durum sınıfı eklemek:** `src/services/slot_service.py` → `get_slot_status()`
- **Zaman penceresinde erken varışı gecikme/ihlal saymak veya esnetmek:** `src/services/analytics_service.py` → `compute_otif_from_records()` (`is_on_time` satırı)
- **Clarke–Wright'ta tasarruf sıralamasını veya kapasite kısıtını değiştirmek:** `src/services/vrp_service.py` → `solve_clarke_wright()`
- **Dağıtım maliyeti formülüne karbon veya soğutma ek kalemi eklemek:** `src/services/vrp_service.py` → `evaluate_route_schedule()` (`route_cost` satırı)
