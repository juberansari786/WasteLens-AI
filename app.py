"""Flask application for smart restaurant waste management."""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from flask import Flask, jsonify, render_template, request

from ai_engine import build_analytics, efficiency_score, recipe_cost, total_cogs, update_material_statuses
from database import get_connection, init_db, rows_to_dicts, transaction
from seed import load_14_day_demo, reset_blank, seed_if_empty


app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

VALID_CATEGORIES = {"Vegetables", "Meat & Poultry", "Dairy", "Grains & Spices"}
VALID_UNITS = {"kg", "L", "pcs"}
VALID_REASONS = {
    "Expired in Storage",
    "Over-prepared Batch",
    "Large Portion Size",
    "Taste/Spice Issue",
    "Kitchen Spoilage",
    "Low Demand",
}


def error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def active_date(conn: sqlite3.Connection) -> str:
    # CURRENT_DATE is an SQLite keyword; quoting ensures we read the stored
    # operational-date column rather than SQLite's host-date expression.
    row = conn.execute('SELECT "current_date" AS "current_date" FROM system_state WHERE id = 1').fetchone()
    if row is None:
        current = date.today().isoformat()
        conn.execute('INSERT INTO system_state (id, "current_date") VALUES (1, ?)', (current,))
        return current
    return row["current_date"]


def json_body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object")
    return payload


def positive_float(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number") from None
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be greater than zero")
    return number


def nonnegative_float(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number") from None
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} cannot be negative")
    return number


def positive_int(value: Any, label: str) -> int:
    try:
        numeric = float(value)
        if not math.isfinite(numeric) or not numeric.is_integer() or isinstance(value, bool):
            raise ValueError
        number = int(numeric)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} must be a whole number") from None
    if number <= 0:
        raise ValueError(f"{label} must be greater than zero")
    return number


def freshness(expiry_date: str, operational_date: str) -> str:
    if expiry_date < operational_date:
        return "EXPIRED"
    if expiry_date <= (date.fromisoformat(operational_date) + timedelta(days=2)).isoformat():
        return "EXPIRING_SOON"
    return "FRESH"


def material_payload(conn: sqlite3.Connection, operational_date: str) -> list[dict[str, Any]]:
    return rows_to_dicts(
        conn.execute(
            """
            SELECT *, ROUND(current_qty * unit_cost, 2) AS stock_value,
                   CASE WHEN physical_qty IS NOT NULL THEN ROUND((current_qty - physical_qty) * unit_cost, 2) ELSE NULL END AS variance_value
            FROM raw_materials
            WHERE operational_date = ?
            ORDER BY CASE status WHEN 'EXPIRED' THEN 0 WHEN 'EXPIRING_SOON' THEN 1 ELSE 2 END,
                     expiry_date, name
            """,
            (operational_date,),
        ).fetchall()
    )


def menu_payload(conn: sqlite3.Connection, operational_date: str) -> list[dict[str, Any]]:
    menus = rows_to_dicts(
        conn.execute(
            """
            SELECT * FROM menu_items
            WHERE operational_date = ? AND is_active = 1
            ORDER BY name
            """,
            (operational_date,),
        ).fetchall()
    )
    for menu in menus:
        ingredients = rows_to_dicts(
            conn.execute(
                """
                SELECT r.id, r.raw_material_id, r.qty_per_portion, rm.name AS material_name,
                       rm.unit, rm.unit_cost, rm.current_qty, rm.status
                FROM recipes r JOIN raw_materials rm ON rm.id = r.raw_material_id
                WHERE r.menu_item_id = ? ORDER BY rm.name
                """,
                (menu["id"],),
            ).fetchall()
        )
        menu["recipes"] = ingredients
        cost = round(sum(float(x["qty_per_portion"]) * float(x["unit_cost"]) for x in ingredients), 2)
        menu["recipe_cost"] = cost
        menu["profit_margin"] = round(((float(menu["selling_price"]) - cost) / float(menu["selling_price"]) * 100), 1) if menu["selling_price"] else 0
        if not ingredients or any(x["status"] == "EXPIRED" or float(x["current_qty"]) <= 0 or float(x["qty_per_portion"]) <= 0 for x in ingredients):
            menu["max_cookable_portions"] = 0
        else:
            menu["max_cookable_portions"] = min(
                math.floor(float(x["current_qty"]) / float(x["qty_per_portion"])) for x in ingredients
            )
    return menus


