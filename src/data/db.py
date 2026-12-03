"""SQLite veritabanı bağlantı ve işlem (transaction) yardımcıları."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "kapidarota.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def get_db_path() -> Path:
    env_path = os.environ.get("KAPIDAROTA_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def hash_password(raw_password: str) -> str:
    return hashlib.sha256(f"kapidarota_salt::{raw_password}".encode("utf-8")).hexdigest()


def get_connection(db_path: Path | str | None = None, timeout: float = 15.0) -> sqlite3.Connection:
    path = Path(db_path) if db_path else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=timeout, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 10000;")
    return conn


@contextmanager
def db_session(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_database(db_path: Path | str | None = None) -> None:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_connection(db_path)
    try:
        conn.executescript(schema_sql)
        conn.commit()
    finally:
        conn.close()


DEFAULT_PARAMETERS: list[tuple[str, float, str, str, str, str]] = [
    (
        "detour_factor",
        1.35,
        "Yol Dolanma Katsayısı (k_dolanma)",
        "çarpan",
        "Mesafe ve Hız",
        "Haversine kuş uçuşu mesafesini gerçek karayolu mesafesine yakınsayan katsayı.",
    ),
    (
        "speed_morning_kmh",
        32.0,
        "Sabah Ortalama Hızı (10:00–14:00)",
        "km/sa",
        "Mesafe ve Hız",
        "Sabah dalgası teslimatlarında ortalama şehir içi hız.",
    ),
    (
        "speed_noon_kmh",
        30.0,
        "Öğle Ortalama Hızı (14:00–18:00)",
        "km/sa",
        "Mesafe ve Hız",
        "Öğle dalgası teslimatlarında ortalama şehir içi hız.",
    ),
    (
        "speed_evening_kmh",
        24.0,
        "Akşam Yoğun Trafik Hızı (18:00–20:00)",
        "km/sa",
        "Mesafe ve Hız",
        "Akşam zirve saatlerinde ortalama hız.",
    ),
    (
        "speed_default_kmh",
        30.0,
        "Varsayılan Ortalama Hız",
        "km/sa",
        "Mesafe ve Hız",
        "Temel mesafe matrisi ve CSV testleri için ortalama hız.",
    ),
    (
        "service_base_min",
        4.0,
        "Durak Başına Sabit Servis Süresi",
        "dk",
        "Rotalama",
        "Park etme, kapıya çıkma ve teslimat onayı için sabit süre.",
    ),
    (
        "service_per_box_min",
        0.5,
        "Koli Başına Ek Servis Süresi",
        "dk/koli",
        "Rotalama",
        "Her ek koli için eklenen indirme/taşıma süresi.",
    ),
    (
        "slot_warning_threshold",
        0.85,
        "Slot Kısıtlı Uyarı Eşiği",
        "oran (0-1)",
        "Slot Yönetimi",
        "Bu doluluk oranı aşıldığında slot müşteriye Kısıtlı uyarısı ile gösterilir.",
    ),
    (
        "default_avg_delivery_min",
        16.0,
        "Varsayılan Ortalama Teslimat Süresi",
        "dk/durak",
        "Slot Yönetimi",
        "Geçmiş rota kaydı yokken slot kapasitesi hesabında kullanılan ortalama süre.",
    ),
    (
        "evening_surcharge_tl",
        29.90,
        "Akşam Slotu Ek Ücreti (18:00–20:00)",
        "TL",
        "Slot Politikası",
        "Zirve saat talebini dengelemek için uygulanan ek teslimat ücreti.",
    ),
    (
        "morning_discount_tl",
        15.00,
        "Sabah Slotu Teşvik İndirimi (10:00–12:00)",
        "TL",
        "Slot Politikası",
        "Boş kalan sabah slotlarına müşteri çekmek için uygulanan indirim.",
    ),
    (
        "evening_shift_rate",
        0.25,
        "Akşam Slotu Kayma Oranı",
        "oran (0-1)",
        "Senaryo Analizi",
        "Akşam ek ücreti uygulandığında önceki slota kayması beklenen müşteri oranı.",
    ),
    (
        "late_penalty_per_min_tl",
        5.0,
        "Gecikme Ceza Katsayısı",
        "TL/dk",
        "Rotalama",
        "Filo yetersizliğinde zaman penceresi aşımı için dakika başı ceza maliyeti.",
    ),
    (
        "reload_turnaround_min",
        15.0,
        "İkinci Sefer Depo Yükleme Süresi",
        "dk",
        "Rotalama",
        "Aynı aracın depoya dönüp ikinci sefere çıkması için gereken hazırlık süresi.",
    ),
]


def load_parameters(conn: sqlite3.Connection) -> Dict[str, float]:
    rows = conn.execute("SELECT key, value FROM system_parameters").fetchall()
    params = {k: v for k, v, *_ in DEFAULT_PARAMETERS}
    for row in rows:
        params[row["key"]] = float(row["value"])
    return params


def ensure_default_parameters(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT OR IGNORE INTO system_parameters (key, value, label, unit, category, description)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        DEFAULT_PARAMETERS,
    )
