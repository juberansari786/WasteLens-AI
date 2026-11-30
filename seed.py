"""Deterministic, realistic seed data for the restaurant waste dashboard.

The helpers deliberately do not commit.  Flask routes can wrap them in a
single SQLite transaction, while ``seed_if_empty`` is also safe to call during
application start-up before the server begins accepting requests.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Iterable


def _today() -> date:
    return date.today()


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _status(expiry_date: date, operating_date: date) -> str:
    if expiry_date < operating_date:
        return "EXPIRED"
    if expiry_date <= operating_date + timedelta(days=2):
        return "EXPIRING_SOON"
    return "FRESH"


def _ensure_state(conn, operating_date: date) -> None:
    conn.execute(
        'INSERT OR IGNORE INTO system_state (id, "current_date") VALUES (1, ?)',
        (operating_date.isoformat(),),
    )
    conn.execute(
        'UPDATE system_state SET "current_date" = ? WHERE id = 1',
        (operating_date.isoformat(),),
    )


def _clear_operational_data(conn) -> None:
    """Remove data in foreign-key-safe order without changing the schema."""
    for table in (
        "waste_logs",
        "order_items",
        "orders",
        "recipes",
        "menu_items",
        "raw_materials",
        "daily_reports",
    ):
        conn.execute(f"DELETE FROM {table}")
    # Reset IDs when SQLite's AUTOINCREMENT bookkeeping table is present.  It
    # is not relied upon, but makes presentation order numbers predictable.
    try:
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name IN "
            "('waste_logs','order_items','orders','recipes','menu_items','raw_materials','daily_reports')"
        )
    except Exception:
        # sqlite_sequence is absent before the first AUTOINCREMENT insert.
        pass


def _insert_report(
    conn,
    report_date: date,
    total_orders: int,
    total_revenue: float,
    expiry_waste: float,
    overprep_waste: float,
    plate_waste: float,
    efficiency: float,
    *,
    material_hint: str = "Basmati Rice",
) -> None:
    total_waste = round(expiry_waste + overprep_waste + plate_waste, 2)
    carried_forward = [
        {"name": material_hint, "qty": round(13.5 + total_orders / 4, 2), "unit": "kg", "value": round(1282.5 + total_orders * 23.75, 2)},
        {"name": "Cooking Oil", "qty": round(8.4 + total_orders / 20, 2), "unit": "L", "value": round(1176 + total_orders * 7, 2)},
        {"name": "Biryani Masala & Spices", "qty": round(2.1 + total_orders / 35, 2), "unit": "kg", "value": round(945 + total_orders * 12.86, 2)},
    ]
    expired_items = []
    if expiry_waste:
        expired_items.append(
            {
                "name": "Fresh Herbs" if report_date.day % 2 else "Fresh Cream",
                "qty": 0.6 if report_date.day % 2 else 0.8,
                "unit": "kg" if report_date.day % 2 else "L",
                "cost_loss": expiry_waste,
                "reason_tag": "Expired in Storage",
            }
        )
    waste_breakdown = []
    if expiry_waste:
        waste_breakdown.append(
            {
                "bucket_type": "EXPIRY_WASTE",
                "reference_name": expired_items[0]["name"],
                "wasted_qty": expired_items[0]["qty"],
                "unit": expired_items[0]["unit"],
                "cost_loss": expiry_waste,
                "reason_tag": "Expired in Storage",
            }
        )
    if overprep_waste:
        waste_breakdown.append(
            {
                "bucket_type": "KITCHEN_OVERPREP",
                "reference_name": "Chicken Dum Biryani",
                "wasted_qty": round(max(1, overprep_waste / 88), 2),
                "unit": "portions",
                "cost_loss": overprep_waste,
                "reason_tag": "Over-prepared Batch",
            }
        )
    if plate_waste:
        waste_breakdown.append(
            {
                "bucket_type": "PLATE_LEFTOVER",
                "reference_name": "Paneer Tikka Masala",
                "wasted_qty": round(max(0.5, plate_waste / 93), 2),
                "unit": "portions",
                "cost_loss": plate_waste,
                "reason_tag": "Large Portion Size",
            }
        )
    conn.execute(
        """
        INSERT INTO daily_reports (
            report_date, total_orders, total_revenue, expiry_waste_cost,
            overprep_waste_cost, plate_waste_cost, total_waste_cost,
            efficiency_score, carried_forward_json, expired_items_json,
            waste_breakdown_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            report_date.isoformat(),
            total_orders,
            round(total_revenue, 2),
            round(expiry_waste, 2),
            round(overprep_waste, 2),
            round(plate_waste, 2),
            total_waste,
            round(efficiency, 1),
            _json(carried_forward),
            _json(expired_items),
            _json(waste_breakdown),
        ),
    )


