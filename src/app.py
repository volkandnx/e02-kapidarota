"""KapıdaRota (E02) FastAPI Web Uygulaması ve API Katmanı."""

from __future__ import annotations

import concurrent.futures
import csv
import datetime
import io
import json
import secrets
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Cookie, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from data.seed_generator import SLOTS_SPEC, generate_seed_database, persist_solution
from src.data.db import (
    PROJECT_ROOT,
    db_session,
    get_connection,
    get_db_path,
    hash_password,
    load_parameters,
)
from src.services.analytics_service import query_delivery_performance, query_fleet_usage_report
from src.services.csv_import_service import parse_and_solve_csv
from src.services.delivery_service import (
    FAILURE_REASONS,
    create_customer_order,
    get_customer_orders_with_eta,
    record_delivery_event,
)
from src.services.distance_service import (
    GeoNode,
    build_distance_and_time_matrices,
    compare_haversine_vs_osrm,
    persist_distance_matrix,
    speed_for_wave,
)
from src.services.ortools_service import ORTOOLS_AVAILABLE, solve_with_ortools
from src.services.scenario_service import run_scenario_analysis
from src.services.slot_service import (
    SlotCapacityExceededError,
    get_slot_heatmap,
    get_slot_status,
    recalculate_future_slot_capacities,
    reserve_slot_atomic,
)
from src.services.vrp_service import (
    StopInput,
    VehicleInput,
    evaluate_route_schedule,
    minutes_to_hhmm,
    solve_clarke_wright,
    solve_clarke_wright_2opt,
    solve_nearest_neighbour,
)

UI_DIR = Path(__file__).resolve().parent / "ui"
app = FastAPI(title="KapıdaRota – Menteşe Market Son Kilometre Lojistik Sistemi", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(UI_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(UI_DIR / "templates"))

# Basit bellek içi oturum deposu (varsayılan olarak demo Yönetici oturumu da desteklenir)
SESSIONS: Dict[str, Dict[str, Any]] = {}


def _get_default_user() -> Dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, full_name, role, linked_customer_id, linked_driver_id FROM users WHERE username = 'yonetici'"
        ).fetchone()
        return dict(row) if row else {
            "id": 0,
            "username": "yonetici",
            "full_name": "Volkan DENİZ (Yönetici)",
            "role": "MANAGER",
            "linked_customer_id": None,
            "linked_driver_id": None,
        }


def get_current_user(session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    if session_token and session_token in SESSIONS:
        return SESSIONS[session_token]
    return _get_default_user()


def require_roles(user: Dict[str, Any], allowed: tuple[str, ...]) -> None:
    if user["role"] not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Bu işlem için yetkiniz yok. Gerekli roller: {', '.join(allowed)}",
        )


# -------------------- Pydantic Modelleri --------------------


class LoginRequest(BaseModel):
    username: str
    password: str


class RoleSwitchRequest(BaseModel):
    username: str


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1)


class CreateOrderRequest(BaseModel):
    address_id: Optional[int] = None
    custom_customer_name: Optional[str] = None
    custom_neighborhood: Optional[str] = None
    custom_street: Optional[str] = None
    custom_lat: Optional[float] = None
    custom_lon: Optional[float] = None
    time_slot_id: int
    items: List[OrderItemIn]


class UpdateSlotRequest(BaseModel):
    capacity: int = Field(ge=0)
    price_adjustment_tl: float = 0.0
    is_closed: int = Field(default=0, ge=0, le=1)


class VehicleIn(BaseModel):
    plate_code: str
    model_label: str
    capacity_boxes: float = Field(gt=0)
    capacity_weight_kg: float = Field(gt=0)
    cost_per_km: float = Field(ge=0)
    daily_fixed_cost: float = Field(ge=0)
    is_refrigerated: int = 1
    is_active: int = 1


class DriverIn(BaseModel):
    code: str
    alias_name: str
    hourly_wage: float = Field(ge=0)
    shift_type: str = "TAM_GUN"
    assigned_vehicle_id: Optional[int] = None
    is_active: int = 1


class DepotUpdateIn(BaseModel):
    name: str
    neighborhood: str
    lat: float
    lon: float
    address_text: str


class RunVRPRequest(BaseModel):
    plan_date: str
    wave_label: str = "SABAH"  # SABAH | OGLE | AKSAM | TUM_GUN
    algorithms: List[str] = Field(default_factory=lambda: ["NN", "CW", "CW_2OPT"])
    include_ortools: bool = False


class MoveStopRequest(BaseModel):
    order_id: int
    source_route_id: int
    target_route_id: int
    target_position: int = Field(ge=1)


class AssignRouteRequest(BaseModel):
    vehicle_id: int
    driver_id: int


class DriverDeliveryRequest(BaseModel):
    order_id: int
    outcome: str  # DELIVERED | PARTIAL | FAILED
    actual_arrival_min: float
    missing_items_count: int = 0
    failure_reason: Optional[str] = None
    proof_signature_svg: Optional[str] = None
    proof_note: Optional[str] = None
    auto_reschedule_failed: bool = True


class ParametersUpdateRequest(BaseModel):
    updates: Dict[str, float]


class ScenarioRequest(BaseModel):
    evening_shift_rate: Optional[float] = None
    evening_surcharge_tl: Optional[float] = None
    lookback_days: int = Field(default=28, ge=7, le=28)


# -------------------- Ana Sayfa & Kimlik Doğrulama --------------------


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(UI_DIR / "static" / "favicon.svg", media_type="image/svg+xml")


@app.get("/api/auth/me")
def api_me(session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    user = get_current_user(session_token)
    with db_session() as conn:
        demo_users = [
            dict(r)
            for r in conn.execute(
                "SELECT username, full_name, role, linked_customer_id, linked_driver_id FROM users ORDER BY id ASC"
            ).fetchall()
        ]
    return {"user": user, "demo_users": demo_users, "ortools_available": ORTOOLS_AVAILABLE}


@app.post("/api/auth/login")
def api_login(req: LoginRequest, response: Response) -> Dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, full_name, role, linked_customer_id, linked_driver_id FROM users WHERE username = ?",
            (req.username.strip(),),
        ).fetchone()
    if not row or row["password_hash"] != hash_password(req.password):
        raise HTTPException(status_code=401, detail="Kullanıcı adı veya şifre hatalı.")
    token = secrets.token_hex(24)
    user_dict = {k: row[k] for k in ("id", "username", "full_name", "role", "linked_customer_id", "linked_driver_id")}
    SESSIONS[token] = user_dict
    response.set_cookie("session_token", token, httponly=True, samesite="lax")
    return {"user": user_dict}


