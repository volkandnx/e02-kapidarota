"""[Öğrenci A] Zaman Dilimi (Slot) Yönetimi, Kapasite Hesabı ve Eş Zamanlı Rezervasyon Servisi.

Formül (Karar Problemi 2):
    Slot Kapasitesi = floor((Slottaki Araç Sayısı * Slot Süresi) / Ortalama Teslimat Başına Süre)
    Doluluk >= %85 -> "KISITLI" uyarısı
    Doluluk >= %100 veya kapalı -> "DOLU" (müşteriye kapalı)
"""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional

from src.data.db import get_connection, load_parameters


class SlotCapacityExceededError(Exception):
    """Kapasitesi dolmuş veya kapatılmış slota eş zamanlı rezervasyon denemesi."""


def calculate_recommended_slot_capacity(
    fleet_count: int,
    slot_duration_min: float,
    avg_delivery_min: float,
) -> int:
    """Slot kapasitesini filo büyüklüğü ve ortalama teslimat süresinden hesaplar."""
    if fleet_count <= 0 or slot_duration_min <= 0 or avg_delivery_min <= 0:
        return 0
    return int(math.floor((fleet_count * slot_duration_min) / avg_delivery_min))


def compute_historical_avg_delivery_min(
    conn: sqlite3.Connection,
    lookback_days: int = 7,
    fallback_min: float = 16.0,
) -> Dict[str, float]:
    """Geçmiş rotalardan (toplam rota süresi / toplam durak sayısı) ortalama teslimat süresini hesaplar."""
    row = conn.execute(
        """
        SELECT
            COALESCE(SUM(r.total_duration_min), 0.0) AS sum_dur,
            COALESCE(SUM(r.total_stops), 0) AS sum_stops,
            COUNT(DISTINCT r.id) AS route_count
        FROM routes r
        JOIN route_plans rp ON rp.id = r.route_plan_id
        WHERE rp.is_approved = 1
          AND rp.plan_date >= date((SELECT MAX(plan_date) FROM route_plans), ?)
        """,
        (f"-{lookback_days} days",),
    ).fetchone()

    sum_stops = int(row["sum_stops"]) if row and row["sum_stops"] else 0
    sum_dur = float(row["sum_dur"]) if row and row["sum_dur"] else 0.0
    if sum_stops <= 0 or sum_dur <= 0:
        return {
            "avg_delivery_min": round(fallback_min, 2),
            "sample_stops": 0,
            "sample_routes": 0,
            "used_fallback": 1.0,
        }
    return {
        "avg_delivery_min": round(sum_dur / sum_stops, 2),
        "sample_stops": sum_stops,
        "sample_routes": int(row["route_count"]),
        "used_fallback": 0.0,
    }


def get_slot_status(
    reserved_count: int,
    capacity: int,
    warning_threshold: float = 0.85,
    is_closed: int = 0,
) -> str:
    """Slotun müşteri ekranındaki durum etiketini belirler."""
    if is_closed or capacity <= 0 or reserved_count >= capacity:
        return "DOLU"
    ratio = reserved_count / capacity
    if ratio >= warning_threshold:
        return "KISITLI"
    return "UYGUN"