def _insert_historical_reports(conn, operating_date: date, days: int) -> None:
    """Create complete report snapshots with believable weekday variation."""
    start = operating_date - timedelta(days=days)
    for index in range(days):
        report_day = start + timedelta(days=index)
        weekday = report_day.weekday()  # Monday=0, Friday=4, Sunday=6
        weekend_lift = 19 if weekday in (4, 5) else 13 if weekday == 6 else 0
        orders = 29 + weekend_lift + ((index * 3) % 7)
        revenue = orders * (228 + (index % 4) * 7) + (weekday in (4, 5)) * 380
        progress = index / max(days - 1, 1)
        overprep = round(205 - 85 * progress + (84 if weekday == 1 else 0) + (index % 3) * 10, 2)
        expiry = 0 if index % 4 else round(125 - 40 * progress + (index % 3) * 20, 2)
        plate = round(190 - 85 * progress + (index % 5) * 9 + (26 if weekday in (5, 6) else 0), 2)
        # Trend up while retaining ordinary day-to-day operational variation.
        efficiency = max(74.0, min(91.0, 74.2 + index * (16.1 / max(days - 1, 1)) + ((index % 3) - 1) * 0.8))
        _insert_report(
            conn,
            report_day,
            orders,
            revenue,
            expiry,
            overprep,
            plate,
            efficiency,
        )