@app.post("/api/auth/switch-role")
def api_switch_role(req: RoleSwitchRequest, response: Response) -> Dict[str, Any]:
    """Sunum ve canlı demo sırasında 4 rol arasında hızlı geçiş sağlar."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, full_name, role, linked_customer_id, linked_driver_id FROM users WHERE username = ?",
            (req.username.strip(),),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Kullanıcı bulunamadı.")
    token = secrets.token_hex(24)
    user_dict = dict(row)
    SESSIONS[token] = user_dict
    response.set_cookie("session_token", token, httponly=True, samesite="lax")
    return {"user": user_dict}


# -------------------- 10. Dashboard / 8 Zorunlu KPI --------------------


@app.get("/api/dashboard")
def api_dashboard(target_date: Optional[str] = None) -> Dict[str, Any]:
    with db_session() as conn:
        if not target_date:
            target_date = conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]

        # 1. Bugünkü sipariş sayısı ve slotlara göre dağılım
        slot_dist = [
            dict(r)
            for r in conn.execute(
                """
                SELECT ts.id, ts.slot_label, ts.wave_label, ts.capacity, ts.reserved_count,
                       ts.price_adjustment_tl, ts.is_closed
                FROM time_slots ts
                WHERE ts.slot_date = ?
                ORDER BY ts.start_min ASC
                """,
                (target_date,),
            ).fetchall()
        ]
        today_orders = sum(int(s["reserved_count"]) for s in slot_dist)

        # 2, 3, 4. Bugün onaylı rotalardan toplam km, araç sayısı, doluluk ve sipariş başı maliyet
        plan_agg = conn.execute(
            """
            SELECT COALESCE(SUM(total_km), 0) AS total_km,
                   COALESCE(MAX(vehicles_used), 0) AS vehicles_used,
                   COALESCE(AVG(avg_utilization), 0) AS avg_util,
                   COALESCE(SUM(total_cost_tl), 0) AS total_cost,
                   COALESCE(SUM(total_orders), 0) AS planned_orders,
                   COALESCE(SUM(tw_violations), 0) AS tw_violations
            FROM route_plans
            WHERE plan_date = ? AND is_approved = 1
            """,
            (target_date,),
        ).fetchone()
        planned_orders = int(plan_agg["planned_orders"] or 0)
        total_cost = float(plan_agg["total_cost"] or 0.0)
        cost_per_order = round(total_cost / planned_orders, 2) if planned_orders > 0 else 0.0

        # 5, 6, 7. Son 7 gün OTIF, zamanında, ilk deneme başarısı, ortalama varış sapması
        start_7 = conn.execute("SELECT date(?, '-7 days')", (target_date,)).fetchone()[0]
        perf_7 = query_delivery_performance(conn, start_date=start_7, end_date=target_date)["summary"]

        # 8. Canlı rota durumu: bugünkü tamamlanan / kalan durak
        live_rows = conn.execute(
            """
            SELECT o.status, COUNT(*) AS cnt
            FROM orders o
            WHERE o.order_date = ?
            GROUP BY o.status
            """,
            (target_date,),
        ).fetchall()
        status_map = {r["status"]: int(r["cnt"]) for r in live_rows}
        completed_stops = (
            status_map.get("DELIVERED", 0)
            + status_map.get("PARTIAL", 0)
            + status_map.get("FAILED", 0)
            + status_map.get("RESCHEDULED", 0)
        )
        remaining_stops = status_map.get("PENDING", 0) + status_map.get("PLANNED", 0) + status_map.get("IN_TRANSIT", 0)

        heatmap = get_slot_heatmap(conn, days=7)
        available_dates = [
            r[0] for r in conn.execute("SELECT DISTINCT slot_date FROM time_slots ORDER BY slot_date DESC LIMIT 30").fetchall()
        ]

        return {
            "target_date": target_date,
            "available_dates": available_dates,
            "kpis": {
                "today_orders": today_orders,
                "planned_total_km": round(float(plan_agg["total_km"] or 0.0), 2),
                "vehicles_used": int(plan_agg["vehicles_used"] or 0),
                "avg_utilization_pct": round(float(plan_agg["avg_util"] or 0.0) * 100.0, 1),
                "cost_per_order_tl": cost_per_order,
                "otif_7d_pct": perf_7["otif_rate_pct"],
                "on_time_7d_pct": perf_7["on_time_rate_pct"],
                "first_attempt_7d_pct": perf_7["first_attempt_success_rate_pct"],
                "avg_arrival_deviation_min": perf_7["avg_arrival_deviation_min"],
                "completed_stops": completed_stops,
                "remaining_stops": remaining_stops,
                "tw_violations_today": int(plan_agg["tw_violations"] or 0),
            },
            "slot_distribution": slot_dist,
            "heatmap": heatmap,
            "failure_reasons_7d": perf_7["failure_reasons"],
        }


# -------------------- Modül 1: Müşteri Sipariş ve Takip [Öğrenci A] --------------------


@app.get("/api/customer/catalog")
def api_customer_catalog(
    slot_date: Optional[str] = None,
    session_token: Optional[str] = Cookie(default=None),
) -> Dict[str, Any]:
    user = get_current_user(session_token)
    customer_id = user.get("linked_customer_id") or 1
    with db_session() as conn:
        params = load_parameters(conn)
        warn_thr = params.get("slot_warning_threshold", 0.85)
        if not slot_date:
            slot_date = conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]

        products = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id ASC").fetchall()]
        addresses = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM addresses WHERE customer_id = ? ORDER BY is_default DESC, id ASC",
                (customer_id,),
            ).fetchall()
        ]
        raw_slots = conn.execute(
            "SELECT * FROM time_slots WHERE slot_date = ? ORDER BY start_min ASC",
            (slot_date,),
        ).fetchall()
        slots = []
        for s in raw_slots:
            st = get_slot_status(int(s["reserved_count"]), int(s["capacity"]), warn_thr, int(s["is_closed"]))
            slots.append(
                {
                    **dict(s),
                    "remaining": max(0, int(s["capacity"]) - int(s["reserved_count"])),
                    "utilization_pct": round((int(s["reserved_count"]) / int(s["capacity"])) * 100.0, 1)
                    if int(s["capacity"]) > 0
                    else 100.0,
                    "status": st,
                }
            )
        depot = dict(conn.execute("SELECT * FROM depots ORDER BY id ASC LIMIT 1").fetchone())
        orders = get_customer_orders_with_eta(
            conn,
            customer_id=customer_id if user["role"] == "CUSTOMER" else None,
            order_date=slot_date,
        )
        return {
            "customer_id": customer_id,
            "slot_date": slot_date,
            "depot": depot,
            "products": products,
            "addresses": addresses,
            "slots": slots,
            "orders": orders,
        }


@app.post("/api/customer/orders")
def api_create_order(
    req: CreateOrderRequest,
    session_token: Optional[str] = Cookie(default=None),
) -> Dict[str, Any]:
    user = get_current_user(session_token)
    customer_id = user.get("linked_customer_id") or 1
    address_id = req.address_id

    if req.custom_customer_name and req.custom_customer_name.strip():
        with db_session() as conn:
            next_c = int(conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM customers").fetchone()[0])
            c_cur = conn.execute(
                "INSERT INTO customers (code, alias_name, segment) VALUES (?, ?, 'STANDART')",
                (f"OZEL-{next_c:04d}", req.custom_customer_name.strip()),
            )
            customer_id = int(c_cur.lastrowid)
            lat = req.custom_lat if req.custom_lat is not None else 37.1695
            lon = req.custom_lon if req.custom_lon is not None else 28.3765
            nh = req.custom_neighborhood or "Kötekli"
            st = req.custom_street or f"{nh} Mah. (Özel Konum)"
            a_cur = conn.execute(
                "INSERT INTO addresses (customer_id, neighborhood, street_label, lat, lon, is_default) VALUES (?, ?, ?, ?, ?, 1)",
                (customer_id, nh, st, lat, lon),
            )
            address_id = int(a_cur.lastrowid)
    elif not address_id:
        if req.custom_lat is None or req.custom_lon is None:
            raise HTTPException(status_code=400, detail="Kayıtlı bir adres seçin veya haritadan konum işaretleyin.")
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO addresses (customer_id, neighborhood, street_label, lat, lon, is_default)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (
                    customer_id,
                    req.custom_neighborhood or "Orhaniye",
                    req.custom_street or "Haritadan Seçilen Konum",
                    req.custom_lat,
                    req.custom_lon,
                ),
            )
            address_id = int(cur.lastrowid)

    try:
        created = create_customer_order(
            get_db_path(),
            customer_id=customer_id,
            address_id=address_id,
            time_slot_id=req.time_slot_id,
            items=[item.model_dump() for item in req.items],
        )
        return {"ok": True, "order": created}
    except SlotCapacityExceededError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -------------------- Modül 2: Slot Yönetimi ve Isı Haritası [Öğrenci A] --------------------


@app.get("/api/slots/heatmap")
def api_slots_heatmap(days: int = Query(default=14, ge=1, le=29)) -> Dict[str, Any]:
    with db_session() as conn:
        return get_slot_heatmap(conn, days=days)


@app.post("/api/slots/recalculate")
def api_recalculate_slots(session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    user = get_current_user(session_token)
    require_roles(user, ("MANAGER", "DISPATCHER"))
    with db_session() as conn:
        res = recalculate_future_slot_capacities(conn)
        return {"ok": True, **res}


@app.patch("/api/slots/{slot_id}")
def api_update_slot(
    slot_id: int,
    req: UpdateSlotRequest,
    session_token: Optional[str] = Cookie(default=None),
) -> Dict[str, Any]:
    user = get_current_user(session_token)
    require_roles(user, ("MANAGER", "DISPATCHER"))
    with db_session() as conn:
        row = conn.execute("SELECT reserved_count FROM time_slots WHERE id = ?", (slot_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Slot bulunamadı.")
        if req.capacity < int(row["reserved_count"]):
            raise HTTPException(
                status_code=400,
                detail=f"Kapasite mevcut rezervasyon sayısının ({row['reserved_count']}) altına düşürülemez.",
            )
        conn.execute(
            "UPDATE time_slots SET capacity = ?, price_adjustment_tl = ?, is_closed = ? WHERE id = ?",
            (req.capacity, req.price_adjustment_tl, req.is_closed, slot_id),
        )
        return {"ok": True}


@app.post("/api/slots/{slot_id}/concurrency-test")
def api_slot_concurrency_demo(slot_id: int) -> Dict[str, Any]:
    """Savunmada eş zamanlı rezervasyon kilidini canlı kanıtlamak için 8 eş zamanlı iş parçacığı testi."""
    db_path = get_db_path()
    with db_session(db_path) as conn:
        slot = conn.execute("SELECT id, capacity, reserved_count, is_closed FROM time_slots WHERE id = ?", (slot_id,)).fetchone()
        if not slot:
            raise HTTPException(status_code=404, detail="Slot bulunamadı.")
        orig_cap, orig_res, orig_closed = int(slot["capacity"]), int(slot["reserved_count"]), int(slot["is_closed"])
        # Test için son 1 kişilik yer bırak
        test_cap = orig_res + 1
        conn.execute("UPDATE time_slots SET capacity = ?, is_closed = 0 WHERE id = ?", (test_cap, slot_id))

    def _attempt(_i: int) -> bool:
        try:
            reserve_slot_atomic(db_path, slot_id)
            return True
        except SlotCapacityExceededError:
            return False

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_attempt, range(8)))

    # Orijinal slot durumunu geri yükle (canlı veriyi kirletmemek için)
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE time_slots SET capacity = ?, reserved_count = ?, is_closed = ? WHERE id = ?",
            (orig_cap, orig_res, orig_closed, slot_id),
        )

    return {
        "threads_launched": 8,
        "available_spots_before": 1,
        "succeeded": sum(1 for r in results if r),
        "rejected_safely": sum(1 for r in results if not r),
        "passed": sum(1 for r in results if r) == 1,
    }


# -------------------- Modül 3: Araç, Sürücü ve Depo Yönetimi [Öğrenci A] --------------------


@app.get("/api/fleet")
def api_fleet() -> Dict[str, Any]:
    with db_session() as conn:
        depots = [dict(r) for r in conn.execute("SELECT * FROM depots ORDER BY id ASC").fetchall()]
        vehicles = [dict(r) for r in conn.execute("SELECT * FROM vehicles ORDER BY id ASC").fetchall()]
        drivers = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*, v.plate_code AS vehicle_plate
                FROM drivers d
                LEFT JOIN vehicles v ON v.id = d.assigned_vehicle_id
                ORDER BY d.id ASC
                """
            ).fetchall()
        ]
    return {"depots": depots, "vehicles": vehicles, "drivers": drivers}


