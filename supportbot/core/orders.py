"""Mock order/customer service (stands in for the shop's order API)."""
from __future__ import annotations

import json
from pathlib import Path

from ..config import PROJECT_ROOT

DEFAULT = PROJECT_ROOT / "data" / "orders.json"


class OrderService:
    def __init__(self, path: Path | str | None = None):
        data = json.loads(Path(path or DEFAULT).read_text(encoding="utf-8"))
        self.customers: dict = data["customers"]
        self.orders: dict = data["orders"]
        self.available = True          # flip to False to simulate an outage

    def get_order(self, order_id: str | None) -> dict | None:
        if not self.available:
            raise ConnectionError("order service unavailable")
        if not order_id:
            return None
        key = order_id.upper().replace("ORD", "ORD-").replace("ORD--", "ORD-")
        return self.orders.get(key)

    def get_customer(self, customer_id: str) -> dict:
        return self.customers.get(customer_id, {})

    def orders_for(self, customer_id: str) -> dict:
        return {k: v for k, v in self.orders.items() if v["customer_id"] == customer_id}