def _insert_materials(conn, operating_date: date, *, include_extra: bool) -> dict[str, int]:
    materials: list[dict[str, Any]] = [
        {
            "name": "Basmati Rice", "category": "Grains & Spices", "qty": 25.0,
            "current": 25.0, "unit": "kg", "cost": 95.0, "expiry": operating_date + timedelta(days=15),
        },
        {
            "name": "Chicken Curry Cut", "category": "Meat & Poultry", "qty": 12.0,
            "current": 12.0, "unit": "kg", "cost": 240.0, "expiry": operating_date + timedelta(days=1),
        },
        {
            "name": "Fresh Paneer", "category": "Dairy", "qty": 6.0,
            "current": 6.0, "unit": "kg", "cost": 360.0, "expiry": operating_date,
        },
        {
            "name": "Tomatoes", "category": "Vegetables", "qty": 10.0,
            "current": 10.0, "unit": "kg", "cost": 40.0, "expiry": operating_date + timedelta(days=2),
        },
        {
            "name": "Cooking Oil", "category": "Grains & Spices", "qty": 15.0,
            "current": 15.0, "unit": "L", "cost": 140.0, "expiry": operating_date + timedelta(days=30), "physical": 13.8,
        },
        {
            "name": "Biryani Masala & Spices", "category": "Grains & Spices", "qty": 4.0,
            "current": 4.0, "unit": "kg", "cost": 450.0, "expiry": operating_date + timedelta(days=20),
        },
        {
            "name": "Fresh Cream", "category": "Dairy", "qty": 2.0,
            "current": 2.0, "unit": "L", "cost": 220.0, "expiry": operating_date - timedelta(days=1),
        },
    ]
    if include_extra:
        materials.append(
            {
                "name": "Yellow Lentils", "category": "Grains & Spices", "qty": 8.0,
                "current": 8.0, "unit": "kg", "cost": 120.0, "expiry": operating_date + timedelta(days=12),
            }
        )
    ids: dict[str, int] = {}
    for material in materials:
        cursor = conn.execute(
            """
            INSERT INTO raw_materials (
                name, category, opening_qty, purchased_qty, current_qty,
                physical_qty, unit, unit_cost, expiry_date, status, operational_date
            ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                material["name"], material["category"], material["qty"], material["current"],
                material.get("physical"), material["unit"], material["cost"],
                material["expiry"].isoformat(), _status(material["expiry"], operating_date),
                operating_date.isoformat(),
            ),
        )
        ids[material["name"]] = int(cursor.lastrowid)
    return ids


def _insert_menu(conn, operating_date: date, material_ids: dict[str, int], *, include_extra: bool) -> dict[str, int]:
    menu: list[tuple[str, float, int, list[tuple[str, float]]]] = [
        (
            "Chicken Dum Biryani", 280.0, 30,
            [("Basmati Rice", 0.25), ("Chicken Curry Cut", 0.22), ("Tomatoes", 0.08), ("Cooking Oil", 0.03), ("Biryani Masala & Spices", 0.012)],
        ),
        (
            "Paneer Tikka Masala", 260.0, 20,
            [("Fresh Paneer", 0.22), ("Tomatoes", 0.16), ("Cooking Oil", 0.025), ("Biryani Masala & Spices", 0.01)],
        ),
        (
            "Jeera Rice & Dal Tadka Combo", 180.0, 25,
            [("Basmati Rice", 0.20), ("Cooking Oil", 0.005), ("Biryani Masala & Spices", 0.01)],
        ),
    ]
    if include_extra:
        menu.append(
            (
                "Creamy Tomato Soup", 170.0, 18,
                [("Tomatoes", 0.28), ("Fresh Cream", 0.08), ("Cooking Oil", 0.01), ("Biryani Masala & Spices", 0.004)],
            )
        )
    ids: dict[str, int] = {}
    for name, price, planned, ingredients in menu:
        cursor = conn.execute(
            """
            INSERT INTO menu_items (name, selling_price, planned_portions, sold_portions, operational_date, is_active)
            VALUES (?, ?, ?, 0, ?, 1)
            """,
            (name, price, planned, operating_date.isoformat()),
        )
        menu_id = int(cursor.lastrowid)
        ids[name] = menu_id
        for material_name, qty in ingredients:
            conn.execute(
                "INSERT INTO recipes (menu_item_id, raw_material_id, qty_per_portion) VALUES (?, ?, ?)",
                (menu_id, material_ids[material_name], qty),
            )
    return ids


def _recipe_cost(conn, menu_item_id: int) -> float:
    result = conn.execute(
        """
        SELECT COALESCE(SUM(r.qty_per_portion * rm.unit_cost), 0)
        FROM recipes r JOIN raw_materials rm ON rm.id = r.raw_material_id
        WHERE r.menu_item_id = ?
        """,
        (menu_item_id,),
    ).fetchone()
    return round(float(result[0]), 2)


def _deduct_recipe_stock(conn, menu_item_id: int, quantity: float) -> None:
    rows = conn.execute(
        "SELECT raw_material_id, qty_per_portion FROM recipes WHERE menu_item_id = ?",
        (menu_item_id,),
    ).fetchall()
    for raw_material_id, qty_per_portion in rows:
        conn.execute(
            "UPDATE raw_materials SET current_qty = MAX(0, current_qty - ?) WHERE id = ?",
            (float(qty_per_portion) * quantity, raw_material_id),
        )


def _insert_orders(
    conn,
    operating_date: date,
    menu_ids: dict[str, int],
    *,
    demo: bool,
) -> list[int]:
    normal_orders: list[tuple[str, str, list[tuple[str, int]]]] = [
        ("ORD-101", "Table 4", [("Chicken Dum Biryani", 2), ("Paneer Tikka Masala", 1)]),
        ("ORD-102", "Table 7 · group service", [("Jeera Rice & Dal Tadka Combo", 12), ("Chicken Dum Biryani", 1)]),
        ("ORD-103", "Takeaway · Asha", [("Paneer Tikka Masala", 2), ("Jeera Rice & Dal Tadka Combo", 10)]),
        ("ORD-104", "Table 2", [("Chicken Dum Biryani", 2)]),
    ]
    if demo:
        normal_orders.extend(
            [
                ("ORD-105", "Table 11", [("Jeera Rice & Dal Tadka Combo", 2), ("Paneer Tikka Masala", 1)]),
                ("ORD-106", "Table 9", [("Chicken Dum Biryani", 1), ("Jeera Rice & Dal Tadka Combo", 1)]),
            ]
        )
    order_ids: list[int] = []
    created_at = f"{operating_date.isoformat()}T13:15:00"
    for index, (order_number, customer, entries) in enumerate(normal_orders):
        total = 0.0
        item_values: list[tuple[int, int, float]] = []
        for menu_name, quantity in entries:
            menu_id = menu_ids[menu_name]
            row = conn.execute("SELECT selling_price FROM menu_items WHERE id = ?", (menu_id,)).fetchone()
            subtotal = round(float(row[0]) * quantity, 2)
            total += subtotal
            item_values.append((menu_id, quantity, subtotal))
        status = "AUDITED" if index == 0 else "SERVED"
        cursor = conn.execute(
            """
            INSERT INTO orders (order_number, table_or_customer, total_amount, status, operational_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (order_number, customer, round(total, 2), status, operating_date.isoformat(), created_at),
        )
        order_id = int(cursor.lastrowid)
        order_ids.append(order_id)
        for menu_id, quantity, subtotal in item_values:
            conn.execute(
                "INSERT INTO order_items (order_id, menu_item_id, quantity, subtotal) VALUES (?, ?, ?, ?)",
                (order_id, menu_id, quantity, subtotal),
            )
            conn.execute(
                "UPDATE menu_items SET sold_portions = sold_portions + ? WHERE id = ?",
                (quantity, menu_id),
            )
            _deduct_recipe_stock(conn, menu_id, quantity)
    return order_ids


def _insert_current_waste(
    conn,
    operating_date: date,
    material_ids: dict[str, int],
    menu_ids: dict[str, int],
    order_ids: list[int],
    *,
    demo: bool,
) -> None:
    # An already-recorded partial Fresh Cream disposal leaves some expired stock
    # available for the prominent one-click expiry sweep on first launch.
    cream_id = material_ids["Fresh Cream"]
    conn.execute("UPDATE raw_materials SET current_qty = current_qty - 0.75 WHERE id = ?", (cream_id,))
    conn.execute(
        """
        INSERT INTO waste_logs (
            bucket_type, reference_name, order_id, raw_material_id, menu_item_id,
            wasted_qty, unit, cost_loss, reason_tag, operational_date
        ) VALUES ('EXPIRY_WASTE', 'Fresh Cream', NULL, ?, NULL, ?, 'L', ?, 'Expired in Storage', ?)
        """,
        (cream_id, 0.75, 165.0, operating_date.isoformat()),
    )
    biryani_id = menu_ids["Chicken Dum Biryani"]
    overprep_portions = 2.0 if not demo else 3.0
    overprep_cost = round(_recipe_cost(conn, biryani_id) * overprep_portions, 2)
    _deduct_recipe_stock(conn, biryani_id, overprep_portions)
    conn.execute(
        """
        INSERT INTO waste_logs (
            bucket_type, reference_name, order_id, raw_material_id, menu_item_id,
            wasted_qty, unit, cost_loss, reason_tag, operational_date
        ) VALUES ('KITCHEN_OVERPREP', 'Chicken Dum Biryani', NULL, NULL, ?, ?, 'portions', ?, 'Over-prepared Batch', ?)
        """,
        (biryani_id, overprep_portions, overprep_cost, operating_date.isoformat()),
    )
    # The first order contains three portions; a 50% return yields 1.5 portions.
    plate_cost = 0.0
    first_items = conn.execute(
        "SELECT menu_item_id, quantity FROM order_items WHERE order_id = ?", (order_ids[0],)
    ).fetchall()
    for menu_id, quantity in first_items:
        plate_cost += _recipe_cost(conn, int(menu_id)) * int(quantity)
    plate_cost = round(plate_cost * 0.5, 2)
    conn.execute(
        """
        INSERT INTO waste_logs (
            bucket_type, reference_name, order_id, raw_material_id, menu_item_id,
            wasted_qty, unit, cost_loss, reason_tag, operational_date
        ) VALUES ('PLATE_LEFTOVER', 'Table 4 order', ?, NULL, NULL, 1.5, 'portions', ?, 'Large Portion Size', ?)
        """,
        (order_ids[0], plate_cost, operating_date.isoformat()),
    )
    if demo:
        combo_id = menu_ids["Jeera Rice & Dal Tadka Combo"]
        demo_plate_cost = round(_recipe_cost(conn, combo_id) * 0.25, 2)
        conn.execute(
            """
            INSERT INTO waste_logs (
                bucket_type, reference_name, order_id, raw_material_id, menu_item_id,
                wasted_qty, unit, cost_loss, reason_tag, operational_date
            ) VALUES ('PLATE_LEFTOVER', 'Jeera Rice & Dal Tadka Combo', ?, NULL, ?, 0.25, 'portions', ?, 'Taste/Spice Issue', ?)
            """,
            (order_ids[-1], combo_id, demo_plate_cost, operating_date.isoformat()),
        )


def _seed_current_state(conn, operating_date: date, *, demo: bool) -> None:
    material_ids = _insert_materials(conn, operating_date, include_extra=demo)
    menu_ids = _insert_menu(conn, operating_date, material_ids, include_extra=demo)
    order_ids = _insert_orders(conn, operating_date, menu_ids, demo=demo)
    _insert_current_waste(conn, operating_date, material_ids, menu_ids, order_ids, demo=demo)


def seed_if_empty(conn) -> bool:
    """Seed the normal first-run experience and return whether rows were added."""
    # A state row also marks an intentional blank reset, which must survive restarts.
    existing = conn.execute(
        "SELECT (SELECT COUNT(*) FROM system_state) + (SELECT COUNT(*) FROM raw_materials) + (SELECT COUNT(*) FROM daily_reports)"
    ).fetchone()[0]
    if existing:
        return False
    operating_date = _today()
    _ensure_state(conn, operating_date)
    _insert_historical_reports(conn, operating_date, 3)
    _seed_current_state(conn, operating_date, demo=False)
    return True


def load_14_day_demo(conn) -> None:
    """Replace all data with a polished 14-day presentation dataset.

    The caller should open a transaction before invoking this function and
    commit after it returns.  It intentionally performs no commit itself.
    """
    operating_date = _today()
    _clear_operational_data(conn)
    _ensure_state(conn, operating_date)
    _insert_historical_reports(conn, operating_date, 14)
    _seed_current_state(conn, operating_date, demo=True)


def reset_blank(conn) -> None:
    """Leave the application ready for a from-scratch live demonstration."""
    operating_date = _today()
    _clear_operational_data(conn)
    _ensure_state(conn, operating_date)
