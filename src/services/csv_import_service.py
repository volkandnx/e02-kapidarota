"""[Savunma] Yeni CSV Veri Seti Yükleme ve Canlı Rotalama Servisi.

Savunma sınavında (Bölüm 3, Adım 2) öğretim elemanının vereceği küçük CSV veri
setini (ör. 5 ürün, 8 sipariş, 6 durak) okuyarak mesafe matrisini kurar ve
NN, Clarke-Wright, CW + 2-opt (ve isteğe bağlı OR-Tools) çözümlerini anında çalıştırır.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from typing import Dict, List, Optional

from src.data.db import load_parameters
from src.services.distance_service import GeoNode, build_distance_and_time_matrices
from src.services.ortools_service import ORTOOLS_AVAILABLE, solve_with_ortools
from src.services.vrp_service import (
    StopInput,
    VehicleInput,
    minutes_to_hhmm,
    solve_clarke_wright,
    solve_clarke_wright_2opt,
    solve_nearest_neighbour,
)


def _parse_hhmm(val: str, default_min: int) -> int:
    val = (val or "").strip()
    if not val:
        return default_min
    if val.isdigit():
        return int(val)
    if ":" in val:
        parts = val.split(":")
        return int(parts[0]) * 60 + int(parts[1])
    return default_min


def _pick_col(row: Dict[str, str], aliases: List[str], default: str = "") -> str:
    lower_map = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k is not None}
    for alias in aliases:
        if alias in lower_map and lower_map[alias] != "":
            return lower_map[alias]
    return default


def parse_and_solve_csv(
    csv_text: str,
    conn: sqlite3.Connection,
    include_ortools: bool = True,
    override_params: Optional[Dict[str, float]] = None,
) -> Dict[str, object]:
    """CSV metnini okur (esnek Türkçe/İngilizce sütun adlarını destekler) ve tüm VRP yöntemlerini çözer."""
    params = load_parameters(conn)
    if override_params:
        params.update(override_params)

    detour = float(params.get("detour_factor", 1.35))
    speed = float(params.get("speed_default_kmh", 30.0))

    # Ayırıcıyı otomatik algıla (; veya ,)
    sample = csv_text[:1024]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(csv_text.strip()), delimiter=delimiter)

    depot_row = conn.execute("SELECT * FROM depots ORDER BY id ASC LIMIT 1").fetchone()
    depot_node = GeoNode(
        node_key="DEPOT_0",
        label=depot_row["name"] if depot_row else "Menteşe Merkez Depo",
        lat=float(depot_row["lat"]) if depot_row else 37.2153,
        lon=float(depot_row["lon"]) if depot_row else 28.3636,
        neighborhood="Orhaniye",
    )

    nodes: List[GeoNode] = [depot_node]
    stops: List[StopInput] = []

    for idx, row in enumerate(reader, start=1):
        stop_id = _pick_col(row, ["order_no", "siparis_no", "durak", "id", "kod"], f"CSV-{idx:02d}")
        if stop_id.upper() in ("D0", "DEPO", "DEPOT", "0"):
            depot_node = GeoNode(
                node_key="DEPOT_0",
                label=_pick_col(row, ["customer", "musteri", "ad", "mahalle"], "Depo"),
                lat=float(_pick_col(row, ["lat", "enlem"], str(depot_node.lat)).replace(",", ".")),
                lon=float(_pick_col(row, ["lon", "lng", "boylam"], str(depot_node.lon)).replace(",", ".")),
                neighborhood=_pick_col(row, ["neighborhood", "mahalle"], "Merkez"),
            )
            nodes[0] = depot_node
            continue

        lat = float(_pick_col(row, ["lat", "enlem"], "37.2100").replace(",", "."))
        lon = float(_pick_col(row, ["lon", "lng", "boylam"], "28.3650").replace(",", "."))
        boxes = float(_pick_col(row, ["boxes", "koli", "hacim", "total_boxes"], "4").replace(",", "."))
        weight = float(_pick_col(row, ["weight_kg", "agirlik", "weight", "total_weight_kg"], "20").replace(",", "."))
        neighborhood = _pick_col(row, ["neighborhood", "mahalle"], "Menteşe")
        customer = _pick_col(row, ["customer", "musteri", "musteri_adi"], f"Müşteri {stop_id}")

        slot_str = _pick_col(row, ["slot", "slot_label", "zaman_dilimi"], "")
        if "-" in slot_str and ":" in slot_str:
            p1, p2 = slot_str.split("-", 1)
            s_start = _parse_hhmm(p1, 600)
            s_end = _parse_hhmm(p2, 720)
        else:
            s_start = _parse_hhmm(_pick_col(row, ["slot_start", "slot_baslangic", "start_min"], "10:00"), 600)
            s_end = _parse_hhmm(_pick_col(row, ["slot_end", "slot_bitis", "end_min"], "12:00"), 720)
            slot_str = f"{minutes_to_hhmm(s_start)}-{minutes_to_hhmm(s_end)}"

        node_idx = len(nodes)
        nodes.append(GeoNode(node_key=f"CSV_{node_idx}", label=stop_id, lat=lat, lon=lon, neighborhood=neighborhood))
        stops.append(
            StopInput(
                order_id=idx,
                order_no=stop_id,
                node_index=node_idx,
                lat=lat,
                lon=lon,
                neighborhood=neighborhood,
                customer_label=customer,
                boxes=boxes,
                weight_kg=weight,
                slot_start_min=s_start,
                slot_end_min=s_end,
                slot_label=slot_str,
            )
        )

    if not stops:
        raise ValueError("CSV dosyasında geçerli sipariş/durak satırı bulunamadı.")

    veh_rows = conn.execute(
        """
        SELECT v.*, COALESCE(d.id, 1) AS drv_id, COALESCE(d.alias_name, 'Sürücü-01') AS drv_name,
               COALESCE(d.hourly_wage, 180.0) AS drv_wage
        FROM vehicles v
        LEFT JOIN drivers d ON d.assigned_vehicle_id = v.id AND d.is_active = 1
        WHERE v.is_active = 1
        ORDER BY v.capacity_boxes DESC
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

    d_mat, t_mat = build_distance_and_time_matrices(nodes, detour_factor=detour, speed_kmh=speed)

    sol_nn = solve_nearest_neighbour(stops, vehicles, d_mat, t_mat, params)
    sol_cw = solve_clarke_wright(stops, vehicles, d_mat, t_mat, params)
    sol_2opt = solve_clarke_wright_2opt(stops, vehicles, d_mat, t_mat, params)
    solutions = [sol_nn, sol_cw, sol_2opt]

    if include_ortools and ORTOOLS_AVAILABLE:
        solutions.append(solve_with_ortools(stops, vehicles, d_mat, t_mat, params))

    def _serialize_sol(sol):
        return {
            "algorithm": sol.algorithm,
            "total_orders": sol.total_orders,
            "vehicles_used": sol.vehicles_used,
            "total_km": sol.total_km,
            "total_duration_min": sol.total_duration_min,
            "total_cost_tl": sol.total_cost_tl,
            "cost_per_order_tl": sol.cost_per_order_tl,
            "avg_utilization_pct": round(sol.avg_utilization * 100.0, 2),
            "tw_violations": sol.tw_violations,
            "solve_time_ms": sol.solve_time_ms,
            "blocked_2opt_swaps": sol.blocked_2opt_swaps,
            "accepted_2opt_swaps": sol.accepted_2opt_swaps,
            "routes": [
                {
                    "route_index": r.route_index,
                    "vehicle_plate": r.vehicle.plate_code,
                    "driver_name": r.vehicle.driver_name,
                    "total_boxes": r.total_boxes,
                    "total_weight_kg": r.total_weight_kg,
                    "utilization_pct": round(r.utilization * 100.0, 1),
                    "total_km": r.total_km,
                    "total_duration_min": r.total_duration_min,
                    "total_cost_tl": r.total_cost_tl,
                    "tw_violations": r.tw_violations,
                    "stops": [
                        {
                            "seq": st.stop_sequence,
                            "order_no": st.order_no,
                            "customer_label": st.customer_label,
                            "neighborhood": st.neighborhood,
                            "lat": st.lat,
                            "lon": st.lon,
                            "boxes": st.boxes,
                            "weight_kg": st.weight_kg,
                            "slot_label": st.slot_label,
                            "planned_arrival_hhmm": minutes_to_hhmm(st.planned_arrival_min),
                            "tw_feasible": st.tw_feasible,
                        }
                        for st in r.stops
                    ],
                }
                for r in sol.routes
            ],
            "savings_table": sol.savings_table[:15],
            "rejected_merges": [
                {
                    "stop_i": rm.stop_i_order_no,
                    "stop_j": rm.stop_j_order_no,
                    "saving_km": rm.saving_km,
                    "reason": rm.reason,
                }
                for rm in sol.rejected_merges[:15]
            ],
        }

    return {
        "depot": {
            "label": depot_node.label,
            "lat": depot_node.lat,
            "lon": depot_node.lon,
        },
        "stop_count": len(stops),
        "detour_factor": detour,
        "speed_kmh": speed,
        "node_labels": [n.label for n in nodes],
        "distance_matrix_km": [[round(v, 3) for v in row] for row in d_mat],
        "solutions": [_serialize_sol(s) for s in solutions],
    }
