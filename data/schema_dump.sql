-- KapıdaRota (E02) Normalize Veritabanı Şeması
-- SQLite 3 | PRAGMA foreign_keys = ON

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS system_parameters (
    key TEXT PRIMARY KEY,
    value REAL NOT NULL,
    label TEXT NOT NULL,
    unit TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS depots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    neighborhood TEXT NOT NULL,
    lat REAL NOT NULL CHECK(lat BETWEEN 36.0 AND 42.5),
    lon REAL NOT NULL CHECK(lon BETWEEN 25.0 AND 45.0),
    address_text TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    alias_name TEXT NOT NULL,
    segment TEXT NOT NULL DEFAULT 'STANDART' CHECK(segment IN ('STANDART', 'KAMPUS', 'AILE', 'KURUMSAL'))
);

CREATE TABLE IF NOT EXISTS addresses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    neighborhood TEXT NOT NULL,
    street_label TEXT NOT NULL,
    lat REAL NOT NULL CHECK(lat BETWEEN 36.0 AND 42.5),
    lon REAL NOT NULL CHECK(lon BETWEEN 25.0 AND 45.0),
    is_default INTEGER NOT NULL DEFAULT 1 CHECK(is_default IN (0, 1)),
    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    box_volume REAL NOT NULL CHECK(box_volume > 0),
    weight_kg REAL NOT NULL CHECK(weight_kg > 0),
    unit_price REAL NOT NULL CHECK(unit_price >= 0),
    requires_cold INTEGER NOT NULL DEFAULT 0 CHECK(requires_cold IN (0, 1))
);

CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate_code TEXT NOT NULL UNIQUE,
    model_label TEXT NOT NULL,
    capacity_boxes REAL NOT NULL CHECK(capacity_boxes > 0),
    capacity_weight_kg REAL NOT NULL CHECK(capacity_weight_kg > 0),
    cost_per_km REAL NOT NULL CHECK(cost_per_km >= 0),
    daily_fixed_cost REAL NOT NULL CHECK(daily_fixed_cost >= 0),
    is_refrigerated INTEGER NOT NULL DEFAULT 1 CHECK(is_refrigerated IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS drivers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    alias_name TEXT NOT NULL,
    hourly_wage REAL NOT NULL CHECK(hourly_wage >= 0),
    shift_type TEXT NOT NULL DEFAULT 'TAM_GUN' CHECK(shift_type IN ('SABAH', 'AKSAM', 'TAM_GUN')),
    assigned_vehicle_id INTEGER NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
    FOREIGN KEY (assigned_vehicle_id) REFERENCES vehicles(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('CUSTOMER', 'DISPATCHER', 'DRIVER', 'MANAGER')),
    linked_customer_id INTEGER NULL,
    linked_driver_id INTEGER NULL,
    FOREIGN KEY (linked_customer_id) REFERENCES customers(id) ON DELETE SET NULL,
    FOREIGN KEY (linked_driver_id) REFERENCES drivers(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS time_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_date TEXT NOT NULL,
    slot_label TEXT NOT NULL,
    wave_label TEXT NOT NULL CHECK(wave_label IN ('SABAH', 'OGLE', 'AKSAM')),
    start_min INTEGER NOT NULL CHECK(start_min >= 0 AND start_min < 1440),
    end_min INTEGER NOT NULL CHECK(end_min > start_min AND end_min <= 1440),
    capacity INTEGER NOT NULL CHECK(capacity >= 0),
    reserved_count INTEGER NOT NULL DEFAULT 0 CHECK(reserved_count >= 0 AND reserved_count <= capacity),
    price_adjustment_tl REAL NOT NULL DEFAULT 0.0,
    is_closed INTEGER NOT NULL DEFAULT 0 CHECK(is_closed IN (0, 1)),
    UNIQUE(slot_date, slot_label)
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL,
    address_id INTEGER NOT NULL,
    time_slot_id INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    total_boxes REAL NOT NULL CHECK(total_boxes > 0),
    total_weight_kg REAL NOT NULL CHECK(total_weight_kg > 0),
    basket_amount_tl REAL NOT NULL DEFAULT 0.0 CHECK(basket_amount_tl >= 0),
    slot_fee_tl REAL NOT NULL DEFAULT 0.0,
    requires_cold INTEGER NOT NULL DEFAULT 0 CHECK(requires_cold IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK(status IN ('PENDING', 'PLANNED', 'IN_TRANSIT', 'DELIVERED', 'PARTIAL', 'FAILED', 'RESCHEDULED')),
    rescheduled_from_order_id INTEGER NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT,
    FOREIGN KEY (address_id) REFERENCES addresses(id) ON DELETE RESTRICT,
    FOREIGN KEY (time_slot_id) REFERENCES time_slots(id) ON DELETE RESTRICT,
    FOREIGN KEY (rescheduled_from_order_id) REFERENCES orders(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS order_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    line_boxes REAL NOT NULL CHECK(line_boxes > 0),
    line_weight_kg REAL NOT NULL CHECK(line_weight_kg > 0),
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS distance_matrix (
    from_node_key TEXT NOT NULL,
    to_node_key TEXT NOT NULL,
    distance_km REAL NOT NULL CHECK(distance_km >= 0),
    base_travel_min REAL NOT NULL CHECK(base_travel_min >= 0),
    PRIMARY KEY (from_node_key, to_node_key)
);

CREATE TABLE IF NOT EXISTS route_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_date TEXT NOT NULL,
    wave_label TEXT NOT NULL,
    algorithm TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    total_orders INTEGER NOT NULL CHECK(total_orders >= 0),
    vehicles_used INTEGER NOT NULL CHECK(vehicles_used >= 0),
    total_km REAL NOT NULL CHECK(total_km >= 0),
    total_duration_min REAL NOT NULL CHECK(total_duration_min >= 0),
    total_cost_tl REAL NOT NULL CHECK(total_cost_tl >= 0),
    cost_per_order_tl REAL NOT NULL CHECK(cost_per_order_tl >= 0),
    avg_utilization REAL NOT NULL CHECK(avg_utilization >= 0),
    tw_violations INTEGER NOT NULL DEFAULT 0 CHECK(tw_violations >= 0),
    solve_time_ms REAL NOT NULL DEFAULT 0.0,
    is_approved INTEGER NOT NULL DEFAULT 0 CHECK(is_approved IN (0, 1)),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS routes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    route_plan_id INTEGER NOT NULL,
    vehicle_id INTEGER NOT NULL,
    driver_id INTEGER NOT NULL,
    route_index INTEGER NOT NULL,
    total_stops INTEGER NOT NULL CHECK(total_stops >= 0),
    total_boxes REAL NOT NULL CHECK(total_boxes >= 0),
    total_weight_kg REAL NOT NULL CHECK(total_weight_kg >= 0),
    volume_utilization REAL NOT NULL CHECK(volume_utilization >= 0),
    weight_utilization REAL NOT NULL CHECK(weight_utilization >= 0),
    utilization REAL NOT NULL CHECK(utilization >= 0),
    total_km REAL NOT NULL CHECK(total_km >= 0),
    total_duration_min REAL NOT NULL CHECK(total_duration_min >= 0),
    total_cost_tl REAL NOT NULL CHECK(total_cost_tl >= 0),
    tw_violations INTEGER NOT NULL DEFAULT 0 CHECK(tw_violations >= 0),
    FOREIGN KEY (route_plan_id) REFERENCES route_plans(id) ON DELETE CASCADE,
    FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE RESTRICT,
    FOREIGN KEY (driver_id) REFERENCES drivers(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS route_stops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    route_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL,
    stop_sequence INTEGER NOT NULL CHECK(stop_sequence >= 1),
    distance_from_prev_km REAL NOT NULL CHECK(distance_from_prev_km >= 0),
    travel_from_prev_min REAL NOT NULL CHECK(travel_from_prev_min >= 0),
    planned_arrival_min REAL NOT NULL,
    service_min REAL NOT NULL CHECK(service_min >= 0),
    planned_departure_min REAL NOT NULL,
    slot_start_min INTEGER NOT NULL,
    slot_end_min INTEGER NOT NULL,
    tw_feasible INTEGER NOT NULL CHECK(tw_feasible IN (0, 1)),
    late_minutes REAL NOT NULL DEFAULT 0.0 CHECK(late_minutes >= 0),
    FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE CASCADE,
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS delivery_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    route_stop_id INTEGER NULL,
    driver_id INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1 CHECK(attempt_number >= 1),
    event_timestamp TEXT NOT NULL,
    actual_arrival_min REAL NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('DELIVERED', 'PARTIAL', 'FAILED')),
    missing_items_count INTEGER NOT NULL DEFAULT 0 CHECK(missing_items_count >= 0),
    failure_reason TEXT NULL,
    proof_signature_svg TEXT NULL,
    proof_note TEXT NULL,
    rescheduled_order_id INTEGER NULL,
    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE RESTRICT,
    FOREIGN KEY (route_stop_id) REFERENCES route_stops(id) ON DELETE SET NULL,
    FOREIGN KEY (driver_id) REFERENCES drivers(id) ON DELETE RESTRICT,
    FOREIGN KEY (rescheduled_order_id) REFERENCES orders(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_date_slot ON orders(order_date, time_slot_id);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id);
CREATE INDEX IF NOT EXISTS idx_time_slots_date ON time_slots(slot_date, wave_label);
CREATE INDEX IF NOT EXISTS idx_route_plans_date ON route_plans(plan_date, wave_label, algorithm);
CREATE INDEX IF NOT EXISTS idx_route_stops_route ON route_stops(route_id, stop_sequence);
CREATE INDEX IF NOT EXISTS idx_delivery_events_order ON delivery_events(order_id);
CREATE INDEX IF NOT EXISTS idx_delivery_events_driver ON delivery_events(driver_id);
