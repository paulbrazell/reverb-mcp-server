from __future__ import annotations

import logging
from math import isfinite
from statistics import median
from typing import TYPE_CHECKING, Any

from reverb_mcp import config
from reverb_mcp.exceptions import ReverbMCPError
from reverb_mcp.utils import slim_listing
from reverb_mcp.utils.cache import TTLCache, make_cached
from reverb_mcp.utils.errors import ToolResult, error_result, success_result
from reverb_mcp.utils.pagination import paginate_all

if TYPE_CHECKING:
    from reverb_mcp.client import ReverbClient

logger = logging.getLogger(__name__)

_DEFAULT_PER_PAGE = 50
_PRICE_SORTS = {"price_asc": "price|asc", "price_desc": "price|desc"}


def _display_price(item: dict[str, Any]) -> float:
    try:
        return float(item["price"]["amount"])
    except (TypeError, ValueError, KeyError):
        return float("inf")


_LISTING_FIELDS: frozenset[str] = frozenset(
    {
        "id",
        "title",
        "make",
        "model",
        "condition",
        "price",
        "inventory",
        "state",
        "created_at",
        "published_at",
        "slug",
        "shipping",
        "shop_id",
    }
)

_cache = TTLCache()
_cached = make_cached(_cache, ttl_seconds=config.SEARCH_CACHE_TTL_MINUTES * 60)


@_cached
def search_listings(  # noqa: PLR0913
    client: ReverbClient,
    *,
    query: str | None = None,
    category_uuid: str | None = None,
    condition: str | None = None,
    price_min: str | None = None,
    price_max: str | None = None,
    make: str | None = None,
    model: str | None = None,
    year: str | None = None,
    sort: str | None = None,
    state: str | None = None,
    per_page: int | None = None,
    max_results: int | None = None,
) -> ToolResult:
    """Search listings with optional filters and a per-request result limit."""
    if not query and not category_uuid:
        return error_result("validation_error", "Either query or category_uuid is required.")

    if max_results is not None and max_results <= 0:
        return error_result("validation_error", "max_results must be a positive integer.")

    limit = config.SEARCH_MAX_RESULTS
    page_size = per_page if per_page is not None else _DEFAULT_PER_PAGE
    if max_results is not None:
        limit = min(max_results, limit)
        page_size = min(page_size, limit)

    params: dict[str, Any] = {"per_page": page_size}
    optional: dict[str, Any] = {
        "query": query,
        "category_uuid": category_uuid,
        "condition": condition,
        "price_min": price_min,
        "price_max": price_max,
        "make": make,
        "model": model,
        "year": year,
        "sort": _PRICE_SORTS.get(sort, sort) if sort else sort,
    }
    if state == "sold":
        # Reverb accepts state=sold but returns active listings for that parameter.
        params["show_only_sold"] = "true"
    elif state is not None:
        params["state"] = state
    params.update({k: v for k, v in optional.items() if v is not None})

    try:
        items = paginate_all(
            client,
            "/listings",
            params=params,
            result_key="listings",
            max_items=limit,
        )
    except ReverbMCPError as exc:
        logger.exception("search_listings failed")
        return error_result("api_error", str(exc))

    if state == "sold":
        for item in items:
            status = item.get("state")
            if not isinstance(status, dict) or status.get("slug") != "sold":
                return error_result("api_error", "Reverb returned listings without a verified sold state.")

    # The API can order converted prices slightly differently from the displayed amount.
    if sort in _PRICE_SORTS:
        items.sort(key=_display_price, reverse=sort == "price_desc")
    return success_result(
        {
            "listings": [slim_listing(listing, _LISTING_FIELDS) for listing in items],
            "total": len(items),
        }
    )


@_cached
def search_sold_listings(
    client: ReverbClient,
    *,
    query: str,
    **kwargs: Any,  # noqa: ANN401
) -> ToolResult:
    """Search sold listings. Convenience wrapper that forces state=sold."""
    return search_listings(client, query=query, state="sold", **kwargs)


_FEE_RATE = 0.923  # 5% selling + 2.7% payment processing


@_cached
def get_price_guide(client: ReverbClient, *, query: str) -> ToolResult:
    """Fetch Reverb's price guide / comparison shopping data."""
    if not query:
        return error_result("validation_error", "Query is required.")

    try:
        response = client.get("/comparison_shopping", params={"query": query})
    except ReverbMCPError as exc:
        logger.exception("get_price_guide failed")
        return error_result("api_error", str(exc))

    return success_result({**response, "price_basis": "asking_prices"})


def _cheapest_in_group(
    group: list[dict[str, Any]],
    make: str,
    model: str,
) -> dict[str, Any] | None:
    """Return the cheapest listing in group as a no-comps deal entry, or None."""
    best: dict[str, Any] | None = None
    best_price = float("inf")
    for listing in group:
        try:
            price = float(listing["price"]["amount"])
        except (KeyError, ValueError, TypeError):
            continue
        if price > 0 and price < best_price:
            best_price = price
            best = listing
    if best is None:
        return None
    return {
        "id": best.get("id"),
        "title": best.get("title", ""),
        "make": make,
        "model": model,
        "condition": best.get("condition", {}).get("display_name", ""),
        "list_price": best_price,
        "market_price": None,
        "discount_pct": None,
        "est_profit_usd": None,
        "no_comps": True,
    }


