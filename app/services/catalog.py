"""تجهيز الكتالوج للعرض (إخفاء الأسعار...)."""
from __future__ import annotations

from app.config import HIDE_PRICES_FROM_CUSTOMERS
from app.services.customer_privacy import normalized_delivery_rate
from app.services.sim5 import mentions_supplier


CATALOG_UNAVAILABLE = "تعذّر تحميل الخدمات المتاحة حاليًا. حاول لاحقًا."


def public_catalog(catalog: dict) -> dict:
    """Prepare a customer copy without supplier or operational fields."""
    countries = []
    for country in catalog["countries"]:
        public_country = {
            key: value for key, value in country.items()
            if key != "services" and (key != "min_price" or not HIDE_PRICES_FROM_CUSTOMERS)
        }
        services = []
        for service in country["services"]:
            public_service = {
                key: service[key] for key in ("id", "name", "icon", "count", "available")
            }
            public_service["delivery_rate"] = normalized_delivery_rate(service.get("rate"))
            # Show the chosen carrier, never the upstream supplier or its URL.
            operator = service.get("operator")
            if (isinstance(operator, str) and operator.strip()
                    and not mentions_supplier(operator) and "://" not in operator):
                public_service["operator"] = operator.strip()
            if HIDE_PRICES_FROM_CUSTOMERS:
                public_service["price_hidden"] = True
            else:
                public_service["cost"] = service["cost"]
            services.append(public_service)
        public_country["services"] = services
        countries.append(public_country)

    return {
        "ok": catalog["ok"],
        "countries": countries,
        "error": None if catalog["ok"] else CATALOG_UNAVAILABLE,
        "fetched_at": catalog["fetched_at"],
    }
