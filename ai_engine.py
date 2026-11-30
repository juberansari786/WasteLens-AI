"""Local, explainable analytics for the restaurant waste dashboard.

No external AI service is required: the recommendations are based on live stock,
recipes, orders, waste logs, physical audits, and archived daily reports.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Any


BUCKET_LABELS = {
    "EXPIRY_WASTE": "Expiry waste",
    "KITCHEN_OVERPREP": "Kitchen over-prep",
    "PLATE_LEFTOVER": "Plate leftover",
}


def update_material_statuses(conn: sqlite3.Connection, current_date: str) -> None:
    """Refresh material freshness states relative to the operational date."""
    cutoff = (date.fromisoformat(current_date) + timedelta(days=2)).isoformat()
    conn.execute(
        """
        UPDATE raw_materials
        SET status = CASE
            WHEN expiry_date < ? THEN 'EXPIRED'
            WHEN expiry_date <= ? THEN 'EXPIRING_SOON'
            ELSE 'FRESH'
        END
        WHERE operational_date = ?
        """,
        (current_date, cutoff, current_date),
    )


def recipe_cost(conn: sqlite3.Connection, menu_item_id: int) -> float:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(r.qty_per_portion * rm.unit_cost), 0) AS cost
        FROM recipes r
        JOIN raw_materials rm ON rm.id = r.raw_material_id
        WHERE r.menu_item_id = ?
        """,
        (menu_item_id,),
    ).fetchone()
    return round(float(row["cost"]), 2)


def total_cogs(conn: sqlite3.Connection, operational_date: str) -> float:
    row = conn.execute(
        """
        SELECT COALESCE(SUM(oi.quantity * r.qty_per_portion * rm.unit_cost), 0) AS cogs
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.id
        JOIN recipes r ON r.menu_item_id = oi.menu_item_id
        JOIN raw_materials rm ON rm.id = r.raw_material_id
        WHERE o.operational_date = ?
        """,
        (operational_date,),
    ).fetchone()
    return round(float(row["cogs"]), 2)


def efficiency_score(conn: sqlite3.Connection, operational_date: str, waste_total: float | None = None) -> float:
    if waste_total is None:
        row = conn.execute(
            "SELECT COALESCE(SUM(cost_loss), 0) AS total FROM waste_logs WHERE operational_date = ?",
            (operational_date,),
        ).fetchone()
        waste_total = float(row["total"])
    cogs = total_cogs(conn, operational_date)
    return round(max(0.0, 100 - (float(waste_total) / max(cogs + float(waste_total), 1) * 100)), 1)