@app.post("/api/vehicles")
def api_add_vehicle(req: VehicleIn, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    try:
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO vehicles (plate_code, model_label, capacity_boxes, capacity_weight_kg,
                                      cost_per_km, daily_fixed_cost, is_refrigerated, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    req.plate_code.strip(),
                    req.model_label.strip(),
                    req.capacity_boxes,
                    req.capacity_weight_kg,
                    req.cost_per_km,
                    req.daily_fixed_cost,
                    req.is_refrigerated,
                    req.is_active,
                ),
            )
            return {"ok": True, "id": int(cur.lastrowid)}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Bu araç plakası zaten kayıtlı veya değerler geçersiz.")


@app.put("/api/vehicles/{vehicle_id}")
def api_update_vehicle(vehicle_id: int, req: VehicleIn, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    with db_session() as conn:
        conn.execute(
            """
            UPDATE vehicles
            SET plate_code=?, model_label=?, capacity_boxes=?, capacity_weight_kg=?,
                cost_per_km=?, daily_fixed_cost=?, is_refrigerated=?, is_active=?
            WHERE id=?
            """,
            (
                req.plate_code.strip(),
                req.model_label.strip(),
                req.capacity_boxes,
                req.capacity_weight_kg,
                req.cost_per_km,
                req.daily_fixed_cost,
                req.is_refrigerated,
                req.is_active,
                vehicle_id,
            ),
        )
        return {"ok": True}


@app.post("/api/drivers")
def api_add_driver(req: DriverIn, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    try:
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO drivers (code, alias_name, hourly_wage, shift_type, assigned_vehicle_id, is_active)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (req.code.strip(), req.alias_name.strip(), req.hourly_wage, req.shift_type, req.assigned_vehicle_id, req.is_active),
            )
            return {"ok": True, "id": int(cur.lastrowid)}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Bu sürücü kodu zaten kayıtlı veya vardiya bilgisi geçersiz.")


@app.put("/api/depots/{depot_id}")
def api_update_depot(depot_id: int, req: DepotUpdateIn, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    with db_session() as conn:
        conn.execute(
            "UPDATE depots SET name=?, neighborhood=?, lat=?, lon=?, address_text=? WHERE id=?",
            (req.name, req.neighborhood, req.lat, req.lon, req.address_text, depot_id),
        )
        return {"ok": True}


# -------------------- Modül 4, 5, 6: Mesafe Matrisi, Rotalama Motoru ve Harita Düzenleme [Öğrenci B] --------------------


def _load_wave_stops_and_fleet(conn, plan_date: str, wave_label: str):
    depot_row = conn.execute("SELECT * FROM depots ORDER BY id ASC LIMIT 1").fetchone()
    depot = GeoNode(
        f"DEPOT_{depot_row['id']}",
        depot_row["name"],
        float(depot_row["lat"]),
        float(depot_row["lon"]),
        depot_row["neighborhood"],
    )

    if wave_label == "TUM_GUN":
        order_rows = conn.execute(
            """
            SELECT o.id, o.order_no, o.total_boxes, o.total_weight_kg,
                   ts.slot_label, ts.wave_label, ts.start_min, ts.end_min,
                   a.lat, a.lon, a.neighborhood, c.alias_name
            FROM orders o
            JOIN time_slots ts ON ts.id = o.time_slot_id
            JOIN addresses a ON a.id = o.address_id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.order_date = ?
            ORDER BY ts.start_min ASC, o.id ASC
            """,
            (plan_date,),
        ).fetchall()
    else:
        order_rows = conn.execute(
            """
            SELECT o.id, o.order_no, o.total_boxes, o.total_weight_kg,
                   ts.slot_label, ts.wave_label, ts.start_min, ts.end_min,
                   a.lat, a.lon, a.neighborhood, c.alias_name
            FROM orders o
            JOIN time_slots ts ON ts.id = o.time_slot_id
            JOIN addresses a ON a.id = o.address_id
            JOIN customers c ON c.id = o.customer_id
            WHERE o.order_date = ? AND ts.wave_label = ?
            ORDER BY ts.start_min ASC, o.id ASC
            """,
            (plan_date, wave_label),
        ).fetchall()

    nodes = [depot]
    stops: List[StopInput] = []
    for idx, r in enumerate(order_rows, start=1):
        nodes.append(GeoNode(f"ADDR_{r['id']}", r["order_no"], float(r["lat"]), float(r["lon"]), r["neighborhood"]))
        stops.append(
            StopInput(
                order_id=int(r["id"]),
                order_no=r["order_no"],
                node_index=idx,
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                neighborhood=r["neighborhood"],
                customer_label=r["alias_name"],
                boxes=float(r["total_boxes"]),
                weight_kg=float(r["total_weight_kg"]),
                slot_start_min=int(r["start_min"]),
                slot_end_min=int(r["end_min"]),
                slot_label=r["slot_label"],
            )
        )

    veh_rows = conn.execute(
        """
        SELECT v.*, COALESCE(d.id, 1) AS drv_id, COALESCE(d.alias_name, 'Sürücü-01') AS drv_name,
               COALESCE(d.hourly_wage, 185.0) AS drv_wage
        FROM vehicles v
        LEFT JOIN drivers d ON d.assigned_vehicle_id = v.id AND d.is_active = 1
        WHERE v.is_active = 1
        ORDER BY v.capacity_boxes DESC, v.id ASC
        """
    ).fetchall()
    vehicles = [
        VehicleInput(
            vehicle_id=int(v["id"]),
            plate_code=v["plate_code"],
            capacity_boxes=float(v["capacity_boxes"]),
            capacity_weight_kg=float(v["capacity_weight_kg"]),
            cost_per_km=float(v["cost_per_km"]),
            daily_fixed_cost=float(v["daily_fixed_cost"]),
            driver_id=int(v["drv_id"]),
            driver_name=v["drv_name"],
            driver_hourly_wage=float(v["drv_wage"]),
        )
        for v in veh_rows
    ]
    return depot, nodes, stops, vehicles


@app.get("/api/distance-matrix")
def api_distance_matrix(
    plan_date: Optional[str] = None,
    wave_label: str = "SABAH",
    limit: int = Query(default=12, ge=2, le=25),
) -> Dict[str, Any]:
    with db_session() as conn:
        params = load_parameters(conn)
        if not plan_date:
            plan_date = conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]
        _depot, nodes, _stops, _vehicles = _load_wave_stops_and_fleet(conn, plan_date, wave_label)
        sub_nodes = nodes[:limit]
        speed = speed_for_wave(wave_label, params)
        detour = params["detour_factor"]
        d_mat, t_mat = build_distance_and_time_matrices(sub_nodes, detour_factor=detour, speed_kmh=speed)
        if len(sub_nodes) > 1:
            persist_distance_matrix(conn, sub_nodes, d_mat, t_mat)
        stored_count = int(conn.execute("SELECT COUNT(*) FROM distance_matrix").fetchone()[0])
        return {
            "plan_date": plan_date,
            "wave_label": wave_label,
            "detour_factor": detour,
            "speed_kmh": speed,
            "stored_pairs_count": stored_count,
            "nodes": [
                {"key": n.node_key, "label": n.label, "neighborhood": n.neighborhood, "lat": n.lat, "lon": n.lon}
                for n in sub_nodes
            ],
            "distance_km": [[round(x, 3) for x in row] for row in d_mat],
            "travel_min": [[round(x, 2) for x in row] for row in t_mat],
        }


@app.get("/api/distance-matrix/osrm-compare")
def api_osrm_compare(plan_date: Optional[str] = None, wave_label: str = "SABAH") -> Dict[str, Any]:
    with db_session() as conn:
        params = load_parameters(conn)
        if not plan_date:
            plan_date = conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]
        _depot, nodes, _stops, _vehicles = _load_wave_stops_and_fleet(conn, plan_date, wave_label)
        return compare_haversine_vs_osrm(nodes[:10], detour_factor=params["detour_factor"])