_MIN_COMPS = 5
_MAX_COMPS = 10


def _condition_slug(row: dict[str, Any]) -> str:
    info = row.get("condition") or {}
    return str(info.get("slug") or info.get("display_name") or "").strip().casefold().replace(" ", "-")


def _sold_prices(client: ReverbClient, *, make: str, model: str, condition: str | None) -> list[float] | None:
    """Return distinct matching USD listing prices, or None when the search failed."""
    result = search_sold_listings(client, query=f"{make} {model}", condition=condition, sort="date")
    if not result["success"]:
        return None
    prices: dict[int, float] = {}
    for row in result["data"]["listings"]:
        try:
            if row["make"].strip().casefold() != make.casefold() or row["model"].strip().casefold() != model.casefold():
                continue
            if not condition or _condition_slug(row) != condition:
                continue
            if row["price"]["currency"] != "USD" or row["state"]["slug"] != "sold":
                continue
            amount = float(row["price"]["amount"])
            listing_id = int(row["id"])
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if amount > 0 and isfinite(amount):
            prices.setdefault(listing_id, amount)
        if len(prices) >= _MAX_COMPS:
            break
    return list(prices.values())


def find_deals(  # noqa: PLR0912 PLR0913 -- composite tool with multiple grouping, fallback, and filtering branches
    client: ReverbClient,
    *,
    category_uuid: str | None = None,
    query: str | None = None,
    max_price: str | None = None,
    condition: str | None = None,
    min_discount_pct: int = 15,
    min_profit_usd: float = 20.0,
) -> ToolResult:
    """Compare active USD listings against 5 to 10 matching sold listing prices.

    Listed amounts can differ from accepted offers. Estimated profit excludes shipping.
    Fewer than five distinct matches or a failed sold search yield a no_comps entry without a profit estimate.

    Args:
        client: Reverb API client.
        category_uuid: Category UUID to scan. At least one of query or category_uuid required.
        query: Keyword search term. At least one of query or category_uuid required.
        max_price: Upper price limit in USD (e.g. "500").
        condition: Filter active listings by condition slug (e.g. "excellent").
        min_discount_pct: Minimum % below market price to include (default 15).
        min_profit_usd: Minimum estimated profit after fees in USD (default 20.0).

    Returns:
        ToolResult with deals list sorted by estimated profit descending.
    """
    if not query and not category_uuid:
        return error_result("validation_error", "Either query or category_uuid is required.")

    active_result = search_listings(
        client,
        query=query,
        category_uuid=category_uuid,
        state="live",
        sort="date",
        price_max=max_price,
        condition=condition,
        per_page=50,
    )
    if not active_result["success"]:
        return active_result

    active_listings: list[dict[str, Any]] = active_result["data"]["listings"]

    # Share a sold search only within the same condition.
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for listing in active_listings:
        if (listing.get("price") or {}).get("currency") != "USD" or (listing.get("state") or {}).get("slug") != "live":
            continue
        make = (listing.get("make") or "").strip()
        model = (listing.get("model") or "").strip()
        if not make or not model:
            continue
        groups.setdefault((make, model, _condition_slug(listing)), []).append(listing)

    comped_deals: list[dict[str, Any]] = []
    no_comps_deals: list[dict[str, Any]] = []
    thin_market_count = 0
    comparison_error_count = 0

    for (make, model, grade), group in groups.items():
        prices = _sold_prices(client, make=make, model=model, condition=grade) if grade else []
        if prices is None or len(prices) < _MIN_COMPS:
            entry = _cheapest_in_group(group, make, model)
            if prices is None:
                logger.warning("Sold search failed for %s %s", make, model)
                comparison_error_count += len(group)
                if entry is not None:
                    entry["comparison_error"] = "Sold listing search failed."
            else:
                thin_market_count += len(group)
            if entry is not None:
                no_comps_deals.append(entry)
            continue
        market_price = median(prices)
        competition_count = len(group)

        for listing in group:
            try:
                list_price = float(listing["price"]["amount"])
            except (KeyError, ValueError, TypeError):
                continue

            if list_price <= 0:
                continue

            discount_pct = (market_price - list_price) / market_price * 100
            est_profit = market_price * _FEE_RATE - list_price

            if discount_pct >= min_discount_pct and est_profit >= min_profit_usd:
                comped_deals.append(
                    {
                        "id": listing.get("id"),
                        "title": listing.get("title", ""),
                        "make": make,
                        "model": model,
                        "condition": listing.get("condition", {}).get("display_name", ""),
                        "list_price": list_price,
                        "market_price": round(market_price, 2),
                        "discount_pct": round(discount_pct, 1),
                        "est_profit_usd": round(est_profit, 2),
                        "competition_count": competition_count,
                        "no_comps": False,
                        "price_basis": "sold_listing_prices",
                        "comp_count": len(prices),
                    }
                )

    comped_deals.sort(key=lambda d: d["est_profit_usd"], reverse=True)
    no_comps_deals.sort(key=lambda d: d["list_price"])
    deals = comped_deals + no_comps_deals

    return success_result(
        {
            "deals": deals,
            "total_deals": len(comped_deals),
            "total_scanned": len(active_listings),
            "thin_market_fallbacks": thin_market_count,
            "comparison_error_fallbacks": comparison_error_count,
        }
    )
