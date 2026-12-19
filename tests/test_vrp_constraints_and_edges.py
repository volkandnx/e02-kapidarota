"""VRP Sınır Durumları, 2-opt Zaman Penceresi Koruması ve 180 Sipariş Performans Testi."""

from __future__ import annotations

import random
import time

from src.services.distance_service import GeoNode, build_distance_and_time_matrices
from src.services.vrp_service import (
    StopInput,
    VehicleInput,
    improve_route_with_2opt,
    solve_clarke_wright,
    solve_clarke_wright_2opt,
    solve_nearest_neighbour,
)


def _base_params():
    return {
        "detour_factor": 1.35,
        "speed_default_kmh": 30.0,
        "service_base_min": 4.0,
        "service_per_box_min": 0.5,
        "late_penalty_per_min_tl": 5.0,
        "reload_turnaround_min": 15.0,
    }


def _base_vehicles():
    return [
        VehicleInput(1, "48 MM 101", 75.0, 750.0, 8.5, 950.0, 1, "S1", 190.0),
        VehicleInput(2, "48 MM 102", 75.0, 750.0, 8.5, 950.0, 2, "S2", 190.0),
        VehicleInput(3, "48 MM 103", 60.0, 600.0, 7.5, 820.0, 3, "S3", 185.0),
        VehicleInput(4, "48 MM 104", 60.0, 600.0, 7.5, 820.0, 4, "S4", 185.0),
        VehicleInput(5, "48 MM 105", 45.0, 450.0, 6.5, 700.0, 5, "S5", 175.0),
        VehicleInput(6, "48 MM 106", 45.0, 450.0, 6.5, 700.0, 6, "S6", 175.0),
    ]


def test_boundary_zero_orders():
    """Sınır durumu 1: Sıfır sipariş -> sıfıra bölme hatası olmadan boş çözüm."""
    sol = solve_clarke_wright_2opt([], _base_vehicles(), [[0.0]], [[0.0]], _base_params())
    assert sol.total_orders == 0
    assert sol.total_km == 0.0
    assert sol.cost_per_order_tl == 0.0
    assert sol.vehicles_used == 0


def test_boundary_single_order():
    """Sınır durumu 2: Tek sipariş -> depo -> durak -> depo tek rota."""
    nodes = [
        GeoNode("D0", "Depo", 37.2153, 28.3636),
        GeoNode("S1", "ORD-1", 37.1700, 28.3750),
    ]
    d_mat, t_mat = build_distance_and_time_matrices(nodes, 1.35, 30.0)
    stops = [StopInput(1, "ORD-1", 1, 37.17, 28.375, "Kötekli", "M1", 5.0, 30.0, 600, 720)]
    sol = solve_clarke_wright_2opt(stops, _base_vehicles(), d_mat, t_mat, _base_params())
    assert sol.total_orders == 1
    assert sol.vehicles_used == 1
    assert abs(sol.total_km - round(2 * d_mat[0][1], 3)) < 0.01


def test_boundary_oversized_order_is_unassigned_safely():
    """Sınır durumu 3: En büyük araç kapasitesini aşan çok büyük sipariş çökmeden ayrılır."""
    nodes = [
        GeoNode("D0", "Depo", 37.2153, 28.3636),
        GeoNode("S1", "DEV-1", 37.2100, 28.3650),
    ]
    d_mat, t_mat = build_distance_and_time_matrices(nodes, 1.35, 30.0)
    huge_stop = StopInput(1, "DEV-1", 1, 37.21, 28.365, "Orhaniye", "Dev", 500.0, 5000.0, 600, 720)
    sol = solve_clarke_wright([huge_stop], _base_vehicles(), d_mat, t_mat, _base_params())
    assert sol.total_orders == 0
    assert len(sol.unassigned_orders) == 1


def test_2opt_blocks_swap_that_violates_time_window():
    """Savunma Sorusu 2 kanıtı: 2-opt mesafeyi azaltsa bile zaman penceresini bozan değişimi engeller."""
    # Mesafe matrisi: 0->1->2->0 = 10+2+1 = 13 km, ters çevirince 0->2->1->0 = 1+2+10 = 13 (asimetrik/kısa swap kuralım)
    # 0->1->2->3->0: 1(erken slot 600-615) -> 2(geç slot 600-720) -> 3(geç slot 600-720)
    # 0-1=8, 1-2=6, 2-3=1, 3-0=8 (toplam 23); 0-2=2, 2-1=6, 1-3=1, 3-0=8 (toplam 17, %26 daha kısa!)
    # Ama 2'ye gidip servis verince 1'e varış 615'i geçeceği için 2-opt swap engellenmelidir!
    dist_mat = [
        [0.0, 8.0, 2.0, 8.0],
        [8.0, 0.0, 6.0, 1.0],
        [2.0, 6.0, 0.0, 1.0],
        [8.0, 1.0, 1.0, 0.0],
    ]
    # 30 km/sa -> 1 km = 2 dk
    time_mat = [[d * 2.0 for d in row] for row in dist_mat]
    s1 = StopInput(1, "S1", 1, 0, 0, "A", "M1", 2.0, 10.0, 600, 617)  # Depodan direkt 16 dk -> 616 <= 617 (uygun)
    s2 = StopInput(2, "S2", 2, 0, 0, "B", "M2", 2.0, 10.0, 600, 720)
    s3 = StopInput(3, "S3", 3, 0, 0, "C", "M3", 2.0, 10.0, 600, 720)

    opt_stops, accepted, blocked = improve_route_with_2opt([s1, s2, s3], dist_mat, time_mat, 600.0, _base_params())
    assert opt_stops[0].order_no == "S1"  # S1 başlangıçta kalmalı, gecikmeye itilmemeli
    assert blocked >= 1


def test_performance_180_orders_under_one_second():
    """Bölüm 14 (4. Hafta) Performans Testi: 180 siparişlik yoğun günün rotalaması < 1.0 saniyede biter."""
    rng = random.Random(180)
    depot = GeoNode("D0", "Depo", 37.2153, 28.3636)
    vehicles = _base_vehicles()
    params = _base_params()

    waves = [
        ("SABAH", 50, [(600, 720), (720, 840)]),
        ("OGLE", 65, [(840, 960), (960, 1080)]),
        ("AKSAM", 65, [(1080, 1200)]),
    ]

    t0 = time.perf_counter()
    total_routed = 0
    for _w, count, slot_choices in waves:
        nodes = [depot]
        stops = []
        for idx in range(1, count + 1):
            lat = rng.uniform(37.163, 37.229)
            lon = rng.uniform(28.347, 28.385)
            ss, se = rng.choice(slot_choices)
            nodes.append(GeoNode(f"N{idx}", f"O{idx}", lat, lon))
            stops.append(StopInput(idx, f"O{idx}", idx, lat, lon, "Menteşe", "M", rng.uniform(2, 6), rng.uniform(10, 35), ss, se))
        d_mat, t_mat = build_distance_and_time_matrices(nodes, 1.35, 30.0)
        sol = solve_clarke_wright_2opt(stops, vehicles, d_mat, t_mat, params)
        total_routed += sol.total_orders

    elapsed = time.perf_counter() - t0
    assert total_routed == 180
    assert elapsed < 1.0, f"180 sipariş rotalaması beklenenden uzun sürdü: {elapsed:.3f}s"
