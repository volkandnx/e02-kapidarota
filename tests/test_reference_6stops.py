"""6 Duraklı Elle Çözülmüş Clarke–Wright, NN, 2-opt ve OTIF Referans Birim Testleri."""

from __future__ import annotations

import math

from src.services.analytics_service import compute_otif_from_records
from src.services.distance_service import (
    GeoNode,
    build_distance_and_time_matrices,
    haversine_road_distance_km,
)
from src.services.vrp_service import (
    StopInput,
    VehicleInput,
    solve_clarke_wright,
    solve_clarke_wright_2opt,
    solve_nearest_neighbour,
)


def build_reference_6stop_case():
    """data/savunma_ornek_6_durak.csv ile birebir aynı 6 duraklı Muğla Menteşe referans örneği."""
    depot = GeoNode("D0", "Depo (Orhaniye)", 37.2153, 28.3636, "Orhaniye")
    raw_stops = [
        ("C1", "Müşteri-C1", "Kötekli", 37.1680, 28.3780, 12.0, 110.0, 600, 720, "10:00-12:00"),
        ("C2", "Müşteri-C2", "Kampüs Çevresi", 37.1710, 28.3680, 14.0, 130.0, 600, 720, "10:00-12:00"),
        ("C3", "Müşteri-C3", "Orhaniye", 37.2110, 28.3660, 10.0, 95.0, 600, 720, "10:00-12:00"),
        ("C4", "Müşteri-C4", "Emirbeyazıt", 37.2200, 28.3710, 15.0, 140.0, 720, 840, "12:00-14:00"),
        ("C5", "Müşteri-C5", "Muslihittin", 37.2160, 28.3510, 11.0, 105.0, 720, 840, "12:00-14:00"),
        ("C6", "Müşteri-C6", "Karamehmet", 37.2260, 28.3600, 13.0, 120.0, 720, 840, "12:00-14:00"),
    ]
    nodes = [depot]
    stops = []
    for idx, (ono, cust, nh, lat, lon, box, kg, ss, se, sl) in enumerate(raw_stops, start=1):
        nodes.append(GeoNode(ono, ono, lat, lon, nh))
        stops.append(StopInput(idx, ono, idx, lat, lon, nh, cust, box, kg, ss, se, sl))

    # 2 araç (her biri 45 koli / 450 kg kapasiteli -> toplam talep 75 koli, en az 2 araç gerekir)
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
    d_mat, t_mat = build_distance_and_time_matrices(nodes, detour_factor=1.35, speed_kmh=30.0)
    return nodes, stops, vehicles, d_mat, t_mat, params


def test_haversine_formula_exact():
    # Depo (37.2153, 28.3636) -> C1 Kötekli (37.1680, 28.3780)
    d = haversine_road_distance_km(37.2153, 28.3636, 37.1680, 28.3780, detour_factor=1.35)
    # Bağımsız kontrol: kuş uçuşu ~5.412 km * 1.35 = ~7.306 km
    assert 7.25 < d < 7.36
    assert haversine_road_distance_km(37.2153, 28.3636, 37.2153, 28.3636, 1.35) == 0.0


def test_clarke_wright_highest_saving_is_kotekli_kampus_pair():
    """Savunma Sorusu 1 kanıtı: Depoya uzak ama birbirine yakın C1 (Kötekli) ve C2 (Kampüs) en yüksek tasarrufu verir."""
    _nodes, stops, vehicles, d_mat, t_mat, params = build_reference_6stop_case()
    sol_cw = solve_clarke_wright(stops, vehicles, d_mat, t_mat, params, wave_start_min=600.0)

    top_saving = sol_cw.savings_table[0]
    assert {top_saving["stop_i"], top_saving["stop_j"]} == {"C1", "C2"}
    # s_12 = d_01 + d_02 - d_12 > 12 km
    expected_s12 = d_mat[0][1] + d_mat[0][2] - d_mat[1][2]
    assert math.isclose(top_saving["saving_km"], round(expected_s12, 4), abs_tol=1e-3)


def test_reference_6stops_methods_and_constraints():
    """NN, CW ve CW+2-opt sonuçları tüm kapasite/zaman penceresi kısıtlarını sağlar ve CW+2opt <= CW <= NN."""
    _nodes, stops, vehicles, d_mat, t_mat, params = build_reference_6stop_case()

    sol_nn = solve_nearest_neighbour(stops, vehicles, d_mat, t_mat, params, wave_start_min=600.0)
    sol_cw = solve_clarke_wright(stops, vehicles, d_mat, t_mat, params, wave_start_min=600.0)
    sol_2opt = solve_clarke_wright_2opt(stops, vehicles, d_mat, t_mat, params, wave_start_min=600.0)

    for sol in (sol_nn, sol_cw, sol_2opt):
        assert sol.total_orders == 6
        assert sol.tw_violations == 0
        assert sol.vehicles_used == 2
        for r in sol.routes:
            assert r.capacity_feasible is True
            assert r.total_boxes <= 45.0
            assert r.total_weight_kg <= 450.0

    assert sol_2opt.total_km <= sol_cw.total_km + 1e-6
    assert sol_cw.total_km <= sol_nn.total_km + 1e-6


def test_reference_otif_hand_calculation():
    """6 teslimat denemesinin elle hesaplanmış OTIF kontrolü."""
    records = [
        {"outcome": "DELIVERED", "missing_items_count": 0, "actual_arrival_min": 630, "planned_arrival_min": 628, "slot_start_min": 600, "slot_end_min": 720, "attempt_number": 1},
        {"outcome": "DELIVERED", "missing_items_count": 0, "actual_arrival_min": 660, "planned_arrival_min": 655, "slot_start_min": 600, "slot_end_min": 720, "attempt_number": 1},
        {"outcome": "DELIVERED", "missing_items_count": 0, "actual_arrival_min": 735, "planned_arrival_min": 715, "slot_start_min": 600, "slot_end_min": 720, "attempt_number": 1},  # Geç (On-Time=False)
        {"outcome": "PARTIAL", "missing_items_count": 1, "actual_arrival_min": 750, "planned_arrival_min": 748, "slot_start_min": 720, "slot_end_min": 840, "attempt_number": 1},  # Eksik (In-Full=False)
        {"outcome": "DELIVERED", "missing_items_count": 0, "actual_arrival_min": 790, "planned_arrival_min": 785, "slot_start_min": 720, "slot_end_min": 840, "attempt_number": 1},
        {"outcome": "FAILED", "missing_items_count": 0, "actual_arrival_min": 810, "planned_arrival_min": 805, "slot_start_min": 720, "slot_end_min": 840, "attempt_number": 1, "failure_reason": "MUSTERI_EVDE_YOK"},
    ]
    res = compute_otif_from_records(records)
    # On-Time: 1,2,4,5 = 4/6 = 66.67%
    # In-Full: 1,2,3,5 = 4/6 = 66.67%
    # OTIF: 1,2,5 = 3/6 = 50.00%
    assert res["total_attempts"] == 6
    assert res["on_time_count"] == 4
    assert res["in_full_count"] == 4
    assert res["otif_count"] == 3
    assert res["otif_rate_pct"] == 50.0
    assert res["failure_reasons"][0]["reason"] == "MUSTERI_EVDE_YOK"
