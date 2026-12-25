"""[Ortak] 4 Haftalık Veri Üzerinde Filo Büyüklüğü (4-8 Araç) ve Akşam Slotu Ek Ücret Senaryo Analizi."""

from __future__ import annotations

import random
import sqlite3
from typing import Dict, List, Optional, Tuple

from src.data.db import load_parameters
from src.services.distance_service import GeoNode, build_distance_and_time_matrices, speed_for_wave
from src.services.vrp_service import StopInput, VehicleInput, solve_clarke_wright_2opt


def _build_scaled_fleet(base_vehicles: List[VehicleInput], target_size: int) -> List[VehicleInput]:
    """Temel 6 araçlık filoyu 4, 5, 6, 7 veya 8 araçlık hedef büyüklüğe gerçekçi biçimde ölçekler."""
    ordered = sorted(base_vehicles, key=lambda v: (v.capacity_boxes, v.vehicle_id), reverse=True)
    if target_size <= len(ordered):
        return ordered[:target_size]
    fleet = list(ordered)
    idx = 0
    while len(fleet) < target_size:
        tpl = ordered[idx % len(ordered)]
        new_id = 1000 + len(fleet) + 1
        fleet.append(
            VehicleInput(
                vehicle_id=new_id,
                plate_code=f"48 MM {200 + len(fleet)}",
                capacity_boxes=tpl.capacity_boxes,
                capacity_weight_kg=tpl.capacity_weight_kg,
                cost_per_km=tpl.cost_per_km,
                daily_fixed_cost=tpl.daily_fixed_cost,
                driver_id=tpl.driver_id,
                driver_name=f"Ek-Sürücü-{len(fleet)}",
                driver_hourly_wage=tpl.driver_hourly_wage,
            )
        )
        idx += 1
    return fleet