def reserve_slot_atomic(db_path: Path | str | None, time_slot_id: int) -> Dict[str, object]:
    """Eş zamanlı (concurrent) slot rezervasyon kontrolü.

    SQLite BEGIN IMMEDIATE kilidi ve atomik koşullu UPDATE sayesinde kapasitesi
    son 1 kalan slota aynı anda gelen iki istekten yalnızca biri başarılı olur.
    """
    conn = get_connection(db_path, timeout=20.0)
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            """
            UPDATE time_slots
            SET reserved_count = reserved_count + 1
            WHERE id = ?
              AND is_closed = 0
              AND reserved_count < capacity
            """,
            (time_slot_id,),
        )
        if cur.rowcount != 1:
            conn.execute("ROLLBACK")
            raise SlotCapacityExceededError(
                "Seçilen zaman dilimi kapasitesi dolmuştur veya kapatılmıştır."
            )
        slot_row = conn.execute(
            "SELECT id, slot_date, slot_label, capacity, reserved_count, price_adjustment_tl FROM time_slots WHERE id = ?",
            (time_slot_id,),
        ).fetchone()
        conn.execute("COMMIT")
        return dict(slot_row)
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def recalculate_future_slot_capacities(
    conn: sqlite3.Connection,
    target_date: Optional[str] = None,
) -> Dict[str, object]:
    """Haftalık ortalama teslimat süresinden dinamik slot kapasitesini hesaplar ve uygular."""
    params = load_parameters(conn)
    active_vehicles = int(
        conn.execute("SELECT COUNT(*) AS cnt FROM vehicles WHERE is_active = 1").fetchone()["cnt"]
    )
    hist = compute_historical_avg_delivery_min(
        conn,
        lookback_days=7,
        fallback_min=params.get("default_avg_delivery_min", 16.0),
    )
    avg_min = hist["avg_delivery_min"]
    recommended = calculate_recommended_slot_capacity(active_vehicles, 120.0, avg_min)

    if target_date:
        slots = conn.execute(
            "SELECT id, reserved_count FROM time_slots WHERE slot_date >= ?",
            (target_date,),
        ).fetchall()
    else:
        max_date = conn.execute("SELECT MAX(slot_date) AS md FROM time_slots").fetchone()["md"]
        slots = conn.execute(
            "SELECT id, reserved_count FROM time_slots WHERE slot_date = ?",
            (max_date,),
        ).fetchall()

    updated = 0
    for s in slots:
        safe_cap = max(recommended, int(s["reserved_count"]))
        conn.execute("UPDATE time_slots SET capacity = ? WHERE id = ?", (safe_cap, s["id"]))
        updated += 1

    return {
        "active_vehicles": active_vehicles,
        "slot_duration_min": 120,
        "avg_delivery_min": avg_min,
        "recommended_capacity": recommended,
        "updated_slots": updated,
        "history_stats": hist,
    }


def get_slot_heatmap(
    conn: sqlite3.Connection,
    days: int = 14,
) -> Dict[str, object]:
    """Gün x Slot doluluk ısı haritası matrisini döndürür."""
    params = load_parameters(conn)
    warn_thr = params.get("slot_warning_threshold", 0.85)
    rows = conn.execute(
        """
        SELECT id, slot_date, slot_label, wave_label, start_min, end_min,
               capacity, reserved_count, price_adjustment_tl, is_closed
        FROM time_slots
        WHERE slot_date >= date((SELECT MAX(slot_date) FROM time_slots), ?)
        ORDER BY slot_date ASC, start_min ASC
        """,
        (f"-{days - 1} days",),
    ).fetchall()

    by_date: Dict[str, List[Dict[str, object]]] = {}
    slot_labels: List[str] = []
    for r in rows:
        cap = int(r["capacity"])
        res = int(r["reserved_count"])
        pct = round((res / cap) * 100.0, 1) if cap > 0 else 100.0
        status = get_slot_status(res, cap, warn_thr, int(r["is_closed"]))
        if r["slot_label"] not in slot_labels:
            slot_labels.append(r["slot_label"])
        by_date.setdefault(r["slot_date"], []).append(
            {
                "id": r["id"],
                "slot_date": r["slot_date"],
                "slot_label": r["slot_label"],
                "wave_label": r["wave_label"],
                "capacity": cap,
                "reserved_count": res,
                "remaining": max(0, cap - res),
                "utilization_pct": pct,
                "status": status,
                "price_adjustment_tl": float(r["price_adjustment_tl"]),
                "is_closed": int(r["is_closed"]),
            }
        )

    return {
        "warning_threshold_pct": round(warn_thr * 100.0, 1),
        "slot_labels": slot_labels,
        "dates": sorted(by_date.keys()),
        "rows": by_date,
    }
