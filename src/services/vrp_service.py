"""[Öğrenci B] Kapasiteli ve Zaman Pencereli Araç Rotalama (CVRPTW) Motoru.

Uygulanan sezgisel algoritmalar (tamamen ekip tarafından kodlanmıştır):
1. En Yakın Komşu (Nearest Neighbour - NN)
2. Clarke-Wright Tasarruf Algoritması (CW) -> s_ij = d_0i + d_0j - d_ij
3. 2-opt Rota İyileştirmesi (zaman penceresi ihlalini engelleyen korumalı swap)

Kısıtlar:
- Çift araç kapasitesi: hacim (koli) ve ağırlık (kg); doluluk = max(hacim_oranı, ağırlık_oranı)
- Zaman penceresi: a_k = max(a_{k-1} + servis_süresi + seyahat_süresi, slot_başlangıcı), a_k <= slot_bitişi
- Dağıtım maliyeti: km * km_maliyeti + (süre / 60) * sürücü_saat_ücreti + araç_günlük_sabit_maliyeti
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass
class StopInput:
    order_id: int
    order_no: str
    node_index: int  # 1..N (0 = Depo)
    lat: float
    lon: float
    neighborhood: str
    customer_label: str
    boxes: float
    weight_kg: float
    slot_start_min: int
    slot_end_min: int
    slot_label: str = ""


@dataclass
class VehicleInput:
    vehicle_id: int
    plate_code: str
    capacity_boxes: float
    capacity_weight_kg: float
    cost_per_km: float
    daily_fixed_cost: float
    driver_id: int = 1
    driver_name: str = "Sürücü-01"
    driver_hourly_wage: float = 180.0


@dataclass
class EvaluatedStop:
    order_id: int
    order_no: str
    node_index: int
    stop_sequence: int
    customer_label: str
    neighborhood: str
    lat: float
    lon: float
    boxes: float
    weight_kg: float
    slot_label: str
    slot_start_min: int
    slot_end_min: int
    distance_from_prev_km: float
    travel_from_prev_min: float
    planned_arrival_min: float
    service_min: float
    planned_departure_min: float
    tw_feasible: bool
    late_minutes: float


@dataclass
class EvaluatedRoute:
    route_index: int
    vehicle: VehicleInput
    stops: List[EvaluatedStop]
    total_boxes: float
    total_weight_kg: float
    volume_utilization: float
    weight_utilization: float
    utilization: float
    total_km: float
    total_duration_min: float
    total_cost_tl: float
    capacity_feasible: bool
    tw_violations: int
    departure_min: float
    return_min: float
    trip_number: int = 1


@dataclass
class RejectedMerge:
    stop_i_order_no: str
    stop_j_order_no: str
    saving_km: float
    reason: str  # 'TIME_WINDOW' veya 'CAPACITY'


@dataclass
class VRPSolution:
    algorithm: str
    routes: List[EvaluatedRoute]
    unassigned_orders: List[StopInput] = field(default_factory=list)
    total_orders: int = 0
    vehicles_used: int = 0
    total_km: float = 0.0
    total_duration_min: float = 0.0
    total_cost_tl: float = 0.0
    cost_per_order_tl: float = 0.0
    avg_utilization: float = 0.0
    tw_violations: int = 0
    solve_time_ms: float = 0.0
    savings_table: List[Dict[str, object]] = field(default_factory=list)
    rejected_merges: List[RejectedMerge] = field(default_factory=list)
    blocked_2opt_swaps: int = 0
    accepted_2opt_swaps: int = 0


def minutes_to_hhmm(minutes: float) -> str:
    """Gece yarısından itibaren dakikayı SS:DD biçimine çevirir."""
    total_min = int(round(minutes))
    hours = (total_min // 60) % 24
    mins = total_min % 60
    return f"{hours:02d}:{mins:02d}"


def service_time_minutes(boxes: float, params: Dict[str, float]) -> float:
    """Servis süresi = sabit (ör. 4 dk) + koli başına ek süre (ör. 0.5 dk)."""
    base_min = float(params.get("service_base_min", 4.0))
    per_box = float(params.get("service_per_box_min", 0.5))
    return base_min + max(0.0, boxes) * per_box


def evaluate_route_schedule(
    stop_list: Sequence[StopInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    vehicle: VehicleInput,
    wave_start_min: float,
    params: Dict[str, float],
    route_index: int = 1,
    trip_number: int = 1,
    include_fixed_cost: bool = True,
) -> EvaluatedRoute:
    """Bir rotanın mesafe, zaman penceresi varışları, doluluk oranı ve maliyetini hesaplar."""
    total_boxes = sum(s.boxes for s in stop_list)
    total_weight = sum(s.weight_kg for s in stop_list)

    vol_util = total_boxes / vehicle.capacity_boxes if vehicle.capacity_boxes > 0 else 0.0
    wgt_util = total_weight / vehicle.capacity_weight_kg if vehicle.capacity_weight_kg > 0 else 0.0
    utilization = max(vol_util, wgt_util)
    cap_ok = (total_boxes <= vehicle.capacity_boxes + 1e-9) and (
        total_weight <= vehicle.capacity_weight_kg + 1e-9
    )

    evaluated_stops: List[EvaluatedStop] = []
    prev_node = 0  # 0 = Depo
    prev_dep_min = float(wave_start_min)
    total_km = 0.0
    tw_violations = 0
    total_late_min = 0.0

    for seq_idx, stop in enumerate(stop_list, start=1):
        d_km = float(dist_mat[prev_node][stop.node_index])
        t_min = float(time_mat[prev_node][stop.node_index])
        raw_arrival = prev_dep_min + t_min
        # Zaman penceresi formülü: a_k = max(a_{k-1} + servis + seyahat, slot_başlangıcı)
        arrival_min = max(raw_arrival, float(stop.slot_start_min))
        srv_min = service_time_minutes(stop.boxes, params)
        dep_min = arrival_min + srv_min

        late_min = max(0.0, arrival_min - float(stop.slot_end_min))
        tw_ok = arrival_min <= float(stop.slot_end_min) + 1e-6
        if not tw_ok:
            tw_violations += 1
            total_late_min += late_min

        total_km += d_km
        evaluated_stops.append(
            EvaluatedStop(
                order_id=stop.order_id,
                order_no=stop.order_no,
                node_index=stop.node_index,
                stop_sequence=seq_idx,
                customer_label=stop.customer_label,
                neighborhood=stop.neighborhood,
                lat=stop.lat,
                lon=stop.lon,
                boxes=stop.boxes,
                weight_kg=stop.weight_kg,
                slot_label=stop.slot_label,
                slot_start_min=stop.slot_start_min,
                slot_end_min=stop.slot_end_min,
                distance_from_prev_km=round(d_km, 4),
                travel_from_prev_min=round(t_min, 2),
                planned_arrival_min=round(arrival_min, 2),
                service_min=round(srv_min, 2),
                planned_departure_min=round(dep_min, 2),
                tw_feasible=tw_ok,
                late_minutes=round(late_min, 2),
            )
        )
        prev_node = stop.node_index
        prev_dep_min = dep_min

    # Depoya dönüş
    if stop_list:
        ret_km = float(dist_mat[prev_node][0])
        ret_min_travel = float(time_mat[prev_node][0])
        total_km += ret_km
        return_min = prev_dep_min + ret_min_travel
    else:
        return_min = float(wave_start_min)

    duration_min = max(0.0, return_min - float(wave_start_min))
    fixed_cost = vehicle.daily_fixed_cost if (include_fixed_cost and stop_list) else 0.0
    late_penalty = total_late_min * float(params.get("late_penalty_per_min_tl", 5.0))
    route_cost = (
        total_km * vehicle.cost_per_km
        + (duration_min / 60.0) * vehicle.driver_hourly_wage
        + fixed_cost
        + late_penalty
    )

    return EvaluatedRoute(
        route_index=route_index,
        vehicle=vehicle,
        stops=evaluated_stops,
        total_boxes=round(total_boxes, 3),
        total_weight_kg=round(total_weight, 3),
        volume_utilization=round(vol_util, 4),
        weight_utilization=round(wgt_util, 4),
        utilization=round(utilization, 4),
        total_km=round(total_km, 4),
        total_duration_min=round(duration_min, 2),
        total_cost_tl=round(route_cost, 2),
        capacity_feasible=cap_ok,
        tw_violations=tw_violations,
        departure_min=round(float(wave_start_min), 2),
        return_min=round(return_min, 2),
        trip_number=trip_number,
    )


def _check_route_tw_only(
    stop_list: Sequence[StopInput],
    time_mat: Sequence[Sequence[float]],
    wave_start_min: float,
    params: Dict[str, float],
) -> Tuple[bool, int]:
    """Hızlı zaman penceresi uygunluk kontrolü (iç döngü performansı için)."""
    prev_node = 0
    prev_dep = wave_start_min
    violations = 0
    base_min = float(params.get("service_base_min", 4.0))
    per_box = float(params.get("service_per_box_min", 0.5))
    for s in stop_list:
        arr = prev_dep + time_mat[prev_node][s.node_index]
        if arr < s.slot_start_min:
            arr = float(s.slot_start_min)
        if arr > s.slot_end_min + 1e-6:
            violations += 1
        prev_dep = arr + base_min + s.boxes * per_box
        prev_node = s.node_index
    return violations == 0, violations


def _route_distance_km(stop_list: Sequence[StopInput], dist_mat: Sequence[Sequence[float]]) -> float:
    """Bir durak listesinin depodan başlayıp depoya dönen toplam mesafesini (km) döndürür."""
    if not stop_list:
        return 0.0
    total = dist_mat[0][stop_list[0].node_index]
    for idx in range(len(stop_list) - 1):
        total += dist_mat[stop_list[idx].node_index][stop_list[idx + 1].node_index]
    total += dist_mat[stop_list[-1].node_index][0]
    return total


def _assign_vehicles_to_raw_routes(
    raw_routes: List[List[StopInput]],
    vehicles: Sequence[VehicleInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    wave_start_min: float,
    params: Dict[str, float],
) -> List[EvaluatedRoute]:
    """Rotaları kapasiteye göre en uygun araçlara (büyükten küçüğe) atar.

    Eğer rota sayısı mevcut araç sayısını aşarsa, araçlar depoya dönüp
    reload_turnaround_min sonrası 2. sefere çıkar (böylece filo yetersizliğinde
    zaman penceresi ihlalleri gerçekçi biçimde ölçülür).
    """
    if not raw_routes or not vehicles:
        return []

    sorted_vehicles = sorted(
        vehicles, key=lambda v: (v.capacity_boxes, v.capacity_weight_kg), reverse=True
    )
    sorted_raw = sorted(
        raw_routes,
        key=lambda r: (sum(s.boxes for s in r), sum(s.weight_kg for s in r)),
        reverse=True,
    )

    reload_min = float(params.get("reload_turnaround_min", 15.0))
    vehicle_free_at: Dict[int, float] = {v.vehicle_id: wave_start_min for v in sorted_vehicles}
    vehicle_trips: Dict[int, int] = {v.vehicle_id: 0 for v in sorted_vehicles}

    evaluated: List[EvaluatedRoute] = []
    for r_idx, stops_seq in enumerate(sorted_raw, start=1):
        req_boxes = sum(s.boxes for s in stops_seq)
        req_weight = sum(s.weight_kg for s in stops_seq)

        # Uygun kapasiteli araçlar arasından en erken müsait olanı seç
        fitting = [
            v
            for v in sorted_vehicles
            if v.capacity_boxes + 1e-9 >= req_boxes and v.capacity_weight_kg + 1e-9 >= req_weight
        ]
        if not fitting:
            fitting = [sorted_vehicles[0]]

        # Önce en erken müsait olan, eşitlikte Sürücü-01 (vehicle_id=1), Sürücü-02 (vehicle_id=2) sırasıyla ata
        chosen = min(fitting, key=lambda v: (vehicle_free_at[v.vehicle_id], v.vehicle_id))
        dep_time = vehicle_free_at[chosen.vehicle_id]
        trip_no = vehicle_trips[chosen.vehicle_id] + 1
        include_fixed = trip_no == 1

        ev = evaluate_route_schedule(
            stop_list=stops_seq,
            dist_mat=dist_mat,
            time_mat=time_mat,
            vehicle=chosen,
            wave_start_min=dep_time,
            params=params,
            route_index=r_idx,
            trip_number=trip_no,
            include_fixed_cost=include_fixed,
        )
        evaluated.append(ev)
        vehicle_trips[chosen.vehicle_id] = trip_no
        vehicle_free_at[chosen.vehicle_id] = ev.return_min + reload_min

    return evaluated


def _finalize_solution(
    algorithm: str,
    routes: List[EvaluatedRoute],
    unassigned: List[StopInput],
    solve_time_ms: float,
    savings_table: Optional[List[Dict[str, object]]] = None,
    rejected_merges: Optional[List[RejectedMerge]] = None,
    blocked_2opt: int = 0,
    accepted_2opt: int = 0,
) -> VRPSolution:
    total_orders = sum(len(r.stops) for r in routes)
    unique_vehicles = len({r.vehicle.vehicle_id for r in routes})
    total_km = round(sum(r.total_km for r in routes), 3)
    total_dur = round(sum(r.total_duration_min for r in routes), 2)
    total_cost = round(sum(r.total_cost_tl for r in routes), 2)
    cost_per_order = round(total_cost / total_orders, 2) if total_orders > 0 else 0.0
    avg_util = round(sum(r.utilization for r in routes) / len(routes), 4) if routes else 0.0
    tw_violations = sum(r.tw_violations for r in routes)

    return VRPSolution(
        algorithm=algorithm,
        routes=routes,
        unassigned_orders=unassigned,
        total_orders=total_orders,
        vehicles_used=unique_vehicles,
        total_km=total_km,
        total_duration_min=total_dur,
        total_cost_tl=total_cost,
        cost_per_order_tl=cost_per_order,
        avg_utilization=avg_util,
        tw_violations=tw_violations,
        solve_time_ms=round(solve_time_ms, 2),
        savings_table=savings_table or [],
        rejected_merges=rejected_merges or [],
        blocked_2opt_swaps=blocked_2opt,
        accepted_2opt_swaps=accepted_2opt,
    )


def solve_nearest_neighbour(
    stops: Sequence[StopInput],
    vehicles: Sequence[VehicleInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    params: Dict[str, float],
    wave_start_min: Optional[float] = None,
) -> VRPSolution:
    """Yöntem 1: Kapasite ve zaman penceresi kısıtlı En Yakın Komşu (NN) sezgiseli."""
    t0 = time.perf_counter()
    if not stops or not vehicles:
        return _finalize_solution("NEAREST_NEIGHBOUR", [], list(stops), (time.perf_counter() - t0) * 1000.0)

    start_min = float(wave_start_min) if wave_start_min is not None else float(min(s.slot_start_min for s in stops))
    sorted_vehicles = sorted(vehicles, key=lambda v: (v.capacity_boxes, v.capacity_weight_kg), reverse=True)
    max_boxes = sorted_vehicles[0].capacity_boxes
    max_weight = sorted_vehicles[0].capacity_weight_kg

    remaining: List[StopInput] = []
    unassigned: List[StopInput] = []
    for s in stops:
        if s.boxes <= max_boxes + 1e-9 and s.weight_kg <= max_weight + 1e-9:
            remaining.append(s)
        else:
            unassigned.append(s)

    raw_routes: List[List[StopInput]] = []
    veh_cursor = 0
    while remaining:
        active_veh = sorted_vehicles[veh_cursor % len(sorted_vehicles)]
        veh_cursor += 1
        current_route: List[StopInput] = []
        used_boxes = 0.0
        used_weight = 0.0
        curr_node = 0
        curr_dep = start_min

        while True:
            best_idx = -1
            best_dist = float("inf")
            for idx, cand in enumerate(remaining):
                if used_boxes + cand.boxes > active_veh.capacity_boxes + 1e-9:
                    continue
                if used_weight + cand.weight_kg > active_veh.capacity_weight_kg + 1e-9:
                    continue
                arr = max(curr_dep + time_mat[curr_node][cand.node_index], float(cand.slot_start_min))
                if arr > float(cand.slot_end_min) + 1e-6:
                    continue
                d = dist_mat[curr_node][cand.node_index]
                if d < best_dist:
                    best_dist = d
                    best_idx = idx

            if best_idx == -1:
                break

            chosen = remaining.pop(best_idx)
            current_route.append(chosen)
            used_boxes += chosen.boxes
            used_weight += chosen.weight_kg
            arr = max(curr_dep + time_mat[curr_node][chosen.node_index], float(chosen.slot_start_min))
            curr_dep = arr + service_time_minutes(chosen.boxes, params)
            curr_node = chosen.node_index

        if not current_route:
            # Zaman penceresi doğrudan depodan bile yetişmeyen sınır durum durağı
            fallback_stop = remaining.pop(0)
            current_route.append(fallback_stop)

        raw_routes.append(current_route)

    evaluated = _assign_vehicles_to_raw_routes(raw_routes, sorted_vehicles, dist_mat, time_mat, start_min, params)
    return _finalize_solution("NEAREST_NEIGHBOUR", evaluated, unassigned, (time.perf_counter() - t0) * 1000.0)


def solve_clarke_wright(
    stops: Sequence[StopInput],
    vehicles: Sequence[VehicleInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    params: Dict[str, float],
    wave_start_min: Optional[float] = None,
) -> VRPSolution:
    """Yöntem 2: Kapasite ve zaman penceresi kısıtlı Clarke-Wright Tasarruf Algoritması.

    Formül: s_ij = d_0i + d_0j - d_ij
    """
    t0 = time.perf_counter()
    if not stops or not vehicles:
        return _finalize_solution("CLARKE_WRIGHT", [], list(stops), (time.perf_counter() - t0) * 1000.0)

    start_min = float(wave_start_min) if wave_start_min is not None else float(min(s.slot_start_min for s in stops))
    sorted_vehicles = sorted(vehicles, key=lambda v: (v.capacity_boxes, v.capacity_weight_kg), reverse=True)
    max_boxes = sorted_vehicles[0].capacity_boxes
    max_weight = sorted_vehicles[0].capacity_weight_kg

    valid_stops: List[StopInput] = []
    unassigned: List[StopInput] = []
    for s in stops:
        if s.boxes <= max_boxes + 1e-9 and s.weight_kg <= max_weight + 1e-9:
            valid_stops.append(s)
        else:
            unassigned.append(s)

    n = len(valid_stops)
    if n == 0:
        return _finalize_solution("CLARKE_WRIGHT", [], unassigned, (time.perf_counter() - t0) * 1000.0)

    # Başlangıçta her müşteri ayrı bir rotadadır
    routes_dict: Dict[int, List[StopInput]] = {i: [valid_stops[i]] for i in range(n)}
    stop_to_route: Dict[int, int] = {i: i for i in range(n)}
    idx_by_order_id: Dict[int, int] = {valid_stops[i].order_id: i for i in range(n)}

    # Tüm (i, j) çiftleri için s_ij = d_0i + d_0j - d_ij tasarruf hesabı
    savings: List[Tuple[float, int, int]] = []
    for i in range(n):
        ni = valid_stops[i].node_index
        d0i = dist_mat[0][ni]
        for j in range(i + 1, n):
            nj = valid_stops[j].node_index
            s_ij = d0i + dist_mat[0][nj] - dist_mat[ni][nj]
            savings.append((s_ij, i, j))

    # Büyükten küçüğe sırala
    savings.sort(key=lambda item: (-item[0], item[1], item[2]))

    savings_preview: List[Dict[str, object]] = [
        {
            "stop_i": valid_stops[i].order_no,
            "stop_j": valid_stops[j].order_no,
            "d_0i": round(dist_mat[0][valid_stops[i].node_index], 3),
            "d_0j": round(dist_mat[0][valid_stops[j].node_index], 3),
            "d_ij": round(dist_mat[valid_stops[i].node_index][valid_stops[j].node_index], 3),
            "saving_km": round(s_val, 4),
        }
        for s_val, i, j in savings[:30]
    ]

    rejected_merges: List[RejectedMerge] = []

    for s_val, i, j in savings:
        if s_val <= 1e-9:
            break
        rid_i = stop_to_route[i]
        rid_j = stop_to_route[j]
        if rid_i == rid_j:
            continue

        ra = routes_dict[rid_i]
        rb = routes_dict[rid_j]
        stop_i = valid_stops[i]
        stop_j = valid_stops[j]

        # i ve j farklı rotaların uçlarında mı kontrol et
        i_is_head = ra[0].order_id == stop_i.order_id
        i_is_tail = ra[-1].order_id == stop_i.order_id
        j_is_head = rb[0].order_id == stop_j.order_id
        j_is_tail = rb[-1].order_id == stop_j.order_id

        if not ((i_is_head or i_is_tail) and (j_is_head or j_is_tail)):
            continue

        # Kapasite kontrolü
        comb_boxes = sum(s.boxes for s in ra) + sum(s.boxes for s in rb)
        comb_weight = sum(s.weight_kg for s in ra) + sum(s.weight_kg for s in rb)
        if comb_boxes > max_boxes + 1e-9 or comb_weight > max_weight + 1e-9:
            rejected_merges.append(
                RejectedMerge(
                    stop_i_order_no=stop_i.order_no,
                    stop_j_order_no=stop_j.order_no,
                    saving_km=round(s_val, 3),
                    reason="CAPACITY",
                )
            )
            continue

        # Olası uç birleştirme yönelimlerini oluştur
        candidates: List[List[StopInput]] = []
        if i_is_tail and j_is_head:
            candidates.append(ra + rb)
        if j_is_tail and i_is_head:
            candidates.append(rb + ra)
        if i_is_head and j_is_head:
            candidates.append(list(reversed(ra)) + rb)
            candidates.append(list(reversed(rb)) + ra)
        if i_is_tail and j_is_tail:
            candidates.append(ra + list(reversed(rb)))
            candidates.append(rb + list(reversed(ra)))

        # Zaman penceresine uyan en kısa yönelimi seç
        best_merged: Optional[List[StopInput]] = None
        best_km = float("inf")
        for cand in candidates:
            tw_ok, _ = _check_route_tw_only(cand, time_mat, start_min, params)
            if tw_ok:
                km = _route_distance_km(cand, dist_mat)
                if km < best_km:
                    best_km = km
                    best_merged = cand

        if best_merged is None:
            rejected_merges.append(
                RejectedMerge(
                    stop_i_order_no=stop_i.order_no,
                    stop_j_order_no=stop_j.order_no,
                    saving_km=round(s_val, 3),
                    reason="TIME_WINDOW",
                )
            )
            continue

        # Birleştirmeyi uygula
        routes_dict[rid_i] = best_merged
        del routes_dict[rid_j]
        for st in best_merged:
            stop_to_route[idx_by_order_id[st.order_id]] = rid_i

    raw_routes = list(routes_dict.values())
    evaluated = _assign_vehicles_to_raw_routes(raw_routes, sorted_vehicles, dist_mat, time_mat, start_min, params)
    return _finalize_solution(
        "CLARKE_WRIGHT",
        evaluated,
        unassigned,
        (time.perf_counter() - t0) * 1000.0,
        savings_table=savings_preview,
        rejected_merges=rejected_merges[:40],
    )


def improve_route_with_2opt(
    stop_list: Sequence[StopInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    wave_start_min: float,
    params: Dict[str, float],
) -> Tuple[List[StopInput], int, int]:
    """Yöntem 3: Zaman penceresi korumalı 2-opt yerel arama iyileştirmesi.

    İki kenarın yer değiştirmesi (alt diziyi ters çevirme) yalnızca toplam mesafeyi
    azaltıyorsa VE zaman penceresi ihlali oluşturmuyorsa kabul edilir.
    """
    best = list(stop_list)
    m = len(best)
    if m < 2:
        return best, 0, 0

    best_km = _route_distance_km(best, dist_mat)
    _, base_violations = _check_route_tw_only(best, time_mat, wave_start_min, params)
    accepted = 0
    blocked_tw = 0

    improved = True
    while improved:
        improved = False
        for i in range(m - 1):
            for j in range(i + 1, m):
                candidate = best[:i] + list(reversed(best[i : j + 1])) + best[j + 1 :]
                cand_km = _route_distance_km(candidate, dist_mat)
                if cand_km < best_km - 1e-6:
                    _, cand_viol = _check_route_tw_only(candidate, time_mat, wave_start_min, params)
                    if cand_viol <= base_violations:
                        best = candidate
                        best_km = cand_km
                        base_violations = cand_viol
                        accepted += 1
                        improved = True
                        break
                    else:
                        blocked_tw += 1
            if improved:
                break

    return best, accepted, blocked_tw


def solve_clarke_wright_2opt(
    stops: Sequence[StopInput],
    vehicles: Sequence[VehicleInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    params: Dict[str, float],
    wave_start_min: Optional[float] = None,
) -> VRPSolution:
    """Clarke-Wright çözümünün her rotasına zaman penceresi korumalı 2-opt uygular."""
    t0 = time.perf_counter()
    cw_sol = solve_clarke_wright(stops, vehicles, dist_mat, time_mat, params, wave_start_min)
    if not cw_sol.routes:
        cw_sol.algorithm = "CLARKE_WRIGHT_2OPT"
        return cw_sol

    stop_by_id = {s.order_id: s for s in stops}
    improved_routes: List[EvaluatedRoute] = []
    total_accepted = 0
    total_blocked = 0

    for route in cw_sol.routes:
        orig_stops = [stop_by_id[st.order_id] for st in route.stops]
        opt_stops, acc, blk = improve_route_with_2opt(
            orig_stops, dist_mat, time_mat, route.departure_min, params
        )
        total_accepted += acc
        total_blocked += blk
        ev = evaluate_route_schedule(
            stop_list=opt_stops,
            dist_mat=dist_mat,
            time_mat=time_mat,
            vehicle=route.vehicle,
            wave_start_min=route.departure_min,
            params=params,
            route_index=route.route_index,
            trip_number=route.trip_number,
            include_fixed_cost=(route.trip_number == 1),
        )
        improved_routes.append(ev)

    return _finalize_solution(
        "CLARKE_WRIGHT_2OPT",
        improved_routes,
        cw_sol.unassigned_orders,
        (time.perf_counter() - t0) * 1000.0,
        savings_table=cw_sol.savings_table,
        rejected_merges=cw_sol.rejected_merges,
        blocked_2opt=total_blocked,
        accepted_2opt=total_accepted,
    )
