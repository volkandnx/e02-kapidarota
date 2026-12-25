"""[Öğrenci A] Sipariş Oluşturma, Sürücü Teslimat Olayları (PoD) ve Otomatik Ertesi Gün Aktarım Servisi."""

from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional

from src.data.db import get_connection, get_db_path
from src.services.slot_service import SlotCapacityExceededError, reserve_slot_atomic
from src.services.vrp_service import minutes_to_hhmm

FAILURE_REASONS = [
    ("MUSTERI_EVDE_YOK", "Müşteri evde/adreste değil"),
    ("ADRES_HATALI", "Adres eksik veya bulunamadı"),
    ("ARAC_GECIKMESI", "Trafik / araç gecikmesi nedeniyle iptal"),
    ("MUSTERI_IPTAL", "Müşteri kapıda teslimatı reddetti"),
    ("SOGUK_ZINCIR_HASAR", "Ürün hasarı / soğuk zincir ihlali"),
]


def create_customer_order(
    db_path: Path | str | None,
    customer_id: int,
    address_id: int,
    time_slot_id: int,
    items: List[Dict[str, int]],
) -> Dict[str, object]:
    """Atomik slot rezervasyonu ile müşteri siparişi ve sipariş satırlarını oluşturur."""
    if not items:
        raise ValueError("Sipariş sepeti boş olamaz.")

    # 1. Eş zamanlılık korumalı slot rezervasyonu
    slot_info = reserve_slot_atomic(db_path, time_slot_id)

    conn = get_connection(db_path)
    try:
        total_boxes = 0.0
        total_weight = 0.0
        basket_amount = 0.0
        requires_cold = 0
        resolved_lines = []

        for item in items:
            pid = int(item["product_id"])
            qty = int(item["quantity"])
            if qty <= 0:
                continue
            prod = conn.execute(
                "SELECT id, box_volume, weight_kg, unit_price, requires_cold FROM products WHERE id = ?",
                (pid,),
            ).fetchone()
            if not prod:
                raise ValueError(f"Ürün bulunamadı: {pid}")
            lb = round(float(prod["box_volume"]) * qty, 3)
            lw = round(float(prod["weight_kg"]) * qty, 3)
            total_boxes += lb
            total_weight += lw
            basket_amount += float(prod["unit_price"]) * qty
            if int(prod["requires_cold"]) == 1:
                requires_cold = 1
            resolved_lines.append((pid, qty, lb, lw))

        if not resolved_lines:
            raise ValueError("Geçerli ürün miktarı giriniz.")

        now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        next_num = int(conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM orders").fetchone()[0])
        order_no = f"KR-{slot_info['slot_date'].replace('-', '')}-{next_num:05d}"

        cur = conn.execute(
            """
            INSERT INTO orders (
                order_no, customer_id, address_id, time_slot_id, order_date,
                total_boxes, total_weight_kg, basket_amount_tl, slot_fee_tl,
                requires_cold, status, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
            """,
            (
                order_no,
                customer_id,
                address_id,
                time_slot_id,
                slot_info["slot_date"],
                round(total_boxes, 3),
                round(total_weight, 3),
                round(basket_amount, 2),
                float(slot_info["price_adjustment_tl"]),
                requires_cold,
                now_iso,
            ),
        )
        order_id = int(cur.lastrowid)
        conn.executemany(
            """
            INSERT INTO order_lines (order_id, product_id, quantity, line_boxes, line_weight_kg)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(order_id, pid, qty, lb, lw) for pid, qty, lb, lw in resolved_lines],
        )
        conn.commit()
        return {
            "order_id": order_id,
            "order_no": order_no,
            "slot_date": slot_info["slot_date"],
            "slot_label": slot_info["slot_label"],
            "total_boxes": round(total_boxes, 3),
            "total_weight_kg": round(total_weight, 3),
            "basket_amount_tl": round(basket_amount, 2),
            "slot_fee_tl": float(slot_info["price_adjustment_tl"]),
            "status": "PENDING",
        }
    except Exception:
        # Sipariş oluşturma başarısız olursa rezerve edilen slotu iade et
        conn.execute(
            "UPDATE time_slots SET reserved_count = MAX(0, reserved_count - 1) WHERE id = ?",
            (time_slot_id,),
        )
        conn.commit()
        raise
    finally:
        conn.close()


def record_delivery_event(
    db_path: Path | str | None,
    order_id: int,
    driver_id: int,
    outcome: str,
    actual_arrival_min: float,
    missing_items_count: int = 0,
    failure_reason: Optional[str] = None,
    proof_signature_svg: Optional[str] = None,
    proof_note: Optional[str] = None,
    auto_reschedule_failed: bool = True,
) -> Dict[str, object]:
    """Sürücü ekranından teslimat olayını kaydeder.

    [Bonus] outcome == 'FAILED' ve auto_reschedule_failed == True ise
    ertesi günün ilk müsait slotuna otomatik olarak yeni teslimat kaydı açar.
    """
    outcome = outcome.upper().strip()
    if outcome not in ("DELIVERED", "PARTIAL", "FAILED"):
        raise ValueError("Geçersiz teslimat sonucu.")
    if outcome == "PARTIAL" and missing_items_count <= 0:
        missing_items_count = 1
    if outcome == "DELIVERED":
        missing_items_count = 0
    if outcome == "FAILED" and not failure_reason:
        failure_reason = "MUSTERI_EVDE_YOK"

    conn = get_connection(db_path)
    try:
        order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if not order:
            raise ValueError("Sipariş bulunamadı.")

        rs = conn.execute(
            """
            SELECT rs.id, rs.planned_arrival_min
            FROM route_stops rs
            JOIN routes r ON r.id = rs.route_id
            JOIN route_plans rp ON rp.id = r.route_plan_id
            WHERE rs.order_id = ?
            ORDER BY rp.id DESC
            LIMIT 1
            """,
            (order_id,),
        ).fetchone()
        route_stop_id = int(rs["id"]) if rs else None

        prev_attempts = int(
            conn.execute(
                "SELECT COUNT(*) FROM delivery_events WHERE order_id = ?",
                (order_id,),
            ).fetchone()[0]
        )
        attempt_no = prev_attempts + 1
        now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        rescheduled_order_id: Optional[int] = None
        rescheduled_info: Optional[Dict[str, object]] = None

        if outcome == "FAILED" and auto_reschedule_failed:
            next_day = (
                datetime.date.fromisoformat(order["order_date"]) + datetime.timedelta(days=1)
            ).isoformat()
            # Ertesi günün ilk müsait slotunu bul; yoksa otomatik 10:00-12:00 oluştur
            next_slot = conn.execute(
                """
                SELECT id, slot_date, slot_label, start_min, end_min
                FROM time_slots
                WHERE slot_date = ? AND is_closed = 0 AND reserved_count < capacity
                ORDER BY start_min ASC
                LIMIT 1
                """,
                (next_day,),
            ).fetchone()
            if not next_slot:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO time_slots
                        (slot_date, slot_label, wave_label, start_min, end_min, capacity, reserved_count, price_adjustment_tl)
                    VALUES (?, '10:00-12:00', 'SABAH', 600, 720, 45, 0, -15.0)
                    """,
                    (next_day,),
                )
                conn.commit()
                next_slot = conn.execute(
                    "SELECT id, slot_date, slot_label FROM time_slots WHERE slot_date = ? ORDER BY start_min ASC LIMIT 1",
                    (next_day,),
                ).fetchone()

            if next_slot:
                try:
                    conn.commit()
                    reserve_slot_atomic(db_path, int(next_slot["id"]))
                    new_no = f"{order['order_no']}-R{attempt_no}"
                    cur_new = conn.execute(
                        """
                        INSERT INTO orders (
                            order_no, customer_id, address_id, time_slot_id, order_date,
                            total_boxes, total_weight_kg, basket_amount_tl, slot_fee_tl,
                            requires_cold, status, rescheduled_from_order_id, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.0, ?, 'PENDING', ?, ?)
                        """,
                        (
                            new_no,
                            order["customer_id"],
                            order["address_id"],
                            int(next_slot["id"]),
                            next_slot["slot_date"],
                            order["total_boxes"],
                            order["total_weight_kg"],
                            order["basket_amount_tl"],
                            order["requires_cold"],
                            order_id,
                            now_iso,
                        ),
                    )
                    rescheduled_order_id = int(cur_new.lastrowid)
                    rescheduled_info = {
                        "new_order_id": rescheduled_order_id,
                        "new_order_no": new_no,
                        "slot_date": next_slot["slot_date"],
                        "slot_label": next_slot["slot_label"],
                    }
                except SlotCapacityExceededError:
                    rescheduled_order_id = None

        cur = conn.execute(
            """
            INSERT INTO delivery_events (
                order_id, route_stop_id, driver_id, attempt_number, event_timestamp,
                actual_arrival_min, outcome, missing_items_count, failure_reason,
                proof_signature_svg, proof_note, rescheduled_order_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                route_stop_id,
                driver_id,
                attempt_no,
                now_iso,
                round(float(actual_arrival_min), 2),
                outcome,
                int(missing_items_count),
                failure_reason,
                proof_signature_svg,
                proof_note,
                rescheduled_order_id,
            ),
        )
        new_status = "RESCHEDULED" if (outcome == "FAILED" and rescheduled_order_id) else outcome
        conn.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))
        conn.commit()

        return {
            "event_id": int(cur.lastrowid),
            "order_id": order_id,
            "outcome": outcome,
            "new_order_status": new_status,
            "actual_arrival_hhmm": minutes_to_hhmm(actual_arrival_min),
            "rescheduled": rescheduled_info,
        }
    finally:
        conn.close()


def get_customer_orders_with_eta(
    conn: sqlite3.Connection,
    customer_id: Optional[int] = None,
    order_date: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Müşterinin kendi siparişlerini (veya Yönetici/Dispeçer için günün tüm siparişlerini) ve ETA bildirimini döndürür."""
    if customer_id is not None:
        where_sql = "WHERE o.customer_id = ?"
        where_arg: object = customer_id
    else:
        where_sql = "WHERE o.order_date = ?"
        where_arg = order_date or conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]

    rows = conn.execute(
        f"""
        SELECT o.id, o.order_no, o.order_date, o.total_boxes, o.total_weight_kg,
               o.basket_amount_tl, o.slot_fee_tl, o.status, o.created_at,
               c.alias_name AS customer_name,
               ts.slot_label, ts.start_min, ts.end_min,
               a.neighborhood, a.street_label,
               rs.stop_sequence, rs.planned_arrival_min,
               v.plate_code, d.alias_name AS driver_name,
               de.outcome AS last_outcome, de.actual_arrival_min,
               de.proof_signature_svg, de.failure_reason, de.rescheduled_order_id
        FROM orders o
        JOIN customers c ON c.id = o.customer_id
        JOIN time_slots ts ON ts.id = o.time_slot_id
        JOIN addresses a ON a.id = o.address_id
        LEFT JOIN route_stops rs ON rs.id = (
            SELECT rs2.id FROM route_stops rs2
            JOIN routes r2 ON r2.id = rs2.route_id
            JOIN route_plans rp2 ON rp2.id = r2.route_plan_id
            WHERE rs2.order_id = o.id
            ORDER BY rp2.is_approved DESC, rp2.id DESC
            LIMIT 1
        )
        LEFT JOIN routes r ON r.id = rs.route_id
        LEFT JOIN vehicles v ON v.id = r.vehicle_id
        LEFT JOIN drivers d ON d.id = r.driver_id
        LEFT JOIN delivery_events de ON de.id = (
            SELECT MAX(id) FROM delivery_events WHERE order_id = o.id
        )
        {where_sql}
        ORDER BY o.order_date DESC, o.id DESC
        LIMIT 30
        """,
        (where_arg,),
    ).fetchall()

    result = []
    for r in rows:
        eta_banner = None
        if r["status"] in ("PLANNED", "IN_TRANSIT") and r["planned_arrival_min"] is not None:
            eta_str = minutes_to_hhmm(float(r["planned_arrival_min"]))
            eta_banner = (
                f"Sürücü yolda ({r['driver_name']} · {r['plate_code']}), "
                f"tahmini varış {eta_str} ({r['stop_sequence']}. durak)"
            )
        result.append(
            {
                "id": r["id"],
                "order_no": r["order_no"],
                "customer_name": r["customer_name"],
                "order_date": r["order_date"],
                "slot_label": r["slot_label"],
                "neighborhood": r["neighborhood"],
                "street_label": r["street_label"],
                "total_boxes": r["total_boxes"],
                "total_weight_kg": r["total_weight_kg"],
                "basket_amount_tl": r["basket_amount_tl"],
                "slot_fee_tl": r["slot_fee_tl"],
                "status": r["status"],
                "eta_notification": eta_banner,
                "planned_arrival_hhmm": (
                    minutes_to_hhmm(float(r["planned_arrival_min"]))
                    if r["planned_arrival_min"] is not None
                    else None
                ),
                "actual_arrival_hhmm": (
                    minutes_to_hhmm(float(r["actual_arrival_min"]))
                    if r["actual_arrival_min"] is not None
                    else None
                ),
                "has_signature": bool(r["proof_signature_svg"]),
                "failure_reason": r["failure_reason"],
            }
        )
    return result
