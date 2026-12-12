"""[Bonus] Google OR-Tools CVRPTW Karşılaştırma Çözücüsü.

Zorunlu sezgisel yöntemler (NN, Clarke-Wright, CW + 2-opt) ekip tarafından
sıfırdan kodlanmıştır; bu modül yalnızca kıyaslama (benchmark) amacıyla
OR-Tools ile çözüm üretir.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Sequence

from src.services.vrp_service import (
    EvaluatedRoute,
    StopInput,
    VehicleInput,
    VRPSolution,
    _finalize_solution,
    evaluate_route_schedule,
    service_time_minutes,
)

try:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    ORTOOLS_AVAILABLE = True
except Exception:
    ORTOOLS_AVAILABLE = False


def solve_with_ortools(
    stops: Sequence[StopInput],
    vehicles: Sequence[VehicleInput],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
    params: Dict[str, float],
    wave_start_min: Optional[float] = None,
    time_limit_sec: int = 2,
) -> VRPSolution:
    """Google OR-Tools CVRPTW çözücüsü ile referans çözüm üretir."""
    t0 = time.perf_counter()
    if not ORTOOLS_AVAILABLE or not stops or not vehicles:
        return _finalize_solution("OR_TOOLS", [], list(stops), (time.perf_counter() - t0) * 1000.0)

    start_min = float(wave_start_min) if wave_start_min is not None else float(min(s.slot_start_min for s in stops))
    sorted_vehicles = sorted(vehicles, key=lambda v: (v.capacity_boxes, v.capacity_weight_kg), reverse=True)
    num_vehicles = len(sorted_vehicles)
    num_nodes = len(stops) + 1  # 0 = Depo

    # OR-Tools tam sayı çalıştığı için mesafeyi metre, ağırlık/koliyi x10 ölçekle
    scale_dist = 1000
    scale_cap = 10
    node_map = [0] + [s.node_index for s in stops]

    manager = pywrapcp.RoutingIndexManager(num_nodes, num_vehicles, 0)
    routing = pywrapcp.RoutingModel(manager)

    def distance_callback(from_index: int, to_index: int) -> int:
        u = node_map[manager.IndexToNode(from_index)]
        v = node_map[manager.IndexToNode(to_index)]
        return int(round(dist_mat[u][v] * scale_dist))

    transit_cb_idx = routing.RegisterTransitCallback(distance_callback)
    routing.SetArcCostEvaluatorOfAllVehicles(transit_cb_idx)

    # Hacim (koli) kapasite boyutu
    def box_callback(from_index: int) -> int:
        node = manager.IndexToNode(from_index)
        if node == 0:
            return 0
        return int(round(stops[node - 1].boxes * scale_cap))

    box_cb_idx = routing.RegisterUnaryTransitCallback(box_callback)
    routing.AddDimensionWithVehicleCapacity(
        box_cb_idx,
        0,
        [int(round(v.capacity_boxes * scale_cap)) for v in sorted_vehicles],
        True,
        "Boxes",
    )

    # Ağırlık (kg) kapasite boyutu
    def weight_callback(from_index: int) -> int:
        node = manager.IndexToNode(from_index)
        if node == 0:
            return 0
        return int(round(stops[node - 1].weight_kg * scale_cap))

    weight_cb_idx = routing.RegisterUnaryTransitCallback(weight_callback)
    routing.AddDimensionWithVehicleCapacity(
        weight_cb_idx,
        0,
        [int(round(v.capacity_weight_kg * scale_cap)) for v in sorted_vehicles],
        True,
        "Weight",
    )

    # Zaman penceresi boyutu (dakika cinsinden wave_start_min'e göre göreli)
    def time_callback(from_index: int, to_index: int) -> int:
        fn = manager.IndexToNode(from_index)
        tn = manager.IndexToNode(to_index)
        srv = 0.0 if fn == 0 else service_time_minutes(stops[fn - 1].boxes, params)
        travel = time_mat[node_map[fn]][node_map[tn]]
        return int(round((srv + travel) * 10))

    time_cb_idx = routing.RegisterTransitCallback(time_callback)
    max_horizon = int(round((max(s.slot_end_min for s in stops) - start_min + 240) * 10))
    routing.AddDimension(time_cb_idx, max_horizon, max_horizon, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    for i, s in enumerate(stops, start=1):
        idx = manager.NodeToIndex(i)
        low = max(0, int(round((s.slot_start_min - start_min) * 10)))
        high = max(low, int(round((s.slot_end_min - start_min) * 10)))
        time_dim.CumulVar(idx).SetRange(low, high)
        # Gerekirse çözümsüz kalmamak için yüksek ceza ile dışarıda bırakmaya izin ver
        routing.AddDisjunction([idx], 10_000_000)

    search_params = pywrapcp.DefaultRoutingSearchParameters()
    search_params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search_params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search_params.time_limit.seconds = time_limit_sec

    assignment = routing.SolveWithParameters(search_params)
    if assignment is None:
        return _finalize_solution("OR_TOOLS", [], list(stops), (time.perf_counter() - t0) * 1000.0)

    evaluated_routes: List[EvaluatedRoute] = []
    visited_order_ids = set()
    route_counter = 0

    for v_idx in range(num_vehicles):
        index = routing.Start(v_idx)
        route_stops: List[StopInput] = []
        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            if node != 0:
                st = stops[node - 1]
                route_stops.append(st)
                visited_order_ids.add(st.order_id)
            index = assignment.Value(routing.NextVar(index))
        if route_stops:
            route_counter += 1
            ev = evaluate_route_schedule(
                stop_list=route_stops,
                dist_mat=dist_mat,
                time_mat=time_mat,
                vehicle=sorted_vehicles[v_idx],
                wave_start_min=start_min,
                params=params,
                route_index=route_counter,
            )
            evaluated_routes.append(ev)

    unassigned = [s for s in stops if s.order_id not in visited_order_ids]
    return _finalize_solution("OR_TOOLS", evaluated_routes, unassigned, (time.perf_counter() - t0) * 1000.0)
