from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import TYPE_CHECKING, Any, TypedDict

from reverb_mcp.tools.listings import get_listing
from reverb_mcp.tools.pricing import search_listings
from reverb_mcp.utils.errors import ToolResult, error_result, success_result

if TYPE_CHECKING:
    from reverb_mcp.client import ReverbClient


class Competition(TypedDict):
    """Position among matching regional pre-tax totals, cheapest first."""

    count: int
    median_buyer_total: str | None
    rank: int | None


def _amount(value: object) -> Decimal | None:
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def _money(amount: Decimal | None) -> str | None:
    return f"{amount:.2f}" if amount is not None else None


def _regional(row: dict[str, Any]) -> dict[str, Any]:
    rate = (row.get("shipping") or {}).get("user_region_rate")
    return rate if isinstance(rate, dict) else {}


def _total(row: dict[str, Any]) -> Decimal | None:
    price = row.get("price") or {}
    rate = _regional(row).get("rate") or {}
    if not price.get("currency") or rate.get("currency") != price["currency"]:
        return None
    ask, shipping = _amount(price.get("amount")), _amount(rate.get("amount"))
    return ask + shipping if ask is not None and shipping is not None else None


def _discount(row: dict[str, Any]) -> float | None:
    price = row.get("price") or {}
    display = (row.get("typical_new_price_display") or {}).get("amount_display")
    # Reverb returns formatted text without an ISO currency on this field.
    if (
        price.get("currency") != "USD"
        or not isinstance(display, str)
        or not re.fullmatch(r"\$(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{2})?", display)
    ):
        return None
    new = _amount(display[1:].replace(",", ""))
    ask = _amount(price.get("amount"))
    return round(float((new - ask) * 100 / new), 2) if new and ask is not None else None


def _age(published: str | None) -> float | None:
    if not published:
        return None
    try:
        elapsed = datetime.now(UTC) - datetime.fromisoformat(published)
    except (ValueError, TypeError):
        return None
    return max(0.0, elapsed / timedelta(days=1))


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _rate(count: int | None, views: int | None) -> float | None:
    return round(count * 100 / views, 2) if views and count is not None else None


def _match_key(row: dict[str, Any]) -> tuple[str, ...]:
    return (
        (row.get("make") or "").strip().casefold(),
        (row.get("model") or "").strip().casefold(),
        (row.get("condition") or {}).get("display_name") or "",
        (row.get("price") or {}).get("currency") or "",
        _regional(row).get("region_code") or "",
    )


def _competition(client: ReverbClient, row: dict[str, Any]) -> tuple[Competition | None, str | None]:
    key = _match_key(row)
    total = _total(row)
    if total is None or not all(key):
        return None, "Missing listing details or regional price."
    search = search_listings(client, query=f"{row['make']} {row['model']}", state="live")
    if not search["success"]:
        return None, (search["error"] or {}).get("message", "Search failed.")
    totals = {
        str(peer["id"]): cost
        for peer in search["data"]["listings"]
        if peer.get("id")
        and str(peer["id"]) != str(row["id"])
        and (not row.get("shop_id") or peer.get("shop_id") != row["shop_id"])
        and (peer.get("state") or {}).get("slug") == "live"
        and _match_key(peer) == key
        and (cost := _total(peer)) is not None
    }
    return Competition(
        count=len(totals),
        median_buyer_total=_money(median(totals.values())) if totals else None,
        rank=1 + sum(cost < total for cost in totals.values()) if totals else None,
    ), None


def get_listing_performance(client: ReverbClient, *, listing_id: int) -> ToolResult:
    """Compute engagement and compare the regional total with matching live listings."""
    if listing_id <= 0:
        return error_result("validation_error", "listing_id must be positive.")
    result = get_listing(client, listing_id=listing_id)
    if not result["success"]:
        return result
    row = result["data"]
    stats = row.get("stats") or {}
    views = _count(stats.get("views"))
    watches = _count(stats.get("watches"))
    offers = _count(row.get("offer_count"))
    days = _age(row.get("published_at"))
    competition, reason = _competition(client, row)
    return success_result(
        {
            "listing_id": listing_id,
            "title": row.get("title"),
            "published_at": row.get("published_at"),
            "days_listed": round(days, 3) if days is not None else None,
            "views": views,
            "watches": watches,
            "offer_count": offers,
            "views_per_day": round(views / days, 2) if days and views is not None else None,
            "save_rate_pct": _rate(watches, views),
            "offer_rate_pct": _rate(offers, views),
            "price": row.get("price"),
            "shipping": _regional(row),
            "buyer_total": _money(_total(row)),
            "typical_new_price_display": row.get("typical_new_price_display"),
            "discount_vs_new_pct": _discount(row),
            "competition": competition,
            "competition_error": reason,
        }
    )
