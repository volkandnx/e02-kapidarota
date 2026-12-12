"""KapıdaRota (E02) Sentetik Veri Üretme Betiği.

Muğla merkez (Menteşe) mahalleleri için gerçekçi ama tamamen sentetik veri üretir
(gerçek kişi adı, telefon veya T.C. kimlik numarası içermez):
- 1 depo (Orhaniye Merkez Dağıtım Deposu)
- 6 soğutmalı panelvan araç (3 farklı kapasite sınıfı)
- 8 sürücü
- 12 basitleştirilmiş market ürünü
- 400 müşteri adresi (Kötekli, Kampüs Çevresi, Orhaniye, Emirbeyazıt, Muslihittin, Karamehmet)
- 29 gün x 5 slot = 145 slot kaydı (28 gün geçmiş + bugün)
- 4 haftalık geçmişte 3.600+ sipariş (18:00-20:00 akşam slotunda belirgin yığılma)
- 2.400+ teslimat olayı (~%6 başarısız, ~%4 kısmi, ~%90 teslim edildi)
"""

from __future__ import annotations

import csv
import datetime
import json
import random
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.data.db import (
    DEFAULT_DB_PATH,
    SCHEMA_PATH,
    ensure_default_parameters,
    get_connection,
    hash_password,
    init_database,
    load_parameters,
)
from src.services.distance_service import (
    GeoNode,
    build_distance_and_time_matrices,
    persist_distance_matrix,
    speed_for_wave,
)
from src.services.vrp_service import (
    StopInput,
    VehicleInput,
    solve_clarke_wright,
    solve_clarke_wright_2opt,
    solve_nearest_neighbour,
)

# Muğla Menteşe mahalle koordinat aralıkları ve talep ağırlıkları
NEIGHBORHOODS: List[Tuple[str, float, float, float, float, float]] = [
    # (Ad, lat_min, lat_max, lon_min, lon_max, ağırlık)
    ("Kötekli", 37.1625, 37.1745, 28.3680, 28.3855, 0.28),
    ("Kampüs Çevresi", 37.1655, 37.1775, 28.3560, 28.3690, 0.16),
    ("Orhaniye", 37.2060, 37.2175, 28.3585, 28.3715, 0.17),
    ("Emirbeyazıt", 37.2145, 37.2235, 28.3605, 28.3745, 0.16),
    ("Muslihittin", 37.2105, 37.2215, 28.3465, 28.3595, 0.13),
    ("Karamehmet", 37.2205, 37.2295, 28.3530, 28.3670, 0.10),
]

SLOTS_SPEC = [
    # (slot_label, wave_label, start_min, end_min, default_cap, default_price_adj, raw_demand_weight)
    ("10:00-12:00", "SABAH", 600, 720, 45, -15.0, 0.11),
    ("12:00-14:00", "SABAH", 720, 840, 45, 0.0, 0.15),
    ("14:00-16:00", "OGLE", 840, 960, 45, 0.0, 0.17),
    ("16:00-18:00", "OGLE", 960, 1080, 45, 0.0, 0.21),
    ("18:00-20:00", "AKSAM", 1080, 1200, 48, 0.0, 0.36),  # Akşam belirgin yığılma
]

PRODUCTS_SPEC = [
    ("MM-001", "Günlük Süt & Peynir Paketi", "Süt ve Kahvaltılık", 1.0, 4.5, 285.0, 1),
    ("MM-002", "Taze Meyve-Sebze Kasası", "Manav", 1.5, 6.0, 240.0, 1),
    ("MM-003", "Dondurulmuş Gıda Seti", "Dondurulmuş", 0.8, 3.2, 310.0, 1),
    ("MM-004", "Kasap Et & Tavuk Paketi", "Şarküteri", 0.7, 3.0, 520.0, 1),
    ("MM-005", "Temel Gıda (Bakliyat & Yağ)", "Temel Gıda", 1.2, 7.5, 390.0, 0),
    ("MM-006", "5L İçme Suyu (2'li Paket)", "İçecek", 1.4, 10.2, 85.0, 0),
    ("MM-007", "Fırın & Unlu Mamul Paketi", "Fırın", 0.6, 1.8, 125.0, 0),
    ("MM-008", "Ev Temizlik & Deterjan Seti", "Temizlik", 1.3, 6.5, 340.0, 0),
    ("MM-009", "Kahvaltılık Zeytin & Bal", "Süt ve Kahvaltılık", 0.5, 2.4, 295.0, 0),
    ("MM-010", "Atıştırmalık & İçecek Kolisi", "İçecek", 1.0, 4.0, 210.0, 0),
    ("MM-011", "Kişisel Bakım Paketi", "Kozmetik", 0.5, 2.0, 265.0, 0),
    ("MM-012", "Evcil Hayvan Mama Paketi", "Pet", 1.6, 8.0, 410.0, 0),
]