def _historical_portion_signal(conn: sqlite3.Connection, dish_name: str) -> tuple[bool, float]:
    """Return recurrence and average daily loss from archived report snapshots."""
    reports = conn.execute(
        "SELECT waste_breakdown_json FROM daily_reports ORDER BY report_date DESC LIMIT 30"
    ).fetchall()
    occurrences = 0
    total_loss = 0.0
    needle = dish_name.casefold()
    for report in reports:
        try:
            records = json.loads(report["waste_breakdown_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        for record in records:
            name = str(record.get("reference_name", "")).casefold()
            bucket = record.get("bucket_type")
            if needle == name and bucket in {"KITCHEN_OVERPREP", "PLATE_LEFTOVER"}:
                occurrences += 1
                total_loss += float(record.get("cost_loss") or 0)
                break
    return occurrences >= 2, total_loss / max(len(reports), 1)


def _currency(value: float) -> str:
    return f"₹{value:,.0f}"


def build_analytics(conn: sqlite3.Connection, current_date: str) -> dict[str, Any]:
    """Return all local-AI metrics and actionable cards for an operational day."""
    waste_rows = conn.execute(
        "SELECT * FROM waste_logs WHERE operational_date = ? ORDER BY id DESC",
        (current_date,),
    ).fetchall()
    bucket_costs = {bucket: 0.0 for bucket in BUCKET_LABELS}
    waste_by_menu: dict[int, float] = defaultdict(float)
    for row in waste_rows:
        bucket_costs[row["bucket_type"]] = bucket_costs.get(row["bucket_type"], 0.0) + float(row["cost_loss"])
        if row["menu_item_id"] is not None:
            waste_by_menu[int(row["menu_item_id"])] += float(row["wasted_qty"])

    total_waste = round(sum(bucket_costs.values()), 2)
    risk_row = conn.execute(
        """
        SELECT COALESCE(SUM(current_qty * unit_cost), 0) AS value
        FROM raw_materials
        WHERE operational_date = ? AND status = 'EXPIRING_SOON' AND current_qty > 0
        """,
        (current_date,),
    ).fetchone()
    at_risk = round(float(risk_row["value"]), 2)
    variance_rows = conn.execute(
        """
        SELECT *, MAX(current_qty - physical_qty, 0) * unit_cost AS variance_cost
        FROM raw_materials
        WHERE operational_date = ? AND physical_qty IS NOT NULL AND physical_qty < current_qty
        """,
        (current_date,),
    ).fetchall()
    shrinkage = round(sum(float(row["variance_cost"]) for row in variance_rows), 2)

    top_rows = conn.execute(
        """
        SELECT reference_name, SUM(cost_loss) AS cost_loss, SUM(wasted_qty) AS wasted_qty,
               MIN(unit) AS unit
        FROM waste_logs
        WHERE operational_date = ?
        GROUP BY reference_name
        ORDER BY cost_loss DESC, reference_name ASC
        LIMIT 5
        """,
        (current_date,),
    ).fetchall()
    top_wasted_items = [
        {
            "name": row["reference_name"],
            "cost_loss": round(float(row["cost_loss"]), 2),
            "wasted_qty": round(float(row["wasted_qty"]), 2),
            "unit": row["unit"],
        }
        for row in top_rows
    ]

    breakdown = [
        {
            "bucket_type": bucket,
            "label": BUCKET_LABELS[bucket],
            "cost": round(bucket_costs[bucket], 2),
        }
        for bucket in ("EXPIRY_WASTE", "KITCHEN_OVERPREP", "PLATE_LEFTOVER")
    ]

    insights: list[dict[str, str]] = []
    expiring = conn.execute(
        """
        SELECT * FROM raw_materials
        WHERE operational_date = ? AND status = 'EXPIRING_SOON' AND current_qty > 0
        ORDER BY expiry_date, current_qty * unit_cost DESC
        """,
        (current_date,),
    ).fetchall()
    for material in expiring[:3]:
        dishes = conn.execute(
            """
            SELECT DISTINCT m.name
            FROM recipes r JOIN menu_items m ON m.id = r.menu_item_id
            WHERE r.raw_material_id = ? AND m.operational_date = ? AND m.is_active = 1
            ORDER BY m.name
            """,
            (material["id"], current_date),
        ).fetchall()
        dish_names = [dish["name"] for dish in dishes]
        use_in = ", ".join(dish_names[:2]) or "a chef special"
        insights.append(
            {
                "tone": "danger",
                "title": "Expiry risk alert",
                "body": (
                    f"Use {material['current_qty']:g} {material['unit']} of {material['name']} "
                    f"in {use_in} before {material['expiry_date']}."
                ),
                "action": "Prioritize this ingredient in the next service.",
            }
        )

    menus = conn.execute(
        """
        SELECT * FROM menu_items
        WHERE operational_date = ? AND is_active = 1
        ORDER BY name
        """,
        (current_date,),
    ).fetchall()
    for menu in menus:
        mid = int(menu["id"])
        loss_row = conn.execute(
            """
            SELECT COALESCE(SUM(cost_loss), 0) AS loss, COALESCE(SUM(wasted_qty), 0) AS portions
            FROM waste_logs
            WHERE operational_date = ? AND menu_item_id = ?
              AND bucket_type IN ('KITCHEN_OVERPREP', 'PLATE_LEFTOVER')
            """,
            (current_date, mid),
        ).fetchone()
        loss = float(loss_row["loss"])
        portions = float(loss_row["portions"])
        # Mixed-order audits have one log for the whole order; allocate the
        # recorded ratio to each dish for recommendation purposes only.
        mixed = conn.execute(
            """SELECT oi.quantity, w.wasted_qty,
                      (SELECT SUM(quantity) FROM order_items WHERE order_id = w.order_id) AS total_portions
               FROM waste_logs w JOIN order_items oi ON oi.order_id = w.order_id
               WHERE w.operational_date = ? AND w.bucket_type = 'PLATE_LEFTOVER'
                 AND w.menu_item_id IS NULL AND oi.menu_item_id = ?""",
            (current_date, mid),
        ).fetchall()
        mixed_portions = sum(float(row["quantity"]) * float(row["wasted_qty"]) / max(float(row["total_portions"]), 1) for row in mixed)
        portions += mixed_portions
        loss += mixed_portions * recipe_cost(conn, mid)
        overprep = conn.execute(
            "SELECT COALESCE(SUM(wasted_qty), 0) FROM waste_logs WHERE operational_date = ? AND menu_item_id = ? AND bucket_type = 'KITCHEN_OVERPREP'",
            (current_date, mid),
        ).fetchone()[0]
        prepared_or_sold = max(float(menu["sold_portions"]) + float(overprep), 1.0)
        recurring, historical_daily_loss = _historical_portion_signal(conn, menu["name"])
        if portions / prepared_or_sold > 0.20 or recurring:
            monthly = round((loss if loss > 0 else historical_daily_loss) * 0.20 * 30, 0)
            detail = f"{portions:g} portions of avoidable waste today" if portions else "a recurring waste pattern in recent reports"
            insights.append(
                {
                    "tone": "warning",
                    "title": "Reduce portion or batch",
                    "body": (
                        f"{menu['name']} has {detail}. "
                        f"A 20% smaller portion or batch could save about {_currency(monthly)} per month."
                    ),
                    "action": "Review portioning and end-of-service batch size.",
                }
            )
        sold_ratio = float(menu["sold_portions"]) / max(int(menu["planned_portions"]), 1)
        if sold_ratio >= 0.85 and portions / prepared_or_sold < 0.05:
            insights.append(
                {
                    "tone": "success",
                    "title": "Increase high-demand prep",
                    "body": (
                        f"{menu['name']} is {sold_ratio * 100:.0f}% sold with minimal waste. "
                        "Plan 15–20% more portions tomorrow."
                    ),
                    "action": "Raise tomorrow's prep target.",
                }
            )

    for material in variance_rows:
        theoretical = float(material["current_qty"])
        physical = float(material["physical_qty"])
        gap = theoretical - physical
        if theoretical > 0 and gap / theoretical > 0.05:
            insights.append(
                {
                    "tone": "variance",
                    "title": "Shrinkage / variance alert",
                    "body": (
                        f"{material['name']} is {gap:g} {material['unit']} below theoretical stock "
                        f"({_currency(float(material['variance_cost']))})."
                    ),
                    "action": "Check over-portioning, unlogged spillage, or receiving counts.",
                }
            )

    if not insights:
        insights.append(
            {
                "tone": "success",
                "title": "Kitchen is on track",
                "body": "No material expiry, waste, or physical-audit risks need attention yet.",
                "action": "Keep logging audits as service progresses.",
            }
        )

    return {
        "kpis": {
            "total_waste_loss": total_waste,
            "efficiency_score": efficiency_score(conn, current_date, total_waste),
            "at_risk_stock": at_risk,
            "shrinkage_variance": shrinkage,
            "total_cogs": total_cogs(conn, current_date),
        },
        "waste_breakdown": breakdown,
        "top_wasted_items": top_wasted_items,
        "insights": insights,
    }
