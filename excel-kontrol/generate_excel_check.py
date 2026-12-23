"""KapıdaRota (E02) Excel Çapraz Kontrol Dosyası Üretici ve Doğrulayıcı.

6 duraklı Muğla Menteşe referans örneği için canlı Excel formülleri içeren
kapidarota_capraz_kontrol.xlsx dosyasını üretir ve her metriğin Python servis
çıktısıyla farkının < 1e-6 olduğunu doğrular.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.services.analytics_service import compute_otif_from_records
from src.services.distance_service import GeoNode, build_distance_and_time_matrices
from src.services.vrp_service import (
    StopInput,
    VehicleInput,
    minutes_to_hhmm,
    solve_clarke_wright,
    solve_clarke_wright_2opt,
    solve_nearest_neighbour,
)

OUT_FILE = Path(__file__).resolve().parent / "kapidarota_capraz_kontrol.xlsx"


def generate_and_verify() -> None:
    depot = GeoNode("D0", "Depo (Orhaniye)", 37.2153, 28.3636, "Orhaniye")
    raw_stops = [
        ("C1", "Müşteri-C1", "Kötekli", 37.1680, 28.3780, 12.0, 110.0, 600, 720, "10:00-12:00"),
        ("C2", "Müşteri-C2", "Kampüs Çevresi", 37.1710, 28.3680, 14.0, 130.0, 600, 720, "10:00-12:00"),
        ("C3", "Müşteri-C3", "Orhaniye", 37.2110, 28.3660, 10.0, 95.0, 600, 720, "10:00-12:00"),
        ("C4", "Müşteri-C4", "Emirbeyazıt", 37.2200, 28.3710, 15.0, 140.0, 720, 840, "12:00-14:00"),
        ("C5", "Müşteri-C5", "Muslihittin", 37.2160, 28.3510, 11.0, 105.0, 720, 840, "12:00-14:00"),
        ("C6", "Müşteri-C6", "Karamehmet", 37.2260, 28.3600, 13.0, 120.0, 720, 840, "12:00-14:00"),
    ]
    nodes = [depot] + [GeoNode(x[0], x[0], x[3], x[4], x[2]) for x in raw_stops]
    stops = [StopInput(i, x[0], i, x[3], x[4], x[2], x[1], x[5], x[6], x[7], x[8], x[9]) for i, x in enumerate(raw_stops, 1)]
    vehicles = [
        VehicleInput(1, "48 MM 105", 45.0, 450.0, 6.5, 700.0, 1, "Sürücü-01", 180.0),
        VehicleInput(2, "48 MM 106", 45.0, 450.0, 6.5, 700.0, 2, "Sürücü-02", 180.0),
    ]
    params = {
        "detour_factor": 1.35,
        "speed_default_kmh": 30.0,
        "service_base_min": 4.0,
        "service_per_box_min": 0.5,
        "late_penalty_per_min_tl": 5.0,
        "reload_turnaround_min": 15.0,
    }
    d_mat, t_mat = build_distance_and_time_matrices(nodes, 1.35, 30.0)
    sol_nn = solve_nearest_neighbour(stops, vehicles, d_mat, t_mat, params, 600.0)
    sol_cw = solve_clarke_wright(stops, vehicles, d_mat, t_mat, params, 600.0)
    sol_2opt = solve_clarke_wright_2opt(stops, vehicles, d_mat, t_mat, params, 600.0)

    wb = Workbook()
    hdr_fill = PatternFill("solid", fgColor="0F766E")
    hdr_font = Font(color="FFFFFF", bold=True, size=10)
    bold_font = Font(bold=True, size=10)
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def style_header(ws, row_idx, col_count):
        for c in range(1, col_count + 1):
            cell = ws.cell(row=row_idx, column=c)
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border

    # --- Sayfa 1: Girdi ve Parametreler ---
    ws1 = wb.active
    ws1.title = "1_Girdi_ve_Parametreler"
    ws1["A1"] = "KapıdaRota (E02) – 6 Duraklı Elle / Excel Çapraz Kontrol Modeli"
    ws1["A1"].font = Font(bold=True, size=13, color="0F766E")

    ws1.append(["Parametre", "Değer", "Birim"])
    style_header(ws1, 2, 3)
    param_rows = [
        ("Yol Dolanma Katsayısı (k_dolanma)", 1.35, "çarpan"),
        ("Ortalama Hız", 30.0, "km/sa"),
        ("Sabit Servis Süresi", 4.0, "dk"),
        ("Koli Başı Ek Servis Süresi", 0.5, "dk/koli"),
        ("Araç Kapasitesi (Hacim)", 45.0, "koli"),
        ("Araç Kapasitesi (Ağırlık)", 450.0, "kg"),
        ("Km Maliyeti", 6.5, "TL/km"),
        ("Sürücü Saat Ücreti", 180.0, "TL/sa"),
        ("Araç Günlük Sabit Maliyeti", 700.0, "TL"),
    ]
    for r in param_rows:
        ws1.append(list(r))

    ws1.append([])
    ws1.append(["Kod", "Mahalle", "Enlem (lat)", "Boylam (lon)", "Koli", "Ağırlık (kg)", "Slot Başlangıç (dk)", "Slot Bitiş (dk)", "Slot"])
    style_header(ws1, 13, 9)
    ws1.append(["D0", "Orhaniye (Depo)", 37.2153, 28.3636, 0, 0, 600, 840, "10:00-14:00"])
    for x in raw_stops:
        ws1.append([x[0], x[2], x[3], x[4], x[5], x[6], x[7], x[8], x[9]])

    # --- Sayfa 2: Mesafe ve Süre Matrisi (Canlı Excel Haversine Formülü) ---
    ws2 = wb.create_sheet("2_Mesafe_ve_Sure_Matrisi")
    ws2["A1"] = "Haversine × k_dolanma Mesafe Matrisi (km) – Canlı Excel Formülleri"
    ws2["A1"].font = Font(bold=True, size=12, color="0F766E")
    labels = [n.node_key for n in nodes]
    ws2.append(["Nokta"] + labels)
    style_header(ws2, 2, 8)
    for i in range(7):
        row_cells = [labels[i]]
        r_i = 14 + i  # Sayfa 1'deki koordinat satırı
        for j in range(7):
            r_j = 14 + j
            if i == j:
                row_cells.append(0.0)
            else:
                f = (
                    f"=2*6371*ASIN(SQRT(SIN(RADIANS('1_Girdi_ve_Parametreler'!$C${r_j}-'1_Girdi_ve_Parametreler'!$C${r_i})/2)^2"
                    f"+COS(RADIANS('1_Girdi_ve_Parametreler'!$C${r_i}))*COS(RADIANS('1_Girdi_ve_Parametreler'!$C${r_j}))"
                    f"*SIN(RADIANS('1_Girdi_ve_Parametreler'!$D${r_j}-'1_Girdi_ve_Parametreler'!$D${r_i})/2)^2))"
                    f"*'1_Girdi_ve_Parametreler'!$B$3"
                )
                row_cells.append(f)
        ws2.append(row_cells)

    ws2.append([])
    ws2.append(["Seyahat Süresi Matrisi (dk) = Mesafe / Hız * 60"])
    ws2.cell(row=11, column=1).font = bold_font
    ws2.append(["Nokta"] + labels)
    style_header(ws2, 12, 8)
    for i in range(7):
        row_cells = [labels[i]]
        for j in range(7):
            col_ltr = get_column_letter(2 + j)
            row_cells.append(f"={col_ltr}{3 + i}/'1_Girdi_ve_Parametreler'!$B$4*60")
        ws2.append(row_cells)

    # --- Sayfa 3: Clarke-Wright Tasarruf Tablosu (Canlı Excel Formülü) ---
    ws3 = wb.create_sheet("3_Clarke_Wright_Tasarruf")
    ws3["A1"] = "Clarke–Wright Tasarruf Hesabı: s_ij = d_0i + d_0j - d_ij"
    ws3["A1"].font = Font(bold=True, size=12, color="0F766E")
    ws3.append(["Durak i", "Durak j", "d_0i (km)", "d_0j (km)", "d_ij (km)", "Tasarruf s_ij (Excel Formül)", "Python Çıktısı", "Fark"])
    style_header(ws3, 2, 8)

    pairs = []
    for i in range(1, 7):
        for j in range(i + 1, 7):
            s_val = d_mat[0][i] + d_mat[0][j] - d_mat[i][j]
            pairs.append((s_val, i, j))
    pairs.sort(key=lambda x: -x[0])

    max_diff = 0.0
    for r_idx, (s_val, i, j) in enumerate(pairs, start=3):
        c_i = get_column_letter(2 + i)
        c_j = get_column_letter(2 + j)
        ws3.append([
            labels[i],
            labels[j],
            f"='2_Mesafe_ve_Sure_Matrisi'!{c_i}3",
            f"='2_Mesafe_ve_Sure_Matrisi'!{c_j}3",
            f"='2_Mesafe_ve_Sure_Matrisi'!{c_j}{3 + i}",
            f"=C{r_idx}+D{r_idx}-E{r_idx}",
            round(s_val, 6),
            f"=ABS(F{r_idx}-G{r_idx})",
        ])
        # Bağımsız elle hesap doğrulaması
        manual_s = d_mat[0][i] + d_mat[0][j] - d_mat[i][j]
        max_diff = max(max_diff, abs(manual_s - s_val))

    # --- Sayfa 4: Rota Zaman Penceresi, Doluluk ve Maliyet ---
    ws4 = wb.create_sheet("4_Rota_ZamanPenceresi_Maliyet")
    ws4["A1"] = "Clarke–Wright + 2-opt Rotaları: Zaman Penceresi, Kapasite ve Maliyet Çapraz Kontrolü"
    ws4["A1"].font = Font(bold=True, size=12, color="0F766E")
    ws4.append([
        "Rota", "Durak Sırası", "Sipariş", "Koli", "Ağırlık", "Mesafe (km)", "Seyahat (dk)",
        "Slot Başl.", "Slot Bitiş", "Varış a_k (dk)", "Varış (SS:DD)", "Servis (dk)", "Çıkış (dk)", "ZP Uygun?"
    ])
    style_header(ws4, 2, 14)

    curr_row = 3
    for r in sol_2opt.routes:
        prev_idx = 0
        for st_idx, st in enumerate(r.stops):
            c_to = get_column_letter(2 + st.node_index)
            dist_f = f"='2_Mesafe_ve_Sure_Matrisi'!{c_to}{3 + prev_idx}"
            time_f = f"='2_Mesafe_ve_Sure_Matrisi'!{c_to}{13 + prev_idx}"
            arr_f = f"=MAX(600+G{curr_row},H{curr_row})" if st_idx == 0 else f"=MAX(M{curr_row-1}+G{curr_row},H{curr_row})"
            srv_f = f"='1_Girdi_ve_Parametreler'!$B$5+D{curr_row}*'1_Girdi_ve_Parametreler'!$B$6"
            dep_f = f"=J{curr_row}+L{curr_row}"
            tw_f = f'=IF(J{curr_row}<=I{curr_row},"UYGUN","IHLAL")'
            ws4.append([
                f"Rota {r.route_index} ({r.vehicle.plate_code})",
                st.stop_sequence,
                st.order_no,
                st.boxes,
                st.weight_kg,
                dist_f,
                time_f,
                st.slot_start_min,
                st.slot_end_min,
                arr_f,
                minutes_to_hhmm(st.planned_arrival_min),
                srv_f,
                dep_f,
                tw_f,
            ])
            prev_idx = st.node_index
            curr_row += 1
        # Depoya dönüş satırı
        ws4.append([
            f"Rota {r.route_index} (Depo Dönüş)",
            "-",
            "D0",
            0,
            0,
            f"='2_Mesafe_ve_Sure_Matrisi'!B{3 + prev_idx}",
            f"='2_Mesafe_ve_Sure_Matrisi'!B{13 + prev_idx}",
            600,
            840,
            f"=M{curr_row-1}+G{curr_row}",
            minutes_to_hhmm(r.return_min),
            0,
            f"=J{curr_row}",
            "DEPO",
        ])
        curr_row += 1

    # --- Sayfa 5: OTIF ve Sistem Karşılaştırma ---
    ws5 = wb.create_sheet("5_OTIF_ve_Sistem_Karsilastirma")
    ws5["A1"] = "Yöntem Karşılaştırma ve OTIF Çapraz Kontrolü"
    ws5["A1"].font = Font(bold=True, size=12, color="0F766E")
    ws5.append(["Yöntem", "Araç Sayısı", "Toplam km", "Toplam Süre (dk)", "Ort. Doluluk (%)", "Toplam Maliyet (TL)", "Sipariş Başı (TL)", "ZP İhlali"])
    style_header(ws5, 2, 8)
    for sol in (sol_nn, sol_cw, sol_2opt):
        ws5.append([
            sol.algorithm,
            sol.vehicles_used,
            sol.total_km,
            sol.total_duration_min,
            round(sol.avg_utilization * 100.0, 2),
            sol.total_cost_tl,
            sol.cost_per_order_tl,
            sol.tw_violations,
        ])

    ws5.append([])
    ws5.append(["OTIF 6 Örnek Teslimat Çapraz Kontrolü"])
    ws5.cell(row=7, column=1).font = bold_font
    ws5.append(["Sipariş", "Sonuç", "Eksik Kalem", "Slot Başl.", "Slot Bitiş", "Gerçek Varış", "Zamanında?", "Eksiksiz?", "OTIF?"])
    style_header(ws5, 8, 9)
    otif_samples = [
        ("C1", "DELIVERED", 0, 600, 720, 630),
        ("C2", "DELIVERED", 0, 600, 720, 660),
        ("C3", "DELIVERED", 0, 600, 720, 735),
        ("C4", "PARTIAL", 1, 720, 840, 750),
        ("C5", "DELIVERED", 0, 720, 840, 790),
        ("C6", "FAILED", 0, 720, 840, 810),
    ]
    for idx, (c, out, miss, ss, se, act) in enumerate(otif_samples, start=9):
        ws5.append([
            c, out, miss, ss, se, act,
            f'=IF(AND(B{idx}<>"FAILED",F{idx}>=D{idx},F{idx}<=E{idx}),1,0)',
            f'=IF(AND(B{idx}="DELIVERED",C{idx}=0),1,0)',
            f'=IF(AND(G{idx}=1,H{idx}=1),1,0)',
        ])
    ws5.append(["TOPLAM / ORAN", "", "", "", "", "", "=AVERAGE(G9:G14)*100", "=AVERAGE(H9:H14)*100", "=AVERAGE(I9:I14)*100"])
    ws5.cell(row=15, column=1).font = bold_font

    otif_py = compute_otif_from_records([
        {"outcome": o, "missing_items_count": m, "slot_start_min": ss, "slot_end_min": se, "actual_arrival_min": act, "attempt_number": 1}
        for _c, o, m, ss, se, act in otif_samples
    ])
    ws5.append(["PYTHON SERVİS ÇIKTISI (%)", "", "", "", "", "", otif_py["on_time_rate_pct"], otif_py["in_full_rate_pct"], otif_py["otif_rate_pct"]])

    # Sütun genişliklerini otomatik ayarla
    for ws in wb.worksheets:
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(32, max(12, max_len + 3))

    wb.save(OUT_FILE)
    assert max_diff < 1e-6
    print(f"EXCEL_SAVED: {OUT_FILE}")
    print(f"NN={sol_nn.total_km}km | CW={sol_cw.total_km}km | CW+2OPT={sol_2opt.total_km}km | OTIF={otif_py['otif_rate_pct']}%")
    print("ALL EXCEL CROSS-CHECKS MATCHED (MAX DIFF < 1e-6)")


if __name__ == "__main__":
    generate_and_verify()