def _load_historical_waves(
    conn: sqlite3.Connection,
    lookback_days: int = 28,
) -> Tuple[GeoNode, List[VehicleInput], Dict[Tuple[str, str], List[StopInput]]]:
    """Geçmiş 4 haftanın siparişlerini (tarih, dalga) bazında bellek içine yükler."""
    depot_row = conn.execute("SELECT * FROM depots ORDER BY id ASC LIMIT 1").fetchone()
    depot = GeoNode(
        node_key=f"DEPOT_{depot_row['id']}",
        label=depot_row["name"],
        lat=float(depot_row["lat"]),
        lon=float(depot_row["lon"]),
        neighborhood=depot_row["neighborhood"],
    )

    veh_rows = conn.execute(
        """
        SELECT v.*, COALESCE(d.id, 1) AS drv_id, COALESCE(d.alias_name, 'Sürücü-01') AS drv_name,
               COALESCE(d.hourly_wage, 180.0) AS drv_wage
        FROM vehicles v
        LEFT JOIN drivers d ON d.assigned_vehicle_id = v.id AND d.is_active = 1
        WHERE v.is_active = 1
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

    max_date = conn.execute("SELECT MAX(order_date) FROM orders").fetchone()[0]
    if not max_date:
        return depot, vehicles, {}
    order_rows = conn.execute(
        """
        SELECT o.id, o.order_no, o.order_date, o.total_boxes, o.total_weight_kg,
               ts.wave_label, ts.slot_label, ts.start_min, ts.end_min,
               a.lat, a.lon, a.neighborhood, c.alias_name
        FROM orders o
        JOIN time_slots ts ON ts.id = o.time_slot_id
        JOIN addresses a ON a.id = o.address_id
        JOIN customers c ON c.id = o.customer_id
        WHERE o.order_date < ?
          AND o.order_date >= date(?, ?)
        ORDER BY o.order_date ASC, ts.start_min ASC, o.id ASC
        """,
        (max_date, max_date, f"-{lookback_days} days"),
    ).fetchall()
    # Eğer yalnızca bugünün siparişleri varsa (Boş Mod'da yeni eklendiyse) bugünü de dahil et
    if not order_rows:
        order_rows = conn.execute(
            """
            SELECT o.id, o.order_no, o.order_date, o.total_boxes, o.total_weight_kg,
                   ts.wave_label, ts.slot_label, ts.start_min, ts.end_min,
                   a.lat, a.lon, a.neighborhood, c.alias_name
            FROM orders o
            JOIN time_slots ts ON ts.id = o.time_slot_id
            JOIN addresses a ON a.id = o.address_id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.order_date = ?
            ORDER BY ts.start_min ASC, o.id ASC
            """,
            (max_date,),
        ).fetchall()

    waves: Dict[Tuple[str, str], List[StopInput]] = {}
    for r in order_rows:
        key = (r["order_date"], r["wave_label"])
        waves.setdefault(key, []).append(
            StopInput(
                order_id=int(r["id"]),
                order_no=r["order_no"],
                node_index=0,  # Dalga içinde 1..N atanacak
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                neighborhood=r["neighborhood"],
                customer_label=r["alias_name"],
                boxes=float(r["total_boxes"]),
                weight_kg=float(r["total_weight_kg"]),
                slot_start_min=int(r["start_min"]),
                slot_end_min=int(r["end_min"]),
                slot_label=r["slot_label"],
            )
        )
    return depot, vehicles, waves


def _simulate_waves(
    depot: GeoNode,
    fleet: List[VehicleInput],
    waves: Dict[Tuple[str, str], List[StopInput]],
    params: Dict[str, float],
    detour_factor: float,
) -> Dict[str, float]:
    """Verilen filo ve dalga siparişleri üzerinde 28 gün boyunca CW + 2-opt çalıştırır."""
    total_orders = 0
    total_km = 0.0
    total_cost = 0.0
    total_violations = 0
    util_sum = 0.0
    route_cnt = 0

    # Günlük sabit maliyet aracın gün içinde yalnızca bir kez kullanılmasıyla yansır;
    # dalga başına 1/3 sabit maliyet payı kullanarak 3 dalganın toplamı = 1 günlük sabit maliyet olur.
    wave_fleet = [
        VehicleInput(
            vehicle_id=v.vehicle_id,
            plate_code=v.plate_code,
            capacity_boxes=v.capacity_boxes,
            capacity_weight_kg=v.capacity_weight_kg,
            cost_per_km=v.cost_per_km,
            daily_fixed_cost=round(v.daily_fixed_cost / 3.0, 2),
            driver_id=v.driver_id,
            driver_name=v.driver_name,
            driver_hourly_wage=v.driver_hourly_wage,
        )
        for v in fleet
    ]

    for (_day, wave_label), raw_stops in waves.items():
        if not raw_stops:
            continue
        nodes = [depot]
        indexed_stops: List[StopInput] = []
        for idx, s in enumerate(raw_stops, start=1):
            nodes.append(
                GeoNode(
                    node_key=f"S_{s.order_id}",
                    label=s.order_no,
                    lat=s.lat,
                    lon=s.lon,
                    neighborhood=s.neighborhood,
                )
            )
            indexed_stops.append(
                StopInput(
                    order_id=s.order_id,
                    order_no=s.order_no,
                    node_index=idx,
                    lat=s.lat,
                    lon=s.lon,
                    neighborhood=s.neighborhood,
                    customer_label=s.customer_label,
                    boxes=s.boxes,
                    weight_kg=s.weight_kg,
                    slot_start_min=s.slot_start_min,
                    slot_end_min=s.slot_end_min,
                    slot_label=s.slot_label,
                )
            )

        speed = speed_for_wave(wave_label, params)
        d_mat, t_mat = build_distance_and_time_matrices(nodes, detour_factor=detour_factor, speed_kmh=speed)
        sol = solve_clarke_wright_2opt(indexed_stops, wave_fleet, d_mat, t_mat, params)

        total_orders += sol.total_orders
        total_km += sol.total_km
        total_cost += sol.total_cost_tl
        total_violations += sol.tw_violations
        for r in sol.routes:
            util_sum += r.utilization
            route_cnt += 1

    return {
        "total_orders": total_orders,
        "total_km": round(total_km, 2),
        "total_cost_tl": round(total_cost, 2),
        "cost_per_order_tl": round(total_cost / total_orders, 2) if total_orders > 0 else 0.0,
        "tw_violations": total_violations,
        "avg_utilization_pct": round((util_sum / route_cnt) * 100.0, 2) if route_cnt > 0 else 0.0,
    }


def _apply_evening_shift(
    waves: Dict[Tuple[str, str], List[StopInput]],
    shift_rate: float,
) -> Dict[Tuple[str, str], List[StopInput]]:
    """Akşam slotundaki (18:00-20:00) siparişlerin shift_rate kadarını önceki slota (16:00-18:00) kaydırır."""
    rng = random.Random(2026)
    shifted: Dict[Tuple[str, str], List[StopInput]] = {k: list(v) for k, v in waves.items()}
    days = sorted({d for d, _ in waves.keys()})

    for d in days:
        eve = shifted.get((d, "AKSAM"), [])
        if not eve or shift_rate <= 0:
            continue
        stay_eve: List[StopInput] = []
        moved_to_ogle: List[StopInput] = []
        for s in eve:
            if rng.random() < shift_rate:
                moved_to_ogle.append(
                    StopInput(
                        order_id=s.order_id,
                        order_no=s.order_no,
                        node_index=0,
                        lat=s.lat,
                        lon=s.lon,
                        neighborhood=s.neighborhood,
                        customer_label=s.customer_label,
                        boxes=s.boxes,
                        weight_kg=s.weight_kg,
                        slot_start_min=960,  # 16:00
                        slot_end_min=1080,  # 18:00
                        slot_label="16:00-18:00",
                    )
                )
            else:
                stay_eve.append(s)
        shifted[(d, "AKSAM")] = stay_eve
        shifted.setdefault((d, "OGLE"), []).extend(moved_to_ogle)
    return shifted


def run_scenario_analysis(
    conn: sqlite3.Connection,
    evening_shift_rate: Optional[float] = None,
    evening_surcharge_tl: Optional[float] = None,
    lookback_days: int = 28,
) -> Dict[str, object]:
    """Geçmiş 4 haftalık veri üzerinde (1) 4-8 araç filo analizi ve (2) akşam ek ücret senaryosunu çalıştırır."""
    params = load_parameters(conn)
    detour = float(params.get("detour_factor", 1.35))
    shift_rate = (
        float(evening_shift_rate)
        if evening_shift_rate is not None
        else float(params.get("evening_shift_rate", 0.25))
    )
    surcharge = (
        float(evening_surcharge_tl)
        if evening_surcharge_tl is not None
        else float(params.get("evening_surcharge_tl", 29.90))
    )

    depot, base_vehicles, waves = _load_historical_waves(conn, lookback_days=lookback_days)
    if not waves:
        return {
            "lookback_days": lookback_days,
            "evening_shift_rate": shift_rate,
            "evening_surcharge_tl": surcharge,
            "fleet_scenarios": [],
            "slot_policy_scenarios": [],
            "recommendation": "Henüz sipariş verisi yok (Boş Mod). Senaryo analizi için önce Müşteri ekranından sipariş ekleyin veya üstteki 'Örnek Veri' butonuna basarak 4 haftalık veriyi yükleyin.",
        }

    # 1) Filo Büyüklüğü Senaryoları (4, 5, 6, 7, 8 araç)
    fleet_results: List[Dict[str, object]] = []
    for size in (4, 5, 6, 7, 8):
        fleet = _build_scaled_fleet(base_vehicles, size)
        res = _simulate_waves(depot, fleet, waves, params, detour)
        fleet_results.append(
            {
                "fleet_size": size,
                "label": f"{size} Araçlık Filo" + (" (Mevcut)" if size == 6 else ""),
                **res,
            }
        )

    # 2) Akşam Slotu Ek Ücret Senaryosu (mevcut 6 araçla %0 kayma vs %shift_rate kayma)
    base_6 = next(r for r in fleet_results if r["fleet_size"] == 6)
    shifted_waves = _apply_evening_shift(waves, shift_rate)
    shifted_res = _simulate_waves(depot, _build_scaled_fleet(base_vehicles, 6), shifted_waves, params, detour)

    evening_orders_after = sum(len(v) for (_d, w), v in shifted_waves.items() if w == "AKSAM")
    surcharge_revenue = round(evening_orders_after * surcharge, 2)
    net_cost_after_revenue = round(shifted_res["total_cost_tl"] - surcharge_revenue, 2)

    slot_policy_results = [
        {
            "policy": "Mevcut Politika (Ek Ücret Yok, %0 Kayma)",
            "shift_rate_pct": 0.0,
            "surcharge_tl": 0.0,
            "total_orders": base_6["total_orders"],
            "total_km": base_6["total_km"],
            "total_cost_tl": base_6["total_cost_tl"],
            "cost_per_order_tl": base_6["cost_per_order_tl"],
            "tw_violations": base_6["tw_violations"],
            "avg_utilization_pct": base_6["avg_utilization_pct"],
            "surcharge_revenue_tl": 0.0,
            "net_cost_tl": base_6["total_cost_tl"],
        },
        {
            "policy": f"Akşam Ek Ücret (+{surcharge:.2f} TL, %{round(shift_rate * 100)} Kayma)",
            "shift_rate_pct": round(shift_rate * 100.0, 1),
            "surcharge_tl": surcharge,
            "total_orders": shifted_res["total_orders"],
            "total_km": shifted_res["total_km"],
            "total_cost_tl": shifted_res["total_cost_tl"],
            "cost_per_order_tl": shifted_res["cost_per_order_tl"],
            "tw_violations": shifted_res["tw_violations"],
            "avg_utilization_pct": shifted_res["avg_utilization_pct"],
            "surcharge_revenue_tl": surcharge_revenue,
            "net_cost_tl": net_cost_after_revenue,
        },
    ]

    # En iyi filo önerisi: en düşük ihlal + en düşük sipariş başı maliyet dengesi
    best_fleet = min(fleet_results, key=lambda r: (r["tw_violations"] * 200.0 + r["total_cost_tl"]))
    viol_drop = int(base_6["tw_violations"]) - int(shifted_res["tw_violations"])
    recommendation = (
        f"4 haftalık ({base_6['total_orders']} sipariş) simülasyonda en dengeli filo büyüklüğü "
        f"{best_fleet['fleet_size']} araçtır (sipariş başı {best_fleet['cost_per_order_tl']:.2f} TL, "
        f"{best_fleet['tw_violations']} zaman penceresi ihlali, %{best_fleet['avg_utilization_pct']} ortalama doluluk). "
        f"Akşam 18:00–20:00 slotuna +{surcharge:.2f} TL ek ücret konularak talebin %{round(shift_rate * 100)}'i "
        f"önceki slota kaydırıldığında zaman penceresi ihlalleri {viol_drop} adet azalmakta ve "
        f"{surcharge_revenue:,.2f} TL ek slot geliri oluşmaktadır."
    )

    return {
        "lookback_days": lookback_days,
        "evening_shift_rate": shift_rate,
        "evening_surcharge_tl": surcharge,
        "fleet_scenarios": fleet_results,
        "slot_policy_scenarios": slot_policy_results,
        "recommendation": recommendation,
    }