def order_payload(conn: sqlite3.Connection, operational_date: str) -> list[dict[str, Any]]:
    orders = rows_to_dicts(
        conn.execute(
            "SELECT * FROM orders WHERE operational_date = ? ORDER BY id DESC",
            (operational_date,),
        ).fetchall()
    )
    for order in orders:
        order["items"] = rows_to_dicts(
            conn.execute(
                """
                SELECT oi.*, m.name AS menu_item_name, m.selling_price
                FROM order_items oi JOIN menu_items m ON m.id = oi.menu_item_id
                WHERE oi.order_id = ? ORDER BY oi.id
                """,
                (order["id"],),
            ).fetchall()
        )
    return orders


def report_payload(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    reports = rows_to_dicts(conn.execute("SELECT * FROM daily_reports ORDER BY report_date DESC").fetchall())
    for report in reports:
        for field in ("carried_forward_json", "expired_items_json", "waste_breakdown_json"):
            try:
                report[field.removesuffix("_json")] = json.loads(report[field])
            except (TypeError, json.JSONDecodeError):
                report[field.removesuffix("_json")] = []
    return reports


def read_current_state(conn: sqlite3.Connection) -> tuple[str, dict[str, str]]:
    current = active_date(conn)
    update_material_statuses(conn, current)
    return current, {"current_date": current}


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/bootstrap")
def bootstrap():
    conn = get_connection()
    try:
        current, state = read_current_state(conn)
        return jsonify(
            {
                "system_state": state,
                "raw_materials": material_payload(conn, current),
                "menu_items": menu_payload(conn, current),
                "orders": order_payload(conn, current),
                "waste_logs": rows_to_dicts(
                    conn.execute(
                        "SELECT * FROM waste_logs WHERE operational_date = ? ORDER BY id DESC", (current,)
                    ).fetchall()
                ),
                "ai_analytics": build_analytics(conn, current),
                "daily_reports": report_payload(conn),
            }
        )
    finally:
        conn.close()


@app.post("/api/inventory")
def add_inventory():
    try:
        data = json_body()
        name = str(data.get("name", "")).strip()
        category = str(data.get("category", "")).strip()
        unit = str(data.get("unit", "")).strip()
        expiry_date = str(data.get("expiry_date", "")).strip()
        quantity = positive_float(data.get("purchased_qty", data.get("quantity")), "Purchased quantity")
        unit_cost = positive_float(data.get("unit_cost"), "Unit cost")
        date.fromisoformat(expiry_date)
        if not name:
            raise ValueError("Ingredient name is required")
        if category not in VALID_CATEGORIES:
            raise ValueError("Choose a valid ingredient category")
        if unit not in VALID_UNITS:
            raise ValueError("Choose kg, L, or pcs as the unit")
    except ValueError as exc:
        return error(str(exc))

    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            existing = conn.execute(
                """
                SELECT * FROM raw_materials
                WHERE operational_date = ? AND LOWER(name) = LOWER(?) AND expiry_date = ?
                ORDER BY id DESC LIMIT 1
                """,
                (current, name, expiry_date),
            ).fetchone()
            if existing:
                if existing["unit"] != unit:
                    return error(f"{existing['name']} is already tracked in {existing['unit']}; use the same unit")
                old_basis = max(float(existing["current_qty"]), 0)
                new_cost = round((old_basis * float(existing["unit_cost"]) + quantity * unit_cost) / (old_basis + quantity), 2)
                conn.execute(
                    """
                    UPDATE raw_materials
                    SET purchased_qty = purchased_qty + ?, current_qty = current_qty + ?, unit_cost = ?,
                        category = ?, unit = ?, status = ?
                    WHERE id = ?
                    """,
                    (quantity, quantity, new_cost, category, unit, freshness(expiry_date, current), existing["id"]),
                )
                material_id = existing["id"]
                created = False
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO raw_materials
                    (name, category, opening_qty, purchased_qty, current_qty, physical_qty, unit, unit_cost, expiry_date, status, operational_date)
                    VALUES (?, ?, 0, ?, ?, NULL, ?, ?, ?, ?, ?)
                    """,
                    (name, category, quantity, quantity, unit, unit_cost, expiry_date, freshness(expiry_date, current), current),
                )
                material_id = cursor.lastrowid
                created = True
            # Reconnect today's active recipes when a depleted or expired lot is
            # replenished with a new expiry date. Historical recipes stay intact.
            if freshness(expiry_date, current) != "EXPIRED":
                conn.execute(
                    """
                    UPDATE recipes SET raw_material_id = ?
                    WHERE menu_item_id IN (SELECT id FROM menu_items WHERE operational_date = ? AND is_active = 1)
                      AND raw_material_id IN (
                        SELECT id FROM raw_materials WHERE operational_date = ? AND id != ?
                          AND LOWER(name) = LOWER(?) AND unit = ?
                          AND (current_qty <= 0 OR expiry_date < ?)
                      )
                    """,
                    (material_id, current, current, material_id, name, unit, current),
                )
        material = dict(conn.execute("SELECT * FROM raw_materials WHERE id = ?", (material_id,)).fetchone())
        return jsonify({"message": "Inventory purchase recorded", "created": created, "raw_material": material}), 201 if created else 200
    finally:
        conn.close()


@app.post("/api/inventory/<int:material_id>/expire-sweep")
def expire_sweep(material_id: int):
    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            update_material_statuses(conn, current)
            material = conn.execute(
                "SELECT * FROM raw_materials WHERE id = ? AND operational_date = ?", (material_id, current)
            ).fetchone()
            if material is None:
                return error("Ingredient not found", 404)
            if material["status"] != "EXPIRED":
                return error("Only expired ingredients can be moved to expiry waste")
            qty = float(material["current_qty"])
            cost = round(qty * float(material["unit_cost"]), 2)
            if qty > 0:
                conn.execute(
                    """
                    INSERT INTO waste_logs
                    (bucket_type, reference_name, raw_material_id, wasted_qty, unit, cost_loss, reason_tag, operational_date)
                    VALUES ('EXPIRY_WASTE', ?, ?, ?, ?, ?, 'Expired in Storage', ?)
                    """,
                    (material["name"], material_id, qty, material["unit"], cost, current),
                )
            conn.execute("UPDATE raw_materials SET current_qty = 0 WHERE id = ?", (material_id,))
        return jsonify({"message": "Expired stock moved to waste", "cost_loss": cost})
    finally:
        conn.close()


@app.post("/api/inventory/<int:material_id>/physical-audit")
def physical_audit(material_id: int):
    try:
        data = json_body()
        physical_qty = nonnegative_float(data.get("physical_qty"), "Physical quantity")
    except ValueError as exc:
        return error(str(exc))
    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            found = conn.execute(
                "SELECT id FROM raw_materials WHERE id = ? AND operational_date = ?", (material_id, current)
            ).fetchone()
            if found is None:
                return error("Ingredient not found", 404)
            conn.execute("UPDATE raw_materials SET physical_qty = ? WHERE id = ?", (physical_qty, material_id))
        return jsonify({"message": "Physical audit saved", "physical_qty": physical_qty})
    finally:
        conn.close()


@app.post("/api/menu")
def create_menu_item():
    try:
        data = json_body()
        name = str(data.get("name", "")).strip()
        selling_price = positive_float(data.get("selling_price"), "Selling price")
        planned_portions = positive_int(data.get("planned_portions"), "Planned portions")
        ingredients = data.get("ingredients")
        if not name:
            raise ValueError("Dish name is required")
        if not isinstance(ingredients, list) or not ingredients:
            raise ValueError("Add at least one recipe ingredient")
        normalized: dict[int, float] = defaultdict(float)
        for ingredient in ingredients:
            if not isinstance(ingredient, dict):
                raise ValueError("Each recipe ingredient must be an object")
            raw_id = positive_int(ingredient.get("raw_material_id"), "Ingredient")
            normalized[raw_id] += positive_float(ingredient.get("qty_per_portion"), "Quantity per portion")
    except ValueError as exc:
        return error(str(exc))

    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            material_ids = list(normalized)
            marks = ",".join("?" for _ in material_ids)
            valid = conn.execute(
                f"SELECT id FROM raw_materials WHERE operational_date = ? AND id IN ({marks})",
                [current, *material_ids],
            ).fetchall()
            if len(valid) != len(material_ids):
                return error("One or more selected ingredients are unavailable", 404)
            menu_id = conn.execute(
                """
                INSERT INTO menu_items (name, selling_price, planned_portions, sold_portions, operational_date, is_active)
                VALUES (?, ?, ?, 0, ?, 1)
                """,
                (name, selling_price, planned_portions, current),
            ).lastrowid
            conn.executemany(
                "INSERT INTO recipes (menu_item_id, raw_material_id, qty_per_portion) VALUES (?, ?, ?)",
                [(menu_id, raw_id, qty) for raw_id, qty in normalized.items()],
            )
        return jsonify({"message": "Menu item created", "menu_item_id": menu_id}), 201
    finally:
        conn.close()


@app.delete("/api/menu/<int:menu_item_id>")
def delete_menu_item(menu_item_id: int):
    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            result = conn.execute(
                "UPDATE menu_items SET is_active = 0 WHERE id = ? AND operational_date = ? AND is_active = 1",
                (menu_item_id, current),
            )
            if result.rowcount == 0:
                return error("Active menu item not found", 404)
        return jsonify({"message": "Menu item archived"})
    finally:
        conn.close()


@app.post("/api/orders")
def create_order():
    try:
        data = json_body()
        customer = str(data.get("table_or_customer", "")).strip()
        incoming_items = data.get("items")
        if not customer:
            raise ValueError("Table or customer is required")
        if not isinstance(incoming_items, list) or not incoming_items:
            raise ValueError("Add at least one dish to the order")
        quantities: dict[int, int] = defaultdict(int)
        for item in incoming_items:
            if not isinstance(item, dict):
                raise ValueError("Each order item must be an object")
            quantities[positive_int(item.get("menu_item_id"), "Menu item")] += positive_int(item.get("quantity"), "Quantity")
    except ValueError as exc:
        return error(str(exc))

    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            update_material_statuses(conn, current)
            menu_ids = list(quantities)
            marks = ",".join("?" for _ in menu_ids)
            menus = {
                row["id"]: row
                for row in conn.execute(
                    f"SELECT * FROM menu_items WHERE operational_date = ? AND is_active = 1 AND id IN ({marks})",
                    [current, *menu_ids],
                ).fetchall()
            }
            if len(menus) != len(menu_ids):
                return error("One or more dishes are not active today", 404)
            requirements: dict[int, float] = defaultdict(float)
            for menu_id, quantity in quantities.items():
                recipe_rows = conn.execute(
                    "SELECT raw_material_id, qty_per_portion FROM recipes WHERE menu_item_id = ?", (menu_id,)
                ).fetchall()
                if not recipe_rows:
                    return error(f"{menus[menu_id]['name']} has no usable recipe")
                for row in recipe_rows:
                    requirements[int(row["raw_material_id"])] += float(row["qty_per_portion"]) * quantity
            raw_ids = list(requirements)
            raw_marks = ",".join("?" for _ in raw_ids)
            materials = {
                row["id"]: row
                for row in conn.execute(
                    f"SELECT * FROM raw_materials WHERE id IN ({raw_marks})", raw_ids
                ).fetchall()
            }
            for raw_id, required in requirements.items():
                material = materials.get(raw_id)
                if material is None or material["status"] == "EXPIRED" or float(material["current_qty"]) + 1e-9 < required:
                    name = material["name"] if material else "an ingredient"
                    return error(f"Insufficient stock for {name}")
            next_number = int(
                conn.execute("SELECT COALESCE(MAX(CAST(SUBSTR(order_number, 5) AS INTEGER)), 100) + 1 AS next_no FROM orders").fetchone()[
                    "next_no"
                ]
            )
            order_number = f"ORD-{next_number}"
            total = round(sum(float(menus[mid]["selling_price"]) * qty for mid, qty in quantities.items()), 2)
            order_id = conn.execute(
                """
                INSERT INTO orders (order_number, table_or_customer, total_amount, status, operational_date, created_at)
                VALUES (?, ?, ?, 'SERVED', ?, ?)
                """,
                (order_number, customer, total, current, datetime.now().isoformat(timespec="seconds")),
            ).lastrowid
            conn.executemany(
                "INSERT INTO order_items (order_id, menu_item_id, quantity, subtotal) VALUES (?, ?, ?, ?)",
                [
                    (order_id, menu_id, qty, round(float(menus[menu_id]["selling_price"]) * qty, 2))
                    for menu_id, qty in quantities.items()
                ],
            )
            conn.executemany(
                "UPDATE menu_items SET sold_portions = sold_portions + ? WHERE id = ?",
                [(qty, menu_id) for menu_id, qty in quantities.items()],
            )
            conn.executemany(
                "UPDATE raw_materials SET current_qty = MAX(0, current_qty - ?) WHERE id = ?",
                [(required, raw_id) for raw_id, required in requirements.items()],
            )
        return jsonify({"message": "Order accepted and stock deducted", "order": {"id": order_id, "order_number": order_number, "total_amount": total}}), 201
    finally:
        conn.close()


@app.post("/api/waste/plate-audit")
def plate_audit():
    try:
        data = json_body()
        order_id = positive_int(data.get("order_id"), "Order")
        waste_ratio = float(data.get("waste_ratio"))
        reason_tag = str(data.get("reason_tag", "Large Portion Size")).strip() or "Large Portion Size"
        if waste_ratio not in {0.25, 0.5, 1.0}:
            raise ValueError("Waste ratio must be 0.25, 0.50, or 1.00")
        if reason_tag not in VALID_REASONS:
            raise ValueError("Choose a valid waste reason")
    except (TypeError, ValueError) as exc:
        return error(str(exc))
    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            order = conn.execute(
                "SELECT * FROM orders WHERE id = ? AND operational_date = ?", (order_id, current)
            ).fetchone()
            if order is None:
                return error("Order not found", 404)
            if order["status"] != "SERVED":
                return error("This order has already been audited")
            item_rows = conn.execute(
                """
                SELECT oi.menu_item_id, oi.quantity, m.name, COALESCE(SUM(r.qty_per_portion * rm.unit_cost), 0) AS recipe_cost
                FROM order_items oi
                JOIN menu_items m ON m.id = oi.menu_item_id
                LEFT JOIN recipes r ON r.menu_item_id = oi.menu_item_id
                LEFT JOIN raw_materials rm ON rm.id = r.raw_material_id
                WHERE oi.order_id = ?
                GROUP BY oi.id
                """,
                (order_id,),
            ).fetchall()
            total_recipe_cost = sum(float(row["quantity"]) * float(row["recipe_cost"]) for row in item_rows)
            total_portions = sum(int(row["quantity"]) for row in item_rows)
            if not item_rows:
                return error("Order has no items")
            dish_label = item_rows[0]["name"] if len(item_rows) == 1 else f"Plate leftovers · {order['order_number']}"
            menu_id = item_rows[0]["menu_item_id"] if len(item_rows) == 1 else None
            cost_loss = round(total_recipe_cost * waste_ratio, 2)
            wasted_qty = round(total_portions * waste_ratio, 2)
            conn.execute(
                """
                INSERT INTO waste_logs
                (bucket_type, reference_name, order_id, menu_item_id, wasted_qty, unit, cost_loss, reason_tag, operational_date)
                VALUES ('PLATE_LEFTOVER', ?, ?, ?, ?, 'portions', ?, ?, ?)
                """,
                (dish_label, order_id, menu_id, wasted_qty, cost_loss, reason_tag, current),
            )
            conn.execute("UPDATE orders SET status = 'AUDITED' WHERE id = ?", (order_id,))
        return jsonify({"message": "Plate leftover logged", "cost_loss": cost_loss, "wasted_qty": wasted_qty})
    finally:
        conn.close()


@app.post("/api/waste/overprep")
def overprep_waste():
    try:
        data = json_body()
        menu_id = positive_int(data.get("menu_item_id"), "Menu item")
        unsold = positive_float(data.get("unsold_portions"), "Unsold portions")
        reason_tag = str(data.get("reason_tag", "Over-prepared Batch")).strip() or "Over-prepared Batch"
        if reason_tag not in VALID_REASONS:
            raise ValueError("Choose a valid waste reason")
    except ValueError as exc:
        return error(str(exc))
    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            menu = conn.execute(
                "SELECT * FROM menu_items WHERE id = ? AND operational_date = ? AND is_active = 1", (menu_id, current)
            ).fetchone()
            if menu is None:
                return error("Active menu item not found", 404)
            recipe_rows = conn.execute(
                """
                SELECT r.raw_material_id, r.qty_per_portion, rm.unit_cost
                FROM recipes r JOIN raw_materials rm ON rm.id = r.raw_material_id
                WHERE r.menu_item_id = ?
                """,
                (menu_id,),
            ).fetchall()
            if not recipe_rows:
                return error("This dish has no usable recipe")
            cost_loss = round(sum(float(row["qty_per_portion"]) * float(row["unit_cost"]) for row in recipe_rows) * unsold, 2)
            conn.execute(
                """
                INSERT INTO waste_logs
                (bucket_type, reference_name, menu_item_id, wasted_qty, unit, cost_loss, reason_tag, operational_date)
                VALUES ('KITCHEN_OVERPREP', ?, ?, ?, 'portions', ?, ?, ?)
                """,
                (menu["name"], menu_id, unsold, cost_loss, reason_tag, current),
            )
            conn.executemany(
                "UPDATE raw_materials SET current_qty = MAX(0, current_qty - ?) WHERE id = ?",
                [(float(row["qty_per_portion"]) * unsold, row["raw_material_id"]) for row in recipe_rows],
            )
        return jsonify({"message": "Over-prep waste logged and raw stock adjusted", "cost_loss": cost_loss})
    finally:
        conn.close()


@app.post("/api/day-close")
def day_close():
    conn = get_connection()
    try:
        with transaction(conn):
            current = active_date(conn)
            update_material_statuses(conn, current)
            materials = conn.execute(
                "SELECT * FROM raw_materials WHERE operational_date = ? ORDER BY id", (current,)
            ).fetchall()
            for material in materials:
                if material["status"] == "EXPIRED" and float(material["current_qty"]) > 0:
                    qty = float(material["current_qty"])
                    loss = round(qty * float(material["unit_cost"]), 2)
                    conn.execute(
                        """
                        INSERT INTO waste_logs
                        (bucket_type, reference_name, raw_material_id, wasted_qty, unit, cost_loss, reason_tag, operational_date)
                        VALUES ('EXPIRY_WASTE', ?, ?, ?, ?, ?, 'Expired in Storage', ?)
                        """,
                        (material["name"], material["id"], qty, material["unit"], loss, current),
                    )
                    conn.execute("UPDATE raw_materials SET current_qty = 0 WHERE id = ?", (material["id"],))
            refreshed_materials = conn.execute(
                "SELECT * FROM raw_materials WHERE operational_date = ? ORDER BY id", (current,)
            ).fetchall()
            waste_rows = rows_to_dicts(
                conn.execute("SELECT * FROM waste_logs WHERE operational_date = ? ORDER BY id", (current,)).fetchall()
            )
            # Include earlier manual sweeps as well as the automatic close sweep.
            expired_snapshot = [
                {"name": row["reference_name"], "quantity": row["wasted_qty"],
                 "unit": row["unit"], "cost_loss": row["cost_loss"]}
                for row in waste_rows if row["bucket_type"] == "EXPIRY_WASTE"
            ]
            bucket_totals = {"EXPIRY_WASTE": 0.0, "KITCHEN_OVERPREP": 0.0, "PLATE_LEFTOVER": 0.0}
            for row in waste_rows:
                bucket_totals[row["bucket_type"]] = bucket_totals.get(row["bucket_type"], 0.0) + float(row["cost_loss"])
            waste_total = round(sum(bucket_totals.values()), 2)
            order_summary = conn.execute(
                """
                SELECT COUNT(*) AS count, COALESCE(SUM(total_amount), 0) AS revenue
                FROM orders WHERE operational_date = ?
                """,
                (current,),
            ).fetchone()
            carried = [
                {
                    "name": row["name"],
                    "quantity": round(float(row["current_qty"]), 3),
                    "unit": row["unit"],
                    "unit_cost": float(row["unit_cost"]),
                    "expiry_date": row["expiry_date"],
                }
                for row in refreshed_materials
                if row["status"] != "EXPIRED" and float(row["current_qty"]) > 0
            ]
            score = efficiency_score(conn, current, waste_total)
            conn.execute(
                """
                INSERT INTO daily_reports
                (report_date, total_orders, total_revenue, expiry_waste_cost, overprep_waste_cost,
                 plate_waste_cost, total_waste_cost, efficiency_score, carried_forward_json,
                 expired_items_json, waste_breakdown_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    current,
                    int(order_summary["count"]),
                    round(float(order_summary["revenue"]), 2),
                    round(bucket_totals["EXPIRY_WASTE"], 2),
                    round(bucket_totals["KITCHEN_OVERPREP"], 2),
                    round(bucket_totals["PLATE_LEFTOVER"], 2),
                    waste_total,
                    score,
                    json.dumps(carried, ensure_ascii=False),
                    json.dumps(expired_snapshot, ensure_ascii=False),
                    json.dumps(waste_rows, ensure_ascii=False),
                ),
            )
            next_date = (date.fromisoformat(current) + timedelta(days=1)).isoformat()
            conn.execute('UPDATE system_state SET "current_date" = ? WHERE id = 1', (next_date,))

            raw_id_map: dict[int, int] = {}
            for material in refreshed_materials:
                if material["status"] == "EXPIRED" or float(material["current_qty"]) <= 0:
                    continue
                new_id = conn.execute(
                    """
                    INSERT INTO raw_materials
                    (name, category, opening_qty, purchased_qty, current_qty, physical_qty, unit, unit_cost,
                     expiry_date, status, operational_date)
                    VALUES (?, ?, ?, 0, ?, NULL, ?, ?, ?, ?, ?)
                    """,
                    (
                        material["name"],
                        material["category"],
                        float(material["current_qty"]),
                        float(material["current_qty"]),
                        material["unit"],
                        float(material["unit_cost"]),
                        material["expiry_date"],
                        freshness(material["expiry_date"], next_date),
                        next_date,
                    ),
                ).lastrowid
                raw_id_map[int(material["id"])] = int(new_id)

            old_menus = conn.execute(
                "SELECT * FROM menu_items WHERE operational_date = ? AND is_active = 1 ORDER BY id", (current,)
            ).fetchall()
            # Preserve recipe mappings even when stock was discarded or exhausted.
            # These zero-stock rows are recipe references, not carried-forward stock.
            recipe_material_ids = {
                int(row["raw_material_id"])
                for row in conn.execute(
                    "SELECT DISTINCT r.raw_material_id FROM recipes r JOIN menu_items m ON m.id = r.menu_item_id WHERE m.operational_date = ? AND m.is_active = 1",
                    (current,),
                )
            }
            for material in refreshed_materials:
                old_id = int(material["id"])
                if old_id not in recipe_material_ids or old_id in raw_id_map:
                    continue
                new_id = conn.execute(
                    """INSERT INTO raw_materials
                       (name, category, opening_qty, purchased_qty, current_qty, physical_qty, unit, unit_cost, expiry_date, status, operational_date)
                       VALUES (?, ?, 0, 0, 0, NULL, ?, ?, ?, ?, ?)""",
                    (material["name"], material["category"], material["unit"], material["unit_cost"],
                     material["expiry_date"], freshness(material["expiry_date"], next_date), next_date),
                ).lastrowid
                raw_id_map[old_id] = int(new_id)
            for menu in old_menus:
                recipe_rows = conn.execute(
                    "SELECT raw_material_id, qty_per_portion FROM recipes WHERE menu_item_id = ?", (menu["id"],)
                ).fetchall()
                new_menu_id = conn.execute(
                    """
                    INSERT INTO menu_items (name, selling_price, planned_portions, sold_portions, operational_date, is_active)
                    VALUES (?, ?, ?, 0, ?, 1)
                    """,
                    (menu["name"], float(menu["selling_price"]), int(menu["planned_portions"]), next_date),
                ).lastrowid
                if recipe_rows:
                    conn.executemany(
                        "INSERT INTO recipes (menu_item_id, raw_material_id, qty_per_portion) VALUES (?, ?, ?)",
                        [
                            (new_menu_id, raw_id_map[int(r["raw_material_id"])], float(r["qty_per_portion"]))
                            for r in recipe_rows
                        ],
                    )
        return jsonify(
            {
                "message": "Day closed and usable stock carried forward",
                "report_date": current,
                "next_operational_date": next_date,
                "total_waste_cost": waste_total,
                "efficiency_score": score,
            }
        )
    except sqlite3.IntegrityError as exc:
        return error(f"Could not close the day: {exc}")
    finally:
        conn.close()


@app.post("/api/demo/load-14-days")
def load_demo_data():
    conn = get_connection()
    try:
        with transaction(conn):
            load_14_day_demo(conn)
        return jsonify({"message": "14-Day Presentation Dataset Loaded!"})
    except Exception as exc:
        return error(f"Could not load the presentation dataset: {exc}")
    finally:
        conn.close()


@app.post("/api/demo/reset")
def reset_demo_data():
    conn = get_connection()
    try:
        with transaction(conn):
            reset_blank(conn)
        return jsonify({"message": "Operational data reset. Start with fresh inventory."})
    except Exception as exc:
        return error(f"Could not reset the operational data: {exc}")
    finally:
        conn.close()


def initialise_application() -> None:
    """Meet the zero-setup requirement for both `python app.py` and WSGI usage."""
    init_db()
    conn = get_connection()
    try:
        with transaction(conn):
            seed_if_empty(conn)
    finally:
        conn.close()


initialise_application()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
