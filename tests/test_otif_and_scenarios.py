"""OTIF Sınır Durumları ve Senaryo Analizi Doğrulama Testleri."""

from __future__ import annotations

from src.data.db import DEFAULT_DB_PATH, get_connection
from src.services.analytics_service import compute_otif_from_records
from src.services.scenario_service import run_scenario_analysis


def test_otif_zero_records_edge_case():
    res = compute_otif_from_records([])
    assert res["total_attempts"] == 0
    assert res["otif_rate_pct"] == 0.0
    assert res["first_attempt_success_rate_pct"] == 0.0
    assert res["failure_reasons"] == []


def test_otif_partial_and_late_never_count_as_otif():
    recs = [
        {"outcome": "PARTIAL", "missing_items_count": 2, "actual_arrival_min": 650, "slot_start_min": 600, "slot_end_min": 720, "attempt_number": 1},
        {"outcome": "DELIVERED", "missing_items_count": 0, "actual_arrival_min": 740, "slot_start_min": 600, "slot_end_min": 720, "attempt_number": 1},
    ]
    res = compute_otif_from_records(recs)
    assert res["on_time_count"] == 1
    assert res["in_full_count"] == 1
    assert res["otif_count"] == 0
    assert res["otif_rate_pct"] == 0.0


def test_scenario_analysis_returns_all_five_fleets_and_two_slot_policies():
    conn = get_connection(DEFAULT_DB_PATH)
    try:
        res = run_scenario_analysis(conn, evening_shift_rate=0.25, evening_surcharge_tl=29.90, lookback_days=7)
    finally:
        conn.close()

    assert [f["fleet_size"] for f in res["fleet_scenarios"]] == [4, 5, 6, 7, 8]
    assert len(res["slot_policy_scenarios"]) == 2
    assert res["fleet_scenarios"][0]["total_orders"] > 0
    assert res["slot_policy_scenarios"][1]["surcharge_revenue_tl"] > 0