@app.post("/api/vrp/run")
def api_run_vrp(req: RunVRPRequest, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("DISPATCHER", "MANAGER"))
    with db_session() as conn:
        params = load_parameters(conn)
        _depot, nodes, stops, vehicles = _load_wave_stops_and_fleet(conn, req.plan_date, req.wave_label)
        if not stops:
            raise HTTPException(status_code=400, detail="Seçilen tarih ve dalga için sipariş bulunamadı.")

        speed = speed_for_wave(req.wave_label, params)
        detour = params["detour_factor"]
        d_mat, t_mat = build_distance_and_time_matrices(nodes, detour_factor=detour, speed_kmh=speed)
        persist_distance_matrix(conn, nodes, d_mat, t_mat)

        results = []
        algos = list(req.algorithms)
        if req.include_ortools and ORTOOLS_AVAILABLE and "OR_TOOLS" not in algos:
            algos.append("OR_TOOLS")

        for alg in algos:
            if alg == "NN":
                sol = solve_nearest_neighbour(stops, vehicles, d_mat, t_mat, params)
            elif alg == "CW":
                sol = solve_clarke_wright(stops, vehicles, d_mat, t_mat, params)
            elif alg == "CW_2OPT":
                sol = solve_clarke_wright_2opt(stops, vehicles, d_mat, t_mat, params)
            elif alg == "OR_TOOLS" and ORTOOLS_AVAILABLE:
                sol = solve_with_ortools(stops, vehicles, d_mat, t_mat, params)
            else:
                continue

            plan_id = persist_solution(conn, req.plan_date, req.wave_label, sol, params, is_approved=0)
            results.append(
                {
                    "plan_id": plan_id,
                    "algorithm": sol.algorithm,
                    "total_orders": sol.total_orders,
                    "vehicles_used": sol.vehicles_used,
                    "total_km": sol.total_km,
                    "total_duration_min": sol.total_duration_min,
                    "total_cost_tl": sol.total_cost_tl,
                    "cost_per_order_tl": sol.cost_per_order_tl,
                    "avg_utilization_pct": round(sol.avg_utilization * 100.0, 1),
                    "tw_violations": sol.tw_violations,
                    "solve_time_ms": sol.solve_time_ms,
                    "accepted_2opt_swaps": sol.accepted_2opt_swaps,
                    "blocked_2opt_swaps": sol.blocked_2opt_swaps,
                    "savings_table": sol.savings_table[:15],
                    "rejected_merges": [
                        {
                            "stop_i": rm.stop_i_order_no,
                            "stop_j": rm.stop_j_order_no,
                            "saving_km": rm.saving_km,
                            "reason": rm.reason,
                        }
                        for rm in sol.rejected_merges[:15]
                    ],
                }
            )
        return {"ok": True, "plan_date": req.plan_date, "wave_label": req.wave_label, "comparison": results}


@app.get("/api/vrp/plans")
def api_list_plans(plan_date: Optional[str] = None, wave_label: Optional[str] = None) -> Dict[str, Any]:
    with db_session() as conn:
        if not plan_date:
            plan_date = (
                conn.execute("SELECT MAX(plan_date) FROM route_plans").fetchone()[0]
                or conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]
            )
        where = ["plan_date = ?"]
        qparams: List[Any] = [plan_date]
        if wave_label and wave_label != "ALL":
            where.append("wave_label = ?")
            qparams.append(wave_label)
        plans = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM route_plans WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT 30",
                qparams,
            ).fetchall()
        ]
        return {"plan_date": plan_date, "plans": plans}


