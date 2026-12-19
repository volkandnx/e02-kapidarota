"""[Öğrenci A] Teslimat Performansı (OTIF), Varış Sapması ve Filo Kullanımı Analiz Servisi.

Formüller:
- Zamanında (On-Time): teslim zamanı slot içinde (slot_start_min <= actual_arrival_min <= slot_end_min) ve sonuç FAILED değil
- Eksiksiz (In-Full): outcome == 'DELIVERED' ve missing_items_count == 0
- OTIF = (Zamanında VE Eksiksiz teslim sayısı) / Toplam teslimat denemesi
- İlk Denemede Başarı Oranı = (attempt_number == 1 ve DELIVERED & eksiksiz) / (attempt_number == 1 sayısı)
- Varış Sapması (dk) = Gerçekleşen varış - Planlanan varış
"""

from __future__ import annotations

import sqlite3
from typing import Dict, List, Optional, Sequence


def compute_otif_from_records(records: Sequence[Dict[str, object]]) -> Dict[str, object]:
    """Saf Python fonksiyonu: teslimat olay listesi üzerinden OTIF ve KPI'ları hesaplar (birim test uyumlu)."""
    total = len(records)
    if total == 0:
        return {
            "total_attempts": 0,
            "on_time_count": 0,
            "in_full_count": 0,
            "otif_count": 0,
            "on_time_rate_pct": 0.0,
            "in_full_rate_pct": 0.0,
            "otif_rate_pct": 0.0,
            "first_attempt_total": 0,
            "first_attempt_success_count": 0,
            "first_attempt_success_rate_pct": 0.0,
            "avg_arrival_deviation_min": 0.0,
            "abs_arrival_deviation_min": 0.0,
            "failure_reasons": [],
        }

    on_time_cnt = 0
    in_full_cnt = 0
    otif_cnt = 0
    first_total = 0
    first_ok = 0
    deviations: List[float] = []
    reason_counts: Dict[str, int] = {}

    for rec in records:
        outcome = str(rec.get("outcome", "")).upper()
        missing = int(rec.get("missing_items_count", 0) or 0)
        act = float(rec.get("actual_arrival_min", 0.0))
        s_start = float(rec.get("slot_start_min", 0.0))
        s_end = float(rec.get("slot_end_min", 1440.0))
        attempt = int(rec.get("attempt_number", 1) or 1)

        is_on_time = (outcome != "FAILED") and (s_start - 1e-6 <= act <= s_end + 1e-6)
        is_in_full = (outcome == "DELIVERED") and (missing == 0)
        is_otif = is_on_time and is_in_full

        if is_on_time:
            on_time_cnt += 1
        if is_in_full:
            in_full_cnt += 1
        if is_otif:
            otif_cnt += 1

        if attempt == 1:
            first_total += 1
            if is_in_full:
                first_ok += 1

        planned = rec.get("planned_arrival_min")
        if planned is not None and outcome != "FAILED":
            deviations.append(act - float(planned))

        if outcome == "FAILED":
            reason = str(rec.get("failure_reason") or "DIGER")
            reason_counts[reason] = reason_counts.get(reason, 0) + 1

    failed_total = sum(reason_counts.values())
    failure_reasons = [
        {
            "reason": k,
            "count": v,
            "share_pct": round((v / failed_total) * 100.0, 1) if failed_total > 0 else 0.0,
        }
        for k, v in sorted(reason_counts.items(), key=lambda x: -x[1])
    ]

    avg_dev = round(sum(deviations) / len(deviations), 2) if deviations else 0.0
    abs_dev = round(sum(abs(d) for d in deviations) / len(deviations), 2) if deviations else 0.0

    return {
        "total_attempts": total,
        "on_time_count": on_time_cnt,
        "in_full_count": in_full_cnt,
        "otif_count": otif_cnt,
        "on_time_rate_pct": round((on_time_cnt / total) * 100.0, 2),
        "in_full_rate_pct": round((in_full_cnt / total) * 100.0, 2),
        "otif_rate_pct": round((otif_cnt / total) * 100.0, 2),
        "first_attempt_total": first_total,
        "first_attempt_success_count": first_ok,
        "first_attempt_success_rate_pct": round((first_ok / first_total) * 100.0, 2) if first_total > 0 else 0.0,
        "avg_arrival_deviation_min": avg_dev,
        "abs_arrival_deviation_min": abs_dev,
        "failure_reasons": failure_reasons,
    }