VEHICLES_SPEC = [
    ("48 MM 101", "Soğutmalı Panelvan L1 (Büyük)", 75.0, 750.0, 8.5, 950.0, 1),
    ("48 MM 102", "Soğutmalı Panelvan L2 (Büyük)", 75.0, 750.0, 8.5, 950.0, 1),
    ("48 MM 103", "Soğutmalı Panelvan M1 (Orta)", 60.0, 600.0, 7.5, 820.0, 1),
    ("48 MM 104", "Soğutmalı Panelvan M2 (Orta)", 60.0, 600.0, 7.5, 820.0, 1),
    ("48 MM 105", "Soğutmalı Panelvan S1 (Kompakt)", 45.0, 450.0, 6.5, 700.0, 1),
    ("48 MM 106", "Soğutmalı Panelvan S2 (Kompakt)", 45.0, 450.0, 6.5, 700.0, 1),
]

DRIVERS_SPEC = [
    ("DRV-01", "Sürücü-01 (Vardiya A)", 190.0, "TAM_GUN", 1),
    ("DRV-02", "Sürücü-02 (Vardiya A)", 190.0, "TAM_GUN", 2),
    ("DRV-03", "Sürücü-03 (Vardiya A)", 185.0, "TAM_GUN", 3),
    ("DRV-04", "Sürücü-04 (Vardiya B)", 185.0, "TAM_GUN", 4),
    ("DRV-05", "Sürücü-05 (Vardiya B)", 175.0, "SABAH", 5),
    ("DRV-06", "Sürücü-06 (Vardiya B)", 175.0, "AKSAM", 6),
    ("DRV-07", "Sürücü-07 (Yedek 1)", 180.0, "SABAH", None),
    ("DRV-08", "Sürücü-08 (Yedek 2)", 180.0, "AKSAM", None),
]

FAILURE_REASONS_WEIGHTED = [
    ("MUSTERI_EVDE_YOK", 0.48),
    ("ADRES_HATALI", 0.22),
    ("ARAC_GECIKMESI", 0.16),
    ("MUSTERI_IPTAL", 0.09),
    ("SOGUK_ZINCIR_HASAR", 0.05),
]


def _weighted_choice(rng: random.Random, items: List[Tuple[str, float]]) -> str:
    r = rng.random()
    acc = 0.0
    for val, w in items:
        acc += w
        if r <= acc:
            return val
    return items[-1][0]