@app.get("/api/vrp/plans/{plan_id}")
def api_get_plan_detail(plan_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        plan = conn.execute("SELECT * FROM route_plans WHERE id = ?", (plan_id,)).fetchone()
        if not plan:
            raise HTTPException(status_code=404, detail="Rota planı bulunamadı.")
        depot = dict(conn.execute("SELECT * FROM depots ORDER BY id ASC LIMIT 1").fetchone())
        route_rows = conn.execute(
            """
            SELECT r.*, v.plate_code, v.capacity_boxes, v.capacity_weight_kg,
                   d.alias_name AS driver_name, d.hourly_wage
            FROM routes r
            JOIN vehicles v ON v.id = r.vehicle_id
            JOIN drivers d ON d.id = r.driver_id
            WHERE r.route_plan_id = ?
            ORDER BY r.route_index ASC
            """,
            (plan_id,),
        ).fetchall()

        routes_out = []
        for rr in route_rows:
            stops = conn.execute(
                """
                SELECT rs.*, o.order_no, o.total_boxes, o.total_weight_kg, o.status AS order_status,
                       a.neighborhood, a.street_label, a.lat, a.lon,
                       c.alias_name AS customer_label, ts.slot_label
                FROM route_stops rs
                JOIN orders o ON o.id = rs.order_id
                JOIN addresses a ON a.id = o.address_id
                JOIN customers c ON c.id = o.customer_id
                JOIN time_slots ts ON ts.id = o.time_slot_id
                WHERE rs.route_id = ?
                ORDER BY rs.stop_sequence ASC
                """,
                (rr["id"],),
            ).fetchall()
            routes_out.append(
                {
                    **dict(rr),
                    "utilization_pct": round(float(rr["utilization"]) * 100.0, 1),
                    "stops": [
                        {
                            **dict(st),
                            "planned_arrival_hhmm": minutes_to_hhmm(float(st["planned_arrival_min"])),
                            "planned_departure_hhmm": minutes_to_hhmm(float(st["planned_departure_min"])),
                        }
                        for st in stops
                    ],
                }
            )
        return {"plan": dict(plan), "depot": depot, "routes": routes_out}


@app.post("/api/vrp/plans/{plan_id}/approve")
def api_approve_plan(plan_id: int, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("DISPATCHER", "MANAGER"))
    with db_session() as conn:
        plan = conn.execute("SELECT plan_date, wave_label FROM route_plans WHERE id = ?", (plan_id,)).fetchone()
        if not plan:
            raise HTTPException(status_code=404, detail="Plan bulunamadı.")
        conn.execute(
            "UPDATE route_plans SET is_approved = 0 WHERE plan_date = ? AND wave_label = ?",
            (plan["plan_date"], plan["wave_label"]),
        )
        conn.execute("UPDATE route_plans SET is_approved = 1 WHERE id = ?", (plan_id,))
        conn.execute(
            """
            UPDATE orders SET status = 'PLANNED'
            WHERE id IN (
                SELECT rs.order_id FROM route_stops rs
                JOIN routes r ON r.id = rs.route_id
                WHERE r.route_plan_id = ?
            ) AND status = 'PENDING'
            """,
            (plan_id,),
        )
        assigned = [
            f"{r['alias_name']} ({r['plate_code']} · {r['total_stops']} durak)"
            for r in conn.execute(
                """
                SELECT d.alias_name, v.plate_code, r.total_stops
                FROM routes r
                JOIN drivers d ON d.id = r.driver_id
                JOIN vehicles v ON v.id = r.vehicle_id
                WHERE r.route_plan_id = ?
                ORDER BY r.route_index ASC
                """,
                (plan_id,),
            ).fetchall()
        ]
        return {"ok": True, "approved_plan_id": plan_id, "assigned_drivers": assigned}


def _recalculate_single_route_in_db(conn, route_id: int, params: Dict[str, float]) -> Dict[str, Any]:
    """Elle rota düzenleme sonrası bir rotanın kapasite, zaman penceresi, km ve maliyetini yeniden hesaplar."""
    rr = conn.execute(
        """
        SELECT r.*, rp.wave_label, v.plate_code, v.capacity_boxes, v.capacity_weight_kg,
               v.cost_per_km, v.daily_fixed_cost, d.id AS drv_id, d.alias_name AS drv_name, d.hourly_wage
        FROM routes r
        JOIN route_plans rp ON rp.id = r.route_plan_id
        JOIN vehicles v ON v.id = r.vehicle_id
        JOIN drivers d ON d.id = r.driver_id
        WHERE r.id = ?
        """,
        (route_id,),
    ).fetchone()
    depot_row = conn.execute("SELECT * FROM depots ORDER BY id ASC LIMIT 1").fetchone()
    depot = GeoNode("DEPOT_1", depot_row["name"], float(depot_row["lat"]), float(depot_row["lon"]), depot_row["neighborhood"])

    stop_rows = conn.execute(
        """
        SELECT rs.id AS rs_id, o.id AS order_id, o.order_no, o.total_boxes, o.total_weight_kg,
               a.lat, a.lon, a.neighborhood, c.alias_name, ts.start_min, ts.end_min, ts.slot_label
        FROM route_stops rs
        JOIN orders o ON o.id = rs.order_id
        JOIN addresses a ON a.id = o.address_id
        JOIN customers c ON c.id = o.customer_id
        JOIN time_slots ts ON ts.id = o.time_slot_id
        WHERE rs.route_id = ?
        ORDER BY rs.stop_sequence ASC
        """,
        (route_id,),
    ).fetchall()

    nodes = [depot]
    stops: List[StopInput] = []
    for idx, sr in enumerate(stop_rows, start=1):
        nodes.append(GeoNode(f"ADDR_{sr['order_id']}", sr["order_no"], float(sr["lat"]), float(sr["lon"]), sr["neighborhood"]))
        stops.append(
            StopInput(
                order_id=int(sr["order_id"]),
                order_no=sr["order_no"],
                node_index=idx,
                lat=float(sr["lat"]),
                lon=float(sr["lon"]),
                neighborhood=sr["neighborhood"],
                customer_label=sr["alias_name"],
                boxes=float(sr["total_boxes"]),
                weight_kg=float(sr["total_weight_kg"]),
                slot_start_min=int(sr["start_min"]),
                slot_end_min=int(sr["end_min"]),
                slot_label=sr["slot_label"],
            )
        )

    speed = speed_for_wave(rr["wave_label"], params)
    d_mat, t_mat = build_distance_and_time_matrices(nodes, detour_factor=params["detour_factor"], speed_kmh=speed)
    veh = VehicleInput(
        vehicle_id=int(rr["vehicle_id"]),
        plate_code=rr["plate_code"],
        capacity_boxes=float(rr["capacity_boxes"]),
        capacity_weight_kg=float(rr["capacity_weight_kg"]),
        cost_per_km=float(rr["cost_per_km"]),
        daily_fixed_cost=float(rr["daily_fixed_cost"]),
        driver_id=int(rr["drv_id"]),
        driver_name=rr["drv_name"],
        driver_hourly_wage=float(rr["hourly_wage"]),
    )
    wave_start = float(min((s.slot_start_min for s in stops), default=600))
    ev = evaluate_route_schedule(stops, d_mat, t_mat, veh, wave_start, params, route_index=int(rr["route_index"]))

    conn.execute(
        """
        UPDATE routes
        SET total_stops=?, total_boxes=?, total_weight_kg=?, volume_utilization=?,
            weight_utilization=?, utilization=?, total_km=?, total_duration_min=?,
            total_cost_tl=?, tw_violations=?
        WHERE id=?
        """,
        (
            len(ev.stops),
            ev.total_boxes,
            ev.total_weight_kg,
            ev.volume_utilization,
            ev.weight_utilization,
            ev.utilization,
            ev.total_km,
            ev.total_duration_min,
            ev.total_cost_tl,
            ev.tw_violations,
            route_id,
        ),
    )
    conn.execute("DELETE FROM route_stops WHERE route_id = ?", (route_id,))
    conn.executemany(
        """
        INSERT INTO route_stops (
            route_id, order_id, stop_sequence, distance_from_prev_km,
            travel_from_prev_min, planned_arrival_min, service_min,
            planned_departure_min, slot_start_min, slot_end_min,
            tw_feasible, late_minutes
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                route_id,
                st.order_id,
                st.stop_sequence,
                st.distance_from_prev_km,
                st.travel_from_prev_min,
                st.planned_arrival_min,
                st.service_min,
                st.planned_departure_min,
                st.slot_start_min,
                st.slot_end_min,
                1 if st.tw_feasible else 0,
                st.late_minutes,
            )
            for st in ev.stops
        ],
    )
    return {
        "route_id": route_id,
        "capacity_feasible": ev.capacity_feasible,
        "utilization_pct": round(ev.utilization * 100.0, 1),
        "total_km": ev.total_km,
        "total_cost_tl": ev.total_cost_tl,
        "tw_violations": ev.tw_violations,
    }


@app.post("/api/routes/move-stop")
def api_move_stop(req: MoveStopRequest, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    """Modül 6: Bir durağı başka bir rotaya veya sıraya taşır ve kısıtları anında yeniden kontrol eder."""
    require_roles(get_current_user(session_token), ("DISPATCHER", "MANAGER"))
    with db_session() as conn:
        params = load_parameters(conn)
        src_stops = [
            int(r["order_id"])
            for r in conn.execute(
                "SELECT order_id FROM route_stops WHERE route_id = ? ORDER BY stop_sequence ASC",
                (req.source_route_id,),
            ).fetchall()
        ]
        if req.order_id not in src_stops:
            raise HTTPException(status_code=404, detail="Taşınacak durak kaynak rotada bulunamadı.")

        src_stops.remove(req.order_id)
        if req.source_route_id == req.target_route_id:
            pos = max(0, min(len(src_stops), req.target_position - 1))
            src_stops.insert(pos, req.order_id)
            _rewrite_stop_order_ids(conn, req.source_route_id, src_stops)
            res_target = _recalculate_single_route_in_db(conn, req.source_route_id, params)
            res_src = res_target
        else:
            tgt_stops = [
                int(r["order_id"])
                for r in conn.execute(
                    "SELECT order_id FROM route_stops WHERE route_id = ? ORDER BY stop_sequence ASC",
                    (req.target_route_id,),
                ).fetchall()
            ]
            pos = max(0, min(len(tgt_stops), req.target_position - 1))
            tgt_stops.insert(pos, req.order_id)
            _rewrite_stop_order_ids(conn, req.source_route_id, src_stops)
            _rewrite_stop_order_ids(conn, req.target_route_id, tgt_stops)
            res_src = _recalculate_single_route_in_db(conn, req.source_route_id, params)
            res_target = _recalculate_single_route_in_db(conn, req.target_route_id, params)

        # Üst route_plan özetini güncelle
        plan_id = int(conn.execute("SELECT route_plan_id FROM routes WHERE id = ?", (req.target_route_id,)).fetchone()[0])
        agg = conn.execute(
            """
            SELECT SUM(total_stops) AS ord_cnt, SUM(total_km) AS km, SUM(total_duration_min) AS dur,
                   SUM(total_cost_tl) AS cost, AVG(utilization) AS util, SUM(tw_violations) AS viol
            FROM routes WHERE route_plan_id = ? AND total_stops > 0
            """,
            (plan_id,),
        ).fetchone()
        ord_cnt = int(agg["ord_cnt"] or 0)
        tot_cost = float(agg["cost"] or 0.0)
        conn.execute(
            """
            UPDATE route_plans
            SET total_km=?, total_duration_min=?, total_cost_tl=?, cost_per_order_tl=?,
                avg_utilization=?, tw_violations=?
            WHERE id=?
            """,
            (
                round(float(agg["km"] or 0.0), 3),
                round(float(agg["dur"] or 0.0), 2),
                round(tot_cost, 2),
                round(tot_cost / ord_cnt, 2) if ord_cnt > 0 else 0.0,
                round(float(agg["util"] or 0.0), 4),
                int(agg["viol"] or 0),
                plan_id,
            ),
        )

        warnings = []
        if not res_target["capacity_feasible"]:
            warnings.append("UYARI: Hedef rotada araç kapasitesi (koli veya ağırlık) aşıldı!")
        if res_target["tw_violations"] > 0:
            warnings.append(f"UYARI: Hedef rotada {res_target['tw_violations']} adet zaman penceresi ihlali oluştu!")

        return {
            "ok": True,
            "source_route": res_src,
            "target_route": res_target,
            "warnings": warnings,
        }


def _rewrite_stop_order_ids(conn, route_id: int, order_ids: List[int]) -> None:
    conn.execute("DELETE FROM route_stops WHERE route_id = ?", (route_id,))
    for seq, oid in enumerate(order_ids, start=1):
        conn.execute(
            """
            INSERT INTO route_stops (
                route_id, order_id, stop_sequence, distance_from_prev_km,
                travel_from_prev_min, planned_arrival_min, service_min,
                planned_departure_min, slot_start_min, slot_end_min, tw_feasible, late_minutes
            )
            VALUES (?, ?, ?, 0, 0, 600, 4, 604, 600, 720, 1, 0)
            """,
            (route_id, oid, seq),
        )


@app.patch("/api/routes/{route_id}/assign")
def api_assign_route(route_id: int, req: AssignRouteRequest, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("DISPATCHER", "MANAGER"))
    with db_session() as conn:
        params = load_parameters(conn)
        conn.execute("UPDATE routes SET vehicle_id = ?, driver_id = ? WHERE id = ?", (req.vehicle_id, req.driver_id, route_id))
        res = _recalculate_single_route_in_db(conn, route_id, params)
        return {"ok": True, "route": res}


# -------------------- Modül 7: Sürücü Mobil Ekranı [Öğrenci A] --------------------


@app.get("/api/driver/my-route")
def api_driver_my_route(
    plan_date: Optional[str] = None,
    driver_id_override: Optional[int] = None,
    session_token: Optional[str] = Cookie(default=None),
) -> Dict[str, Any]:
    user = get_current_user(session_token)
    # Rol güvenliği: Sürücü rolü YALNIZCA kendi rotasını görebilir!
    if user["role"] == "DRIVER":
        driver_id = int(user["linked_driver_id"])
    else:
        driver_id = driver_id_override or 1

    with db_session() as conn:
        if not plan_date:
            plan_date = (
                conn.execute("SELECT MAX(plan_date) FROM route_plans WHERE is_approved = 1").fetchone()[0]
                or conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]
            )
        if user["role"] != "DRIVER" and driver_id_override is None:
            active_drv = conn.execute(
                """
                SELECT r.driver_id FROM routes r
                JOIN route_plans rp ON rp.id = r.route_plan_id
                WHERE rp.plan_date = ? AND rp.is_approved = 1
                ORDER BY r.total_stops DESC LIMIT 1
                """,
                (plan_date,),
            ).fetchone()
            if active_drv:
                driver_id = int(active_drv["driver_id"])
        driver = dict(conn.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,)).fetchone())
        route_rows = conn.execute(
            """
            SELECT r.*, rp.wave_label, rp.plan_date, v.plate_code, v.model_label
            FROM routes r
            JOIN route_plans rp ON rp.id = r.route_plan_id
            JOIN vehicles v ON v.id = r.vehicle_id
            WHERE rp.plan_date = ? AND rp.is_approved = 1 AND r.driver_id = ?
            ORDER BY rp.id ASC, r.route_index ASC
            """,
            (plan_date, driver_id),
        ).fetchall()

        routes_data = []
        for rr in route_rows:
            stops = conn.execute(
                """
                SELECT rs.*, o.order_no, o.total_boxes, o.total_weight_kg, o.status AS order_status,
                       o.requires_cold, a.neighborhood, a.street_label, a.lat, a.lon,
                       c.alias_name AS customer_label, ts.slot_label,
                       de.outcome AS delivered_outcome, de.actual_arrival_min, de.failure_reason,
                       de.proof_signature_svg
                FROM route_stops rs
                JOIN orders o ON o.id = rs.order_id
                JOIN addresses a ON a.id = o.address_id
                JOIN customers c ON c.id = o.customer_id
                JOIN time_slots ts ON ts.id = o.time_slot_id
                LEFT JOIN delivery_events de ON de.id = (
                    SELECT MAX(id) FROM delivery_events WHERE order_id = o.id
                )
                WHERE rs.route_id = ?
                ORDER BY rs.stop_sequence ASC
                """,
                (rr["id"],),
            ).fetchall()
            routes_data.append(
                {
                    **dict(rr),
                    "stops": [
                        {
                            **dict(st),
                            "planned_arrival_hhmm": minutes_to_hhmm(float(st["planned_arrival_min"])),
                            "actual_arrival_hhmm": (
                                minutes_to_hhmm(float(st["actual_arrival_min"]))
                                if st["actual_arrival_min"] is not None
                                else None
                            ),
                        }
                        for st in stops
                    ],
                }
            )
        all_drivers = (
            [dict(r) for r in conn.execute("SELECT id, alias_name FROM drivers ORDER BY id ASC").fetchall()]
            if user["role"] != "DRIVER"
            else [driver]
        )
        has_draft_plans = (
            int(conn.execute("SELECT COUNT(*) FROM route_plans WHERE plan_date = ? AND is_approved = 0", (plan_date,)).fetchone()[0])
            > 0
        )
        return {
            "plan_date": plan_date,
            "driver": driver,
            "all_drivers": all_drivers,
            "routes": routes_data,
            "has_draft_plans": has_draft_plans,
            "failure_reasons": [{"code": k, "label": v} for k, v in FAILURE_REASONS],
        }


@app.post("/api/driver/deliver")
def api_driver_deliver(
    req: DriverDeliveryRequest,
    session_token: Optional[str] = Cookie(default=None),
) -> Dict[str, Any]:
    user = get_current_user(session_token)
    require_roles(user, ("DRIVER", "DISPATCHER", "MANAGER"))
    if user["role"] == "DRIVER":
        driver_id = int(user["linked_driver_id"])
    else:
        with db_session() as conn:
            row = conn.execute(
                "SELECT r.driver_id FROM route_stops rs JOIN routes r ON r.id = rs.route_id WHERE rs.order_id = ? ORDER BY rs.id DESC LIMIT 1",
                (req.order_id,),
            ).fetchone()
            driver_id = int(row["driver_id"]) if row else 1
    try:
        res = record_delivery_event(
            get_db_path(),
            order_id=req.order_id,
            driver_id=driver_id,
            outcome=req.outcome,
            actual_arrival_min=req.actual_arrival_min,
            missing_items_count=req.missing_items_count,
            failure_reason=req.failure_reason,
            proof_signature_svg=req.proof_signature_svg,
            proof_note=req.proof_note,
            auto_reschedule_failed=req.auto_reschedule_failed,
        )
        return {"ok": True, "delivery": res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -------------------- Modül 8 & 9: OTIF Analizi ve Senaryo Analizi --------------------


@app.get("/api/analytics/otif")
def api_analytics_otif(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    slot_label: Optional[str] = None,
    driver_id: Optional[int] = None,
    neighborhood: Optional[str] = None,
) -> Dict[str, Any]:
    with db_session() as conn:
        data = query_delivery_performance(
            conn,
            start_date=start_date or None,
            end_date=end_date or None,
            slot_label=slot_label or None,
            driver_id=driver_id,
            neighborhood=neighborhood or None,
        )
        filters = {
            "drivers": [dict(r) for r in conn.execute("SELECT id, alias_name FROM drivers ORDER BY id ASC").fetchall()],
            "neighborhoods": [
                r[0] for r in conn.execute("SELECT DISTINCT neighborhood FROM addresses ORDER BY neighborhood ASC").fetchall()
            ],
            "slots": [
                r[0] for r in conn.execute("SELECT DISTINCT slot_label FROM time_slots ORDER BY start_min ASC").fetchall()
            ],
        }
        return {**data, "filters": filters}


@app.post("/api/scenarios/run")
def api_run_scenarios(req: ScenarioRequest) -> Dict[str, Any]:
    with db_session() as conn:
        return run_scenario_analysis(
            conn,
            evening_shift_rate=req.evening_shift_rate,
            evening_surcharge_tl=req.evening_surcharge_tl,
            lookback_days=req.lookback_days,
        )


# -------------------- 5 Zorunlu Rapor ve CSV Dışa Aktarma --------------------


def _build_report_rows(conn, report_no: int, plan_date: Optional[str] = None) -> tuple[str, List[str], List[Dict[str, Any]]]:
    if not plan_date:
        plan_date = (
            conn.execute("SELECT MAX(plan_date) FROM route_plans").fetchone()[0]
            or conn.execute("SELECT MAX(slot_date) FROM time_slots").fetchone()[0]
        )

    if report_no == 1:
        # Rapor 1: Günlük Rota Planı (Sürücüye verilecek biçimde) [Öğrenci B]
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT rp.plan_date AS Tarih, rp.wave_label AS Dalga, v.plate_code AS Arac,
                       d.alias_name AS Surucu, rs.stop_sequence AS Durak_Sirasi,
                       o.order_no AS Siparis_No, c.alias_name AS Musteri, a.neighborhood AS Mahalle,
                       ts.slot_label AS Slot, o.total_boxes AS Koli, o.total_weight_kg AS Agirlik_kg,
                       rs.planned_arrival_min AS Varis_dk,
                       CASE WHEN rs.tw_feasible = 1 THEN 'UYGUN' ELSE 'IHLAL' END AS Zaman_Penceresi
                FROM route_stops rs
                JOIN routes r ON r.id = rs.route_id
                JOIN route_plans rp ON rp.id = r.route_plan_id
                JOIN vehicles v ON v.id = r.vehicle_id
                JOIN drivers d ON d.id = r.driver_id
                JOIN orders o ON o.id = rs.order_id
                JOIN customers c ON c.id = o.customer_id
                JOIN addresses a ON a.id = o.address_id
                JOIN time_slots ts ON ts.id = o.time_slot_id
                WHERE rp.plan_date = ? AND rp.is_approved = 1
                ORDER BY rp.wave_label, v.plate_code, rs.stop_sequence
                """,
                (plan_date,),
            ).fetchall()
        ]
        for row in rows:
            row["Planlanan_Varis"] = minutes_to_hhmm(float(row.pop("Varis_dk")))
        cols = [
            "Tarih", "Dalga", "Arac", "Surucu", "Durak_Sirasi", "Siparis_No",
            "Musteri", "Mahalle", "Slot", "Planlanan_Varis", "Koli", "Agirlik_kg", "Zaman_Penceresi",
        ]
        return "Rapor 1: Günlük Rota Planı (Sürücü Föyü)", cols, rows

    if report_no == 2:
        # Rapor 2: Yöntem Karşılaştırma Raporu [Öğrenci B]
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT plan_date AS Tarih, wave_label AS Dalga, algorithm AS Yontem,
                       total_orders AS Siparis, vehicles_used AS Arac_Sayisi,
                       ROUND(total_km, 2) AS Toplam_km, ROUND(total_duration_min, 1) AS Toplam_Sure_dk,
                       ROUND(avg_utilization * 100.0, 1) AS Ort_Doluluk_Yuzde,
                       ROUND(total_cost_tl, 2) AS Toplam_Maliyet_TL,
                       ROUND(cost_per_order_tl, 2) AS Siparis_Basi_TL,
                       tw_violations AS ZP_Ihlali, ROUND(solve_time_ms, 2) AS Cozum_ms
                FROM route_plans
                WHERE plan_date = ?
                ORDER BY wave_label, id DESC
                """,
                (plan_date,),
            ).fetchall()
        ]
        cols = [
            "Tarih", "Dalga", "Yontem", "Siparis", "Arac_Sayisi", "Toplam_km",
            "Toplam_Sure_dk", "Ort_Doluluk_Yuzde", "Toplam_Maliyet_TL", "Siparis_Basi_TL", "ZP_Ihlali", "Cozum_ms",
        ]
        return "Rapor 2: Rotalama Yöntemi Karşılaştırma Raporu", cols, rows

    if report_no == 3:
        # Rapor 3: Teslimat Performans Raporu [Öğrenci A]
        perf = query_delivery_performance(conn)
        rows = []
        for label, group_list in (
            ("Slot", perf["by_slot"]),
            ("Sürücü", perf["by_driver"]),
            ("Mahalle", perf["by_neighborhood"]),
        ):
            for item in group_list:
                rows.append(
                    {
                        "Kirilim": label,
                        "Grup": item["group"],
                        "Teslimat_Denemesi": item["attempts"],
                        "Zamaninda_Yuzde": item["on_time_pct"],
                        "Eksiksiz_Yuzde": item["in_full_pct"],
                        "OTIF_Yuzde": item["otif_pct"],
                        "Ilk_Deneme_Basari_Yuzde": item["first_attempt_pct"],
                        "Ort_Varis_Sapmasi_dk": item["avg_dev_min"],
                    }
                )
        cols = [
            "Kirilim", "Grup", "Teslimat_Denemesi", "Zamaninda_Yuzde",
            "Eksiksiz_Yuzde", "OTIF_Yuzde", "Ilk_Deneme_Basari_Yuzde", "Ort_Varis_Sapmasi_dk",
        ]
        return "Rapor 3: Teslimat Performans Raporu (OTIF)", cols, rows

    if report_no == 4:
        # Rapor 4: Filo Kullanım Raporu [Öğrenci A]
        fleet = query_fleet_usage_report(conn)
        rows = [
            {
                "Plaka": f["plate_code"],
                "Model": f["model_label"],
                "Kapasite_Koli": f["capacity_boxes"],
                "Kapasite_kg": f["capacity_weight_kg"],
                "Rota_Sayisi": f["total_routes"],
                "Toplam_Durak": f["total_stops"],
                "Toplam_km": f["total_km"],
                "Calisma_Saati": f["total_duration_hours"],
                "Ort_Doluluk_Yuzde": f["avg_utilization_pct"],
                "Toplam_Maliyet_TL": f["total_cost_tl"],
                "Siparis_Basi_TL": f["cost_per_order_tl"],
            }
            for f in fleet
        ]
        cols = [
            "Plaka", "Model", "Kapasite_Koli", "Kapasite_kg", "Rota_Sayisi",
            "Toplam_Durak", "Toplam_km", "Calisma_Saati", "Ort_Doluluk_Yuzde", "Toplam_Maliyet_TL", "Siparis_Basi_TL",
        ]
        return "Rapor 4: Filo Kullanım ve Maliyet Raporu", cols, rows

    if report_no == 5:
        # Rapor 5: Senaryo Analizi Raporu [Ortak]
        sc = run_scenario_analysis(conn, lookback_days=28)
        rows = []
        for f in sc["fleet_scenarios"]:
            rows.append(
                {
                    "Kategori": "Filo Büyüklüğü",
                    "Senaryo": f["label"],
                    "Siparis": f["total_orders"],
                    "Toplam_km": f["total_km"],
                    "Toplam_Maliyet_TL": f["total_cost_tl"],
                    "Siparis_Basi_TL": f["cost_per_order_tl"],
                    "ZP_Ihlali": f["tw_violations"],
                    "Ort_Doluluk_Yuzde": f["avg_utilization_pct"],
                }
            )
        for p in sc["slot_policy_scenarios"]:
            rows.append(
                {
                    "Kategori": "Slot Politikası",
                    "Senaryo": p["policy"],
                    "Siparis": p["total_orders"],
                    "Toplam_km": p["total_km"],
                    "Toplam_Maliyet_TL": p["total_cost_tl"],
                    "Siparis_Basi_TL": p["cost_per_order_tl"],
                    "ZP_Ihlali": p["tw_violations"],
                    "Ort_Doluluk_Yuzde": p["avg_utilization_pct"],
                }
            )
        cols = [
            "Kategori", "Senaryo", "Siparis", "Toplam_km",
            "Toplam_Maliyet_TL", "Siparis_Basi_TL", "ZP_Ihlali", "Ort_Doluluk_Yuzde",
        ]
        return "Rapor 5: Filo Büyüklüğü ve Slot Politikası Senaryo Raporu", cols, rows

    raise HTTPException(status_code=404, detail="Rapor numarası 1 ile 5 arasında olmalıdır.")


@app.get("/api/reports/{report_no}")
def api_get_report(report_no: int, plan_date: Optional[str] = None) -> Dict[str, Any]:
    with db_session() as conn:
        title, cols, rows = _build_report_rows(conn, report_no, plan_date)
        return {"report_no": report_no, "title": title, "columns": cols, "rows": rows}


@app.get("/api/reports/{report_no}/export.csv")
def api_export_report_csv(report_no: int, plan_date: Optional[str] = None) -> StreamingResponse:
    with db_session() as conn:
        _title, cols, rows = _build_report_rows(conn, report_no, plan_date)
    buf = io.StringIO()
    # Excel Türkçe karakter uyumu için UTF-8 BOM + noktalı virgül
    buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=cols, delimiter=";")
    writer.writeheader()
    for r in rows:
        writer.writerow({c: r.get(c, "") for c in cols})
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=kapidarota_rapor_{report_no}.csv"},
    )


# -------------------- Ayarlar / Dinamik Parametreler & Savunma CSV Yükleyici --------------------


@app.get("/api/parameters")
def api_get_parameters() -> Dict[str, Any]:
    with db_session() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM system_parameters ORDER BY category, key").fetchall()]
        return {"parameters": rows}


@app.put("/api/parameters")
def api_update_parameters(req: ParametersUpdateRequest, session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    with db_session() as conn:
        for key, val in req.updates.items():
            conn.execute("UPDATE system_parameters SET value = ? WHERE key = ?", (float(val), key))
        return {"ok": True, "updated": len(req.updates)}


@app.post("/api/system/reset-empty")
def api_system_reset_empty(session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    """Boş Mod: Tüm siparişleri, rotaları ve teslimatları temizler; 0 sipariş ve bugünün 5 boş slotu ile sıfırdan başlar."""
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    today_str = datetime.date(2026, 12, 23).isoformat()
    with db_session() as conn:
        conn.execute("DELETE FROM delivery_events")
        conn.execute("DELETE FROM route_stops")
        conn.execute("DELETE FROM routes")
        conn.execute("DELETE FROM route_plans")
        conn.execute("DELETE FROM order_lines")
        conn.execute("DELETE FROM orders")
        conn.execute("DELETE FROM distance_matrix")
        conn.execute("DELETE FROM time_slots")
        conn.execute("DELETE FROM addresses WHERE customer_id > 2")
        conn.execute("DELETE FROM customers WHERE id > 2")
        for slabel, wlabel, smin, emin, cap, padj, _w in SLOTS_SPEC:
            conn.execute(
                """
                INSERT INTO time_slots (slot_date, slot_label, wave_label, start_min, end_min, capacity, reserved_count, price_adjustment_tl, is_closed)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, 0)
                """,
                (today_str, slabel, wlabel, smin, emin, cap, padj),
            )
    return {"ok": True, "message": "Boş Mod aktif! Tüm eski sipariş ve rotalar temizlendi; şimdi müşterileri tek tek ekleyebilirsin."}


@app.post("/api/system/restore-demo")
def api_system_restore_demo(session_token: Optional[str] = Cookie(default=None)) -> Dict[str, Any]:
    """4 haftalık sentetik Muğla veri setini tek tıkla geri yükler."""
    require_roles(get_current_user(session_token), ("MANAGER", "DISPATCHER"))
    stats = generate_seed_database(get_db_path())
    return {
        "ok": True,
        "message": f"4 haftalık örnek veri geri yüklendi ({stats['orders']} sipariş, {stats['delivery_events']} teslimat).",
        "stats": stats,
    }


@app.get("/api/csv/sample")
def api_download_sample_csv() -> PlainTextResponse:
    sample_file = PROJECT_ROOT / "data" / "savunma_ornek_6_durak.csv"
    return PlainTextResponse(
        sample_file.read_text(encoding="utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=savunma_ornek_6_durak.csv"},
    )


@app.post("/api/csv/upload")
async def api_upload_csv(
    file: UploadFile = File(...),
    include_ortools: bool = Query(default=True),
) -> Dict[str, Any]:
    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1254", errors="replace")
    with db_session() as conn:
        try:
            return parse_and_solve_csv(text, conn, include_ortools=include_ortools)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"CSV işleme hatası: {exc}")
