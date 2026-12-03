# 6 Duraklı Elle Çözülmüş Clarke–Wright Referans Örneği ve Sistem Karşılaştırması

Bu belge, Bölüm 2 Madde 14 (1. Hafta) ve Madde 15 (Teslim Edilecekler) gereği **Öğrenci B** tarafından hazırlanan 6 duraklı Muğla Menteşe referans örneğinin adım adım elle çözümünü ve `KapıdaRota` sistem çıktısıyla (`excel-kontrol/kapidarota_capraz_kontrol.xlsx` ve `tests/test_reference_6stops.py`) birebir doğrulamasını içerir.

## 1. Girdi Verileri ve Parametreler

- **Parametreler:** $k_{\text{dolanma}} = 1.35$, Ortalama hız $v = 30\text{ km/sa}$, Sabit servis süresi $= 4\text{ dk}$, Koli başı ek süre $= 0.5\text{ dk/koli}$, Araç kapasitesi $= 45\text{ koli} / 450\text{ kg}$ (2 araç: `48 MM 105`, `48 MM 106`), $c_{\text{km}} = 6.5\text{ TL/km}$, $w_{\text{sürücü}} = 180\text{ TL/sa}$, $c_{\text{sabit}} = 700\text{ TL}$.
- **Depo (`D0`):** Orhaniye Merkez `(37.2153, 28.3636)` — Çıkış saati: `10:00` (`600 dk`).

| Durak | Mahalle | Enlem | Boylam | Koli | Ağırlık (kg) | Slot |
|---|---|---|---|---:|---:|---|
| **C1** | Kötekli | 37.1680 | 28.3780 | 12 | 110 | 10:00–12:00 |
| **C2** | Kampüs Çevresi | 37.1710 | 28.3680 | 14 | 130 | 10:00–12:00 |
| **C3** | Orhaniye | 37.2110 | 28.3660 | 10 | 95 | 10:00–12:00 |
| **C4** | Emirbeyazıt | 37.2200 | 28.3710 | 15 | 140 | 12:00–14:00 |
| **C5** | Muslihittin | 37.2160 | 28.3510 | 11 | 105 | 12:00–14:00 |
| **C6** | Karamehmet | 37.2260 | 28.3600 | 13 | 120 | 12:00–14:00 |

## 2. Haversine × 1,35 Mesafe ve Clarke–Wright Tasarruf Hesabı

Örnek elle hesap (`D0 → C1`):
$$\Delta\varphi = \text{rad}(37.1680 - 37.2153) = -0.0008255, \quad \Delta\lambda = \text{rad}(28.3780 - 28.3636) = +0.0002513$$
$$d_{0,1} = 2 \times 6371 \times \arcsin\sqrt{\sin^2(\Delta\varphi/2) + \cos\varphi_0\cos\varphi_1\sin^2(\Delta\lambda/2)} \times 1.35 = 7.306\text{ km}$$

Aynı formülle `D0 → C2 = 6.672 km` ve `C1 → C2 = 1.278 km` bulunur. En yüksek Clarke–Wright tasarrufu:
$$s_{1,2} = d_{0,1} + d_{0,2} - d_{1,2} = 7.306 + 6.672 - 1.278 = \mathbf{12.700\text{ km}}$$

Depoya uzak (~7 km) ancak birbirine çok yakın (~1,28 km) olan **Kötekli (C1) ve Kampüs (C2)** çifti ilk birleştirmeyi alır (`[C1, C2]`, toplam 26 koli / 240 kg $\le 45/450$, slot `10:00-12:00` uygun). Ardından `C3` (10 koli) eklenerek **Rota 1 = `[C3, C1, C2]`** (36 koli / 335 kg, doluluk `%80.0`) oluşur; 4. durağın eklenmesi 45 koli kapasitesini aştığı için `C4, C5, C6` (39 koli / 365 kg, doluluk `%86.7`, slot `12:00-14:00`) **Rota 2 = `[C4, C6, C5]`** olarak birleşir.

## 3. Elle / Excel Çözümü ile Sistem Çıktısı Karşılaştırması

| Yöntem | Araç | Elle / Excel (km) | Python Sistem (km) | Mutlak Fark | Toplam Maliyet (TL) | ZP İhlali |
|---|---:|---:|---:|---:|---:|---:|
| **En Yakın Komşu (NN)** | 2 | 23.715 | 23.715 | 0.0000 | 1.984,78 | 0 |
| **Clarke–Wright (CW)** | 2 | 21.350 | 21.350 | 0.0000 | 1.958,15 | 0 |
| **CW + 2-opt** | 2 | 21.350 | 21.350 | 0.0000 | 1.958,15 | 0 |

*(Not: Aktif 6 araçlı filo — 75 koli kapasiteli büyük panelvan — ile `data/savunma_ornek_6_durak.csv` arayüzden yüklendiğinde hem `CW + 2-opt` hem de Bonus `OR-Tools` çözücüsü **20,223 km** ve **1.630,61 TL** ile birebir aynı global optimumu üretmektedir.)*
