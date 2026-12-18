"""[Öğrenci A] Slot Kapasitesi Formülü ve Eş Zamanlı Rezervasyon Yarış (Concurrency) Testleri."""

from __future__ import annotations

import concurrent.futures
from pathlib import Path

from src.data.db import get_connection, init_database
from src.services.slot_service import (
    SlotCapacityExceededError,
    calculate_recommended_slot_capacity,
    get_slot_status,
    reserve_slot_atomic,
)


def test_slot_capacity_formula_and_warning_thresholds():
    # 6 araç * 120 dk / 16 dk = 45 sipariş/slot
    assert calculate_recommended_slot_capacity(6, 120.0, 16.0) == 45
    assert calculate_recommended_slot_capacity(0, 120.0, 16.0) == 0

    assert get_slot_status(30, 45, 0.85, 0) == "UYGUN"
    assert get_slot_status(39, 45, 0.85, 0) == "KISITLI"  # 39/45 = %86.7 >= %85
    assert get_slot_status(45, 45, 0.85, 0) == "DOLU"
    assert get_slot_status(10, 45, 0.85, 1) == "DOLU"  # Kapalı slot


def test_concurrent_slot_booking_allows_only_one_for_last_spot(tmp_path: Path):
    """Minimum Teknik Gereksinim: Kapasitesi dolan slota 10 eş zamanlı istekten yalnızca 1'i yazılabilmeli."""
    db_path = tmp_path / "concurrency_test.db"
    init_database(db_path)
    conn = get_connection(db_path)
    conn.execute(
        """
        INSERT INTO time_slots (slot_date, slot_label, wave_label, start_min, end_min, capacity, reserved_count)
        VALUES ('2026-12-23', '18:00-20:00', 'AKSAM', 1080, 1200, 5, 4)
        """
    )
    slot_id = int(conn.execute("SELECT id FROM time_slots LIMIT 1").fetchone()[0])
    conn.commit()
    conn.close()

    def _book(_idx: int) -> bool:
        try:
            reserve_slot_atomic(db_path, slot_id)
            return True
        except SlotCapacityExceededError:
            return False

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(_book, range(10)))

    assert sum(1 for r in results if r) == 1
    assert sum(1 for r in results if not r) == 9

    conn = get_connection(db_path)
    final_reserved = int(conn.execute("SELECT reserved_count FROM time_slots WHERE id = ?", (slot_id,)).fetchone()[0])
    conn.close()
    assert final_reserved == 5
