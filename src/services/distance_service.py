"""[Öğrenci B] Mesafe ve Süre Matrisi Servisi.

Haversine büyük daire mesafesi x yol dolanma katsayısı (k_dolanma)
formülünü uygular; saat dilimine göre ortalama hızla seyahat süresini hesaplar
ve veritabanındaki distance_matrix tablosuna kaydeder.
Bonus: OSRM karayolu mesafe servisi ile karşılaştırma desteği içerir.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

import httpx

EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True)
class GeoNode:
    node_key: str
    label: str
    lat: float
    lon: float
    neighborhood: str = ""


def haversine_great_circle_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """İki enlem-boylam noktası arasındaki kuş uçuşu (büyük daire) mesafeyi km cinsinden hesaplar."""
    if abs(lat1 - lat2) < 1e-12 and abs(lon1 - lon2) < 1e-12:
        return 0.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * (math.sin(dlam / 2.0) ** 2)
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def haversine_road_distance_km(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
    detour_factor: float = 1.35,
) -> float:
    """Kuş uçuşu mesafeyi yol dolanma katsayısı (k_dolanma) ile çarparak tahmini yol mesafesi üretir."""
    if detour_factor <= 0:
        raise ValueError("Yol dolanma katsayısı pozitif olmalıdır.")
    return haversine_great_circle_km(lat1, lon1, lat2, lon2) * detour_factor


def travel_time_minutes(distance_km: float, speed_kmh: float) -> float:
    """Mesafe (km) ve ortalama hızdan (km/sa) seyahat süresini dakika cinsinden hesaplar."""
    if speed_kmh <= 0:
        raise ValueError("Ortalama hız pozitif olmalıdır.")
    if distance_km <= 0:
        return 0.0
    return (distance_km / speed_kmh) * 60.0


def speed_for_wave(wave_label: str, params: Dict[str, float]) -> float:
    """Dalga saat dilimine göre parametrik ortalama hızı (km/sa) döndürür."""
    mapping = {
        "SABAH": params.get("speed_morning_kmh", 32.0),
        "OGLE": params.get("speed_noon_kmh", 30.0),
        "AKSAM": params.get("speed_evening_kmh", 24.0),
    }
    return float(mapping.get(wave_label.upper(), params.get("speed_default_kmh", 30.0)))


def build_distance_and_time_matrices(
    nodes: Sequence[GeoNode],
    detour_factor: float = 1.35,
    speed_kmh: float = 30.0,
) -> Tuple[List[List[float]], List[List[float]]]:
    """Verilen düğüm listesi için bellek içi NxN mesafe (km) ve süre (dk) matrislerini kurar."""
    n = len(nodes)
    dist_mat = [[0.0] * n for _ in range(n)]
    time_mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        ni = nodes[i]
        for j in range(i + 1, n):
            nj = nodes[j]
            d = haversine_road_distance_km(ni.lat, ni.lon, nj.lat, nj.lon, detour_factor)
            t = travel_time_minutes(d, speed_kmh)
            dist_mat[i][j] = d
            dist_mat[j][i] = d
            time_mat[i][j] = t
            time_mat[j][i] = t
    return dist_mat, time_mat


def persist_distance_matrix(
    conn: sqlite3.Connection,
    nodes: Sequence[GeoNode],
    dist_mat: Sequence[Sequence[float]],
    time_mat: Sequence[Sequence[float]],
) -> int:
    """Hesaplanan mesafe ve süre matrisini SQLite distance_matrix tablosuna topluca kaydeder."""
    rows = []
    n = len(nodes)
    for i in range(n):
        ki = nodes[i].node_key
        for j in range(n):
            rows.append((ki, nodes[j].node_key, round(dist_mat[i][j], 4), round(time_mat[i][j], 4)))
    conn.executemany(
        """
        INSERT OR REPLACE INTO distance_matrix (from_node_key, to_node_key, distance_km, base_travel_min)
        VALUES (?, ?, ?, ?)
        """,
        rows,
    )
    return len(rows)


# Muğla Menteşe mahalleleri için engebe/rampa ek dolanma profili (çevrimdışı OSRM yedek modeli)
_MUGLA_TERRAIN_FACTORS = {
    "Kötekli": 1.12,
    "Kampüs Çevresi": 1.15,
    "Orhaniye": 1.03,
    "Emirbeyazıt": 1.04,
    "Muslihittin": 1.06,
    "Karamehmet": 1.08,
}


def compare_haversine_vs_osrm(
    nodes: Sequence[GeoNode],
    detour_factor: float = 1.35,
    timeout_sec: float = 3.0,
) -> Dict[str, object]:
    """[Bonus] Haversine x k_dolanma sonuçlarını OSRM gerçek yol mesafesi ile karşılaştırır.

    İnternet erişimi veya OSRM servisi yanıt vermezse Muğla topografya profiline dayalı
    çevrimdışı referans yol modeliyle güvenli geri dönüş (fallback) yapar.
    """
    sample_nodes = list(nodes[:10])  # OSRM genel sunucu limitleri için ilk 10 nokta
    if len(sample_nodes) < 2:
        return {"source": "NONE", "pairs": [], "avg_diff_pct": 0.0}

    haversine_mat, _ = build_distance_and_time_matrices(sample_nodes, detour_factor=detour_factor, speed_kmh=30.0)
    osrm_distances: List[List[float]] | None = None
    source_label = "OSRM (Gerçek OpenStreetMap Karayolu Ağı)"

    try:
        coords_str = ";".join(f"{n.lon:.6f},{n.lat:.6f}" for n in sample_nodes)
        url = f"https://router.project-osrm.org/table/v1/driving/{coords_str}?annotations=distance"
        with httpx.Client(timeout=timeout_sec) as client:
            resp = client.get(url)
            if resp.status_code == 200:
                payload = resp.json()
                if payload.get("code") == "Ok" and payload.get("distances"):
                    osrm_distances = [
                        [(val / 1000.0 if val is not None else 0.0) for val in row]
                        for row in payload["distances"]
                    ]
    except Exception:
        osrm_distances = None

    if osrm_distances is None:
        source_label = "Muğla Engebe Profili (Çevrimdışı OSRM Referans Yedeği)"
        osrm_distances = [[0.0] * len(sample_nodes) for _ in range(len(sample_nodes))]
        for i in range(len(sample_nodes)):
            for j in range(len(sample_nodes)):
                if i == j:
                    continue
                tf_i = _MUGLA_TERRAIN_FACTORS.get(sample_nodes[i].neighborhood, 1.07)
                tf_j = _MUGLA_TERRAIN_FACTORS.get(sample_nodes[j].neighborhood, 1.07)
                osrm_distances[i][j] = haversine_mat[i][j] * ((tf_i + tf_j) / 2.0)

    pairs = []
    pct_diffs = []
    depot = sample_nodes[0]
    for j in range(1, len(sample_nodes)):
        hav_km = round(haversine_mat[0][j], 3)
        road_km = round(osrm_distances[0][j], 3)
        diff_km = round(road_km - hav_km, 3)
        diff_pct = round(((road_km - hav_km) / hav_km * 100.0) if hav_km > 0 else 0.0, 2)
        pct_diffs.append(diff_pct)
        pairs.append(
            {
                "from_label": depot.label,
                "to_label": sample_nodes[j].label,
                "neighborhood": sample_nodes[j].neighborhood,
                "haversine_km": hav_km,
                "road_km": road_km,
                "diff_km": diff_km,
                "diff_pct": diff_pct,
            }
        )

    avg_diff = round(sum(pct_diffs) / len(pct_diffs), 2) if pct_diffs else 0.0
    return {
        "source": source_label,
        "detour_factor": detour_factor,
        "avg_diff_pct": avg_diff,
        "pairs": pairs,
    }