def query_delivery_performance(
    conn: sqlite3.Connection,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    slot_label: Optional[str] = None,
    driver_id: Optional[int] = None,
    neighborhood: Optional[str] = None,
) -> Dict[str, object]:
    """Veritabanından filtrelenmiş OTIF özetini, kırılımları ve rota bazlı varış sapmalarını döndürür."""
    where_clauses = ["1=1"]
    sql_params: List[object] = []

    if start_date:
        where_clauses.append("o.order_date >= ?")
        sql_params.append(start_date)
    if end_date:
        where_clauses.append("o.order_date <= ?")
        sql_params.append(end_date)
    if slot_label:
        where_clauses.append("ts.slot_label = ?")
        sql_params.append(slot_label)
    if driver_id:
        where_clauses.append("de.driver_id = ?")
        sql_params.append(driver_id)
    if neighborhood:
        where_clauses.append("a.neighborhood = ?")
        sql_params.append(neighborhood)

    sql = f"""
        SELECT de.id, de.order_id, de.driver_id, de.attempt_number,
               de.actual_arrival_min, de.outcome, de.missing_items_count, de.failure_reason,
               o.order_date, ts.slot_label, ts.start_min AS slot_start_min, ts.end_min AS slot_end_min,
               a.neighborhood, d.alias_name AS driver_name,
               rs.planned_arrival_min, rs.route_id
        FROM delivery_events de
        JOIN orders o ON o.id = de.order_id
        JOIN time_slots ts ON ts.id = o.time_slot_id
        JOIN addresses a ON a.id = o.address_id
        JOIN drivers d ON d.id = de.driver_id
        LEFT JOIN route_stops rs ON rs.id = de.route_stop_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY o.order_date DESC, de.id DESC
    """
    rows = [dict(r) for r in conn.execute(sql, sql_params).fetchall()]
    summary = compute_otif_from_records(rows)

    def _group_breakdown(key_field: str) -> List[Dict[str, object]]:
        buckets: Dict[str, List[Dict[str, object]]] = {}
        for rec in rows:
            k = str(rec.get(key_field) or "Bilinmiyor")
            buckets.setdefault(k, []).append(rec)
        out = []
        for k, recs in sorted(buckets.items()):
            m = compute_otif_from_records(recs)
            out.append(
                {
                    "group": k,
                    "attempts": m["total_attempts"],
                    "on_time_pct": m["on_time_rate_pct"],
                    "in_full_pct": m["in_full_rate_pct"],
                    "otif_pct": m["otif_rate_pct"],
                    "first_attempt_pct": m["first_attempt_success_rate_pct"],
                    "avg_dev_min": m["avg_arrival_deviation_min"],
                }
            )
        return out

    # Rota bazında planlanan-gerçekleşen varış sapması (son 25 rota)
    route_buckets: Dict[int, List[Dict[str, object]]] = {}
    for rec in rows:
        rid = rec.get("route_id")
        if rid is not None and rec.get("planned_arrival_min") is not None:
            route_buckets.setdefault(int(rid), []).append(rec)

    route_deviations = []
    for rid, recs in sorted(route_buckets.items(), reverse=True)[:25]:
        devs = [float(r["actual_arrival_min"]) - float(r["planned_arrival_min"]) for r in recs]
        route_deviations.append(
            {
                "route_id": rid,
                "order_date": recs[0]["order_date"],
                "driver_name": recs[0]["driver_name"],
                "stops_measured": len(devs),
                "avg_deviation_min": round(sum(devs) / len(devs), 2),
                "max_delay_min": round(max(devs), 2),
            }
        )

    return {
        "summary": summary,
        "by_slot": _group_breakdown("slot_label"),
        "by_driver": _group_breakdown("driver_name"),
        "by_neighborhood": _group_breakdown("neighborhood"),
        "by_date": _group_breakdown("order_date")[-14:],
        "route_deviations": route_deviations,
    }


def query_fleet_usage_report(
    conn: sqlite3.Connection,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Rapor 4: Araç bazında toplam km, süre, rota sayısı, ortalama doluluk ve maliyet."""
    where = ["rp.is_approved = 1"]
    sql_params: List[object] = []
    if start_date:
        where.append("rp.plan_date >= ?")
        sql_params.append(start_date)
    if end_date:
        where.append("rp.plan_date <= ?")
        sql_params.append(end_date)

    rows = conn.execute(
        f"""
        SELECT v.id AS vehicle_id, v.plate_code, v.model_label,
               v.capacity_boxes, v.capacity_weight_kg,
               COUNT(r.id) AS total_routes,
               COALESCE(SUM(r.total_stops), 0) AS total_stops,
               ROUND(COALESCE(SUM(r.total_km), 0), 2) AS total_km,
               ROUND(COALESCE(SUM(r.total_duration_min), 0), 1) AS total_duration_min,
               ROUND(COALESCE(AVG(r.utilization) * 100.0, 0), 1) AS avg_utilization_pct,
               ROUND(COALESCE(SUM(r.total_cost_tl), 0), 2) AS total_cost_tl,
               COALESCE(SUM(r.tw_violations), 0) AS tw_violations
        FROM vehicles v
        LEFT JOIN routes r ON r.vehicle_id = v.id
        LEFT JOIN route_plans rp ON rp.id = r.route_plan_id AND {' AND '.join(where)}
        GROUP BY v.id
        ORDER BY v.plate_code ASC
        """,
        sql_params,
    ).fetchall()

    out = []
    for r in rows:
        stops = int(r["total_stops"])
        cost = float(r["total_cost_tl"])
        out.append(
            {
                "vehicle_id": r["vehicle_id"],
                "plate_code": r["plate_code"],
                "model_label": r["model_label"],
                "capacity_boxes": r["capacity_boxes"],
                "capacity_weight_kg": r["capacity_weight_kg"],
                "total_routes": int(r["total_routes"]),
                "total_stops": stops,
                "total_km": float(r["total_km"]),
                "total_duration_hours": round(float(r["total_duration_min"]) / 60.0, 2),
                "avg_utilization_pct": float(r["avg_utilization_pct"]),
                "total_cost_tl": cost,
                "cost_per_order_tl": round(cost / stops, 2) if stops > 0 else 0.0,
                "tw_violations": int(r["tw_violations"]),
            }
        )
    return out