def persist_solution(
    conn: sqlite3.Connection,
    plan_date: str,
    wave_label: str,
    sol,
    params: Dict[str, float],
    is_approved: int = 0,
) -> int:
    """VRPSolution çıktısını route_plans, routes ve route_stops tablolarına yazar."""
    now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        """
        INSERT INTO route_plans (
            plan_date, wave_label, algorithm, parameters_json,
            total_orders, vehicles_used, total_km, total_duration_min,
            total_cost_tl, cost_per_order_tl, avg_utilization,
            tw_violations, solve_time_ms, is_approved, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            plan_date,
            wave_label,
            sol.algorithm,
            json.dumps(params, ensure_ascii=False),
            sol.total_orders,
            sol.vehicles_used,
            sol.total_km,
            sol.total_duration_min,
            sol.total_cost_tl,
            sol.cost_per_order_tl,
            sol.avg_utilization,
            sol.tw_violations,
            sol.solve_time_ms,
            is_approved,
            now_iso,
        ),
    )
    plan_id = int(cur.lastrowid)

    for r in sol.routes:
        r_cur = conn.execute(
            """
            INSERT INTO routes (
                route_plan_id, vehicle_id, driver_id, route_index,
                total_stops, total_boxes, total_weight_kg,
                volume_utilization, weight_utilization, utilization,
                total_km, total_duration_min, total_cost_tl, tw_violations
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan_id,
                r.vehicle.vehicle_id,
                r.vehicle.driver_id,
                r.route_index,
                len(r.stops),
                r.total_boxes,
                r.total_weight_kg,
                r.volume_utilization,
                r.weight_utilization,
                r.utilization,
                r.total_km,
                r.total_duration_min,
                r.total_cost_tl,
                r.tw_violations,
            ),
        )
        route_id = int(r_cur.lastrowid)
        conn.executemany(
            """
            INSERT INTO route_stops (
                route_id, order_id, stop_sequence, distance_from_prev_km,
                travel_from_prev_min, planned_arrival_min, service_min,
                planned_departure_min, slot_start_min, slot_end_min,
                tw_feasible, late_minutes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    route_id,
                    st.order_id,
                    st.stop_sequence,
                    st.distance_from_prev_km,
                    st.travel_from_prev_min,
                    st.planned_arrival_min,
                    st.service_min,
                    st.planned_departure_min,
                    st.slot_start_min,
                    st.slot_end_min,
                    1 if st.tw_feasible else 0,
                    st.late_minutes,
                )
                for st in r.stops
            ],
        )
    return plan_id


def generate_seed_database(
    db_path: Path = DEFAULT_DB_PATH,
    base_today: datetime.date = datetime.date(2026, 12, 23),
) -> Dict[str, int]:
    """Temiz SQLite veritabanını oluşturur ve tüm sentetik Muğla verisini doldurur."""
    if db_path.exists():
        db_path.unlink()
    init_database(db_path)

    rng = random.Random(42)
    conn = get_connection(db_path)
    try:
        ensure_default_parameters(conn)
        params = load_parameters(conn)

        # 1. Depo
        conn.execute(
            """
            INSERT INTO depots (name, neighborhood, lat, lon, address_text)
            VALUES ('Menteşe Market Merkez Dağıtım Deposu', 'Orhaniye', 37.2153, 28.3636,
                    'Orhaniye Mah. İsmet İnönü Cad. No:48, Menteşe / Muğla')
            """
        )
        depot_node = GeoNode("DEPOT_1", "Menteşe Merkez Depo", 37.2153, 28.3636, "Orhaniye")

        # 2. Ürünler
        conn.executemany(
            """
            INSERT INTO products (sku, name, category, box_volume, weight_kg, unit_price, requires_cold)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            PRODUCTS_SPEC,
        )
        products = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]

        # 3. Araçlar ve Sürücüler
        conn.executemany(
            """
            INSERT INTO vehicles (plate_code, model_label, capacity_boxes, capacity_weight_kg,
                                  cost_per_km, daily_fixed_cost, is_refrigerated)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            VEHICLES_SPEC,
        )
        conn.executemany(
            """
            INSERT INTO drivers (code, alias_name, hourly_wage, shift_type, assigned_vehicle_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            DRIVERS_SPEC,
        )

        # 4. 400 Sentetik Müşteri ve Adres (Muğla Merkez Mahalleleri)
        nh_weights = [n[5] for n in NEIGHBORHOODS]
        customers_meta: List[Tuple[int, int, str, float, float, str]] = []
        for idx in range(1, 401):
            nh_idx = rng.choices(range(len(NEIGHBORHOODS)), weights=nh_weights, k=1)[0]
            nh_name, lat_lo, lat_hi, lon_lo, lon_hi, _ = NEIGHBORHOODS[nh_idx]
            seg = "KAMPUS" if nh_name in ("Kötekli", "Kampüs Çevresi") else rng.choice(["AILE", "STANDART", "KURUMSAL"])
            code = f"MST-{idx:04d}"
            alias = f"Müşteri #{idx:03d} ({nh_name})"
            c_cur = conn.execute(
                "INSERT INTO customers (code, alias_name, segment) VALUES (?, ?, ?)",
                (code, alias, seg),
            )
            cid = int(c_cur.lastrowid)
            lat = round(rng.uniform(lat_lo, lat_hi), 6)
            lon = round(rng.uniform(lon_lo, lon_hi), 6)
            street = f"{nh_name} Mah. {rng.randint(101, 480)}. Sk. No:{rng.randint(1, 42)} D:{rng.randint(1, 12)}"
            a_cur = conn.execute(
                """
                INSERT INTO addresses (customer_id, neighborhood, street_label, lat, lon, is_default)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (cid, nh_name, street, lat, lon),
            )
            aid = int(a_cur.lastrowid)
            customers_meta.append((cid, aid, nh_name, lat, lon, alias))

        # 5. Demo Kullanıcıları (4 Rol)
        demo_pw = hash_password("demo123")
        demo_users = [
            ("musteri1", demo_pw, "Müşteri #001 (Demo Müşteri)", "CUSTOMER", 1, None),
            ("musteri2", demo_pw, "Müşteri #002 (Demo Müşteri)", "CUSTOMER", 2, None),
            ("planlayici", demo_pw, "Sevk Planlayıcı (Dispeçer)", "DISPATCHER", None, None),
            ("surucu1", demo_pw, "Sürücü-01 (48 MM 101)", "DRIVER", None, 1),
            ("surucu2", demo_pw, "Sürücü-02 (48 MM 102)", "DRIVER", None, 2),
            ("yonetici", demo_pw, "Volkan DENİZ (Yönetici)", "MANAGER", None, None),
        ]
        conn.executemany(
            """
            INSERT INTO users (username, password_hash, full_name, role, linked_customer_id, linked_driver_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            demo_users,
        )

        # 6. 29 Gün x 5 Slot = 145 Slot (28 geçmiş gün + bugün)
        start_day = base_today - datetime.timedelta(days=28)
        slot_lookup: Dict[Tuple[str, str], int] = {}
        for day_offset in range(29):
            d_str = (start_day + datetime.timedelta(days=day_offset)).isoformat()
            for slabel, wlabel, smin, emin, cap, padj, _w in SLOTS_SPEC:
                cur = conn.execute(
                    """
                    INSERT INTO time_slots (
                        slot_date, slot_label, wave_label, start_min, end_min,
                        capacity, reserved_count, price_adjustment_tl, is_closed
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 0, ?, 0)
                    """,
                    (d_str, slabel, wlabel, smin, emin, cap, padj),
                )
                slot_lookup[(d_str, slabel)] = int(cur.lastrowid)

        # 7. 4 Haftalık Geçmiş Siparişler (3.600+ sipariş) + Bugün 48 canlı sipariş
        order_seq = 1
        slot_counts: Dict[int, int] = {}
        orders_by_day_wave: Dict[Tuple[str, str], List[StopInput]] = {}

        slot_weights = [s[6] for s in SLOTS_SPEC]
        for day_offset in range(29):
            curr_date = start_day + datetime.timedelta(days=day_offset)
            d_str = curr_date.isoformat()
            is_today = curr_date == base_today
            if is_today:
                daily_total = 48
            else:
                # Cuma-Cumartesi yoğun günler 165-180 sipariş, hafta içi 120-145 sipariş
                if curr_date.weekday() in (4, 5):
                    daily_total = rng.randint(162, 180)
                else:
                    daily_total = rng.randint(120, 145)

            for _ in range(daily_total):
                # Slot seçimi (kapasitesi dolan slotta bir önceki/sonraki slota taşma)
                chosen_idx = rng.choices(range(len(SLOTS_SPEC)), weights=slot_weights, k=1)[0]
                if is_today and chosen_idx == 4:
                    # Bugün akşam slotu da canlı dolsun ama birkaç boşluk kalsın
                    chosen_idx = rng.choices([0, 1, 2, 3, 4], weights=[0.14, 0.22, 0.20, 0.20, 0.24], k=1)[0]

                picked_slot_spec = None
                picked_slot_id = None
                for shift in (0, -1, 1, -2, 2):
                    idx_try = chosen_idx + shift
                    if 0 <= idx_try < len(SLOTS_SPEC):
                        sp = SLOTS_SPEC[idx_try]
                        sid = slot_lookup[(d_str, sp[0])]
                        cap = sp[4]
                        if slot_counts.get(sid, 0) < cap:
                            picked_slot_spec = sp
                            picked_slot_id = sid
                            break
                if picked_slot_spec is None or picked_slot_id is None:
                    continue

                slot_counts[picked_slot_id] = slot_counts.get(picked_slot_id, 0) + 1
                cid, aid, nh_name, lat, lon, alias = rng.choice(customers_meta)

                # 2 ile 5 arası ürün satırı
                line_cnt = rng.randint(2, 4)
                chosen_prods = rng.sample(products, k=line_cnt)
                tot_boxes = 0.0
                tot_weight = 0.0
                tot_amount = 0.0
                req_cold = 0
                lines_to_insert = []
                for p in chosen_prods:
                    qty = rng.randint(1, 2)
                    lb = round(float(p["box_volume"]) * qty, 3)
                    lw = round(float(p["weight_kg"]) * qty, 3)
                    tot_boxes += lb
                    tot_weight += lw
                    tot_amount += float(p["unit_price"]) * qty
                    if int(p["requires_cold"]) == 1:
                        req_cold = 1
                    lines_to_insert.append((int(p["id"]), qty, lb, lw))

                order_no = f"KR-{d_str.replace('-', '')}-{order_seq:05d}"
                order_seq += 1
                init_status = "PENDING" if is_today else "PLANNED"
                o_cur = conn.execute(
                    """
                    INSERT INTO orders (
                        order_no, customer_id, address_id, time_slot_id, order_date,
                        total_boxes, total_weight_kg, basket_amount_tl, slot_fee_tl,
                        requires_cold, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_no,
                        cid,
                        aid,
                        picked_slot_id,
                        d_str,
                        round(tot_boxes, 3),
                        round(tot_weight, 3),
                        round(tot_amount, 2),
                        picked_slot_spec[5],
                        req_cold,
                        init_status,
                        f"{d_str} 08:{rng.randint(10, 59):02d}:00",
                    ),
                )
                oid = int(o_cur.lastrowid)
                conn.executemany(
                    """
                    INSERT INTO order_lines (order_id, product_id, quantity, line_boxes, line_weight_kg)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [(oid, pid, q, lb, lw) for pid, q, lb, lw in lines_to_insert],
                )
                orders_by_day_wave.setdefault((d_str, picked_slot_spec[1]), []).append(
                    StopInput(
                        order_id=oid,
                        order_no=order_no,
                        node_index=0,
                        lat=lat,
                        lon=lon,
                        neighborhood=nh_name,
                        customer_label=alias,
                        boxes=round(tot_boxes, 3),
                        weight_kg=round(tot_weight, 3),
                        slot_start_min=picked_slot_spec[2],
                        slot_end_min=picked_slot_spec[3],
                        slot_label=picked_slot_spec[0],
                    )
                )

        # Slot reserved_count değerlerini güncelle
        for sid, cnt in slot_counts.items():
            conn.execute("UPDATE time_slots SET reserved_count = ? WHERE id = ?", (cnt, sid))

        # 8. Araçları yükle ve son 20 gün + bugün için gerçek CW+2opt rotaları ve teslimat olayları üret
        veh_rows = conn.execute(
            """
            SELECT v.*, COALESCE(d.id, 1) AS drv_id, COALESCE(d.alias_name, 'Sürücü-01') AS drv_name,
                   COALESCE(d.hourly_wage, 185.0) AS drv_wage
            FROM vehicles v
            LEFT JOIN drivers d ON d.assigned_vehicle_id = v.id
            ORDER BY v.id ASC
            """
        ).fetchall()
        vehicles = [
            VehicleInput(
                vehicle_id=int(v["id"]),
                plate_code=v["plate_code"],
                capacity_boxes=float(v["capacity_boxes"]),
                capacity_weight_kg=float(v["capacity_weight_kg"]),
                cost_per_km=float(v["cost_per_km"]),
                daily_fixed_cost=float(v["daily_fixed_cost"]),
                driver_id=int(v["drv_id"]),
                driver_name=v["drv_name"],
                driver_hourly_wage=float(v["drv_wage"]),
            )
            for v in veh_rows
        ]

        detour = params["detour_factor"]
        delivery_event_count = 0
        today_str = base_today.isoformat()

        # Son 20 geçmiş gün (yaklaşık 2.600+ sipariş -> 2.600+ teslimat olayı) + bugün
        all_days = sorted({d for d, _ in orders_by_day_wave.keys()})
        route_days = all_days[-21:]  # 20 geçmiş gün + bugün

        for d_str in route_days:
            is_today = d_str == today_str
            for wave_label in ("SABAH", "OGLE", "AKSAM"):
                raw_stops = orders_by_day_wave.get((d_str, wave_label), [])
                if not raw_stops:
                    continue
                nodes = [depot_node]
                indexed: List[StopInput] = []
                for idx, st in enumerate(raw_stops, start=1):
                    nodes.append(GeoNode(f"ADDR_{st.order_id}", st.order_no, st.lat, st.lon, st.neighborhood))
                    indexed.append(
                        StopInput(
                            order_id=st.order_id,
                            order_no=st.order_no,
                            node_index=idx,
                            lat=st.lat,
                            lon=st.lon,
                            neighborhood=st.neighborhood,
                            customer_label=st.customer_label,
                            boxes=st.boxes,
                            weight_kg=st.weight_kg,
                            slot_start_min=st.slot_start_min,
                            slot_end_min=st.slot_end_min,
                            slot_label=st.slot_label,
                        )
                    )
                speed = speed_for_wave(wave_label, params)
                d_mat, t_mat = build_distance_and_time_matrices(nodes, detour_factor=detour, speed_kmh=speed)

                if is_today:
                    # Bugün için distance_matrix tablosunu kalıcı olarak doldur ve 3 yöntemi de kaydet
                    persist_distance_matrix(conn, nodes, d_mat, t_mat)
                    sol_nn = solve_nearest_neighbour(indexed, vehicles, d_mat, t_mat, params)
                    sol_cw = solve_clarke_wright(indexed, vehicles, d_mat, t_mat, params)
                    sol_2opt = solve_clarke_wright_2opt(indexed, vehicles, d_mat, t_mat, params)
                    persist_solution(conn, d_str, wave_label, sol_nn, params, is_approved=0)
                    persist_solution(conn, d_str, wave_label, sol_cw, params, is_approved=0)
                    plan_id = persist_solution(conn, d_str, wave_label, sol_2opt, params, is_approved=1)
                    # Bugünkü sabah siparişlerinin yarısını teslim edilmiş, kalanını yolda/planlı yap
                    stop_rows = conn.execute(
                        """
                        SELECT rs.id AS rs_id, rs.order_id, rs.planned_arrival_min, rs.slot_start_min,
                               rs.slot_end_min, r.driver_id, rs.stop_sequence
                        FROM route_stops rs
                        JOIN routes r ON r.id = rs.route_id
                        WHERE r.route_plan_id = ?
                        ORDER BY r.id ASC, rs.stop_sequence ASC
                        """,
                        (plan_id,),
                    ).fetchall()
                    for idx_sr, sr in enumerate(stop_rows):
                        if wave_label == "SABAH" and idx_sr < len(stop_rows) // 2:
                            act_arr = max(float(sr["slot_start_min"]), float(sr["planned_arrival_min"]) + rng.uniform(-3.0, 5.0))
                            conn.execute(
                                """
                                INSERT INTO delivery_events (
                                    order_id, route_stop_id, driver_id, attempt_number,
                                    event_timestamp, actual_arrival_min, outcome, missing_items_count
                                )
                                VALUES (?, ?, ?, 1, ?, ?, 'DELIVERED', 0)
                                """,
                                (sr["order_id"], sr["rs_id"], sr["driver_id"], f"{d_str} 11:30:00", round(act_arr, 2)),
                            )
                            conn.execute("UPDATE orders SET status = 'DELIVERED' WHERE id = ?", (sr["order_id"],))
                            delivery_event_count += 1
                        else:
                            st_val = "IN_TRANSIT" if wave_label == "SABAH" else "PLANNED"
                            conn.execute("UPDATE orders SET status = ? WHERE id = ?", (st_val, sr["order_id"]))
                else:
                    # Geçmiş gün: onaylı CW+2opt planı kaydet ve gerçekçi teslimat olayları üret
                    sol_2opt = solve_clarke_wright_2opt(indexed, vehicles, d_mat, t_mat, params)
                    plan_id = persist_solution(conn, d_str, wave_label, sol_2opt, params, is_approved=1)
                    stop_rows = conn.execute(
                        """
                        SELECT rs.id AS rs_id, rs.order_id, rs.planned_arrival_min,
                               rs.slot_start_min, rs.slot_end_min, r.driver_id
                        FROM route_stops rs
                        JOIN routes r ON r.id = rs.route_id
                        WHERE r.route_plan_id = ?
                        """,
                        (plan_id,),
                    ).fetchall()
                    events_batch = []
                    status_batch = []
                    for sr in stop_rows:
                        roll = rng.random()
                        if roll < 0.06:
                            outcome = "FAILED"
                            missing = 0
                            reason = _weighted_choice(rng, FAILURE_REASONS_WEIGHTED)
                        elif roll < 0.10:
                            outcome = "PARTIAL"
                            missing = rng.randint(1, 2)
                            reason = None
                        else:
                            outcome = "DELIVERED"
                            missing = 0
                            reason = None

                        # Akşam slotunda trafik nedeniyle daha yüksek pozitif sapma/gecikme
                        if wave_label == "AKSAM":
                            drift = rng.gauss(6.5, 9.5)
                        else:
                            drift = rng.gauss(1.5, 5.0)
                        act_arr = max(float(sr["slot_start_min"]), float(sr["planned_arrival_min"]) + drift)
                        events_batch.append(
                            (
                                sr["order_id"],
                                sr["rs_id"],
                                sr["driver_id"],
                                1,
                                f"{d_str} 19:00:00",
                                round(act_arr, 2),
                                outcome,
                                missing,
                                reason,
                            )
                        )
                        status_batch.append((outcome, sr["order_id"]))
                    conn.executemany(
                        """
                        INSERT INTO delivery_events (
                            order_id, route_stop_id, driver_id, attempt_number,
                            event_timestamp, actual_arrival_min, outcome,
                            missing_items_count, failure_reason
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        events_batch,
                    )
                    conn.executemany("UPDATE orders SET status = ? WHERE id = ?", status_batch)
                    delivery_event_count += len(events_batch)

        conn.commit()

        # 9. Şema dökümü ve örnek CSV özet dosyasını kaydet
        dump_path = db_path.parent / "schema_dump.sql"
        dump_path.write_text(SCHEMA_PATH.read_text(encoding="utf-8"), encoding="utf-8")

        csv_out = db_path.parent / "sample_orders_summary.csv"
        sample_rows = conn.execute(
            """
            SELECT o.order_no, o.order_date, ts.slot_label, ts.wave_label,
                   c.code AS customer_code, a.neighborhood, a.lat, a.lon,
                   o.total_boxes, o.total_weight_kg, o.basket_amount_tl, o.status
            FROM orders o
            JOIN time_slots ts ON ts.id = o.time_slot_id
            JOIN customers c ON c.id = o.customer_id
            JOIN addresses a ON a.id = o.address_id
            ORDER BY o.order_date DESC, o.id DESC
            LIMIT 500
            """
        ).fetchall()
        with csv_out.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(sample_rows[0].keys())
            for r in sample_rows:
                writer.writerow(list(r))

        stats = {
            "depots": int(conn.execute("SELECT COUNT(*) FROM depots").fetchone()[0]),
            "vehicles": int(conn.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]),
            "drivers": int(conn.execute("SELECT COUNT(*) FROM drivers").fetchone()[0]),
            "addresses": int(conn.execute("SELECT COUNT(*) FROM addresses").fetchone()[0]),
            "time_slots": int(conn.execute("SELECT COUNT(*) FROM time_slots").fetchone()[0]),
            "orders": int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]),
            "delivery_events": int(conn.execute("SELECT COUNT(*) FROM delivery_events").fetchone()[0]),
            "route_plans": int(conn.execute("SELECT COUNT(*) FROM route_plans").fetchone()[0]),
        }
        return stats
    finally:
        conn.close()


if __name__ == "__main__":
    summary = generate_seed_database()
    print("SEED_OK:", json.dumps(summary, ensure_ascii=False))
