from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from reverb_mcp.exceptions import ReverbAPIError
from reverb_mcp.tools import pricing

if TYPE_CHECKING:
    from unittest.mock import MagicMock

    from pytest_mock import MockerFixture


@pytest.fixture(autouse=True)
def reset_search() -> None:
    pricing._cache._store.clear()


def test_performance(mock_client: MagicMock, listing_response: dict[str, Any], mocker: MockerFixture) -> None:
    from reverb_mcp.tools import performance

    mocker.patch.object(performance, "datetime", wraps=datetime).now.return_value = datetime(
        2026, 12, 23, 8, tzinfo=UTC
    )
    listing_response["shop_id"] = 12
    peer = deepcopy(listing_response)
    peer.update(id=2, shop_id=13, price={"amount": "1200", "currency": "USD"})
    expensive = dict(peer, id=3, price={"amount": "1500", "currency": "USD"})
    rows = [listing_response, peer, expensive]
    for i, change in enumerate(
        [
            {"model": "Other"},
            {"make": "Other"},
            {"shop_id": 12},
            {"state": {"slug": "sold"}},
            {"condition": {"display_name": "Mint"}},
            {"shipping": None},
            {"price": {"amount": "100", "currency": "CAD"}},
            {"shipping": {"user_region_rate": dict(peer["shipping"]["user_region_rate"], region_code="CA")}},
        ],
        start=4,
    ):
        rows.append(dict(peer, id=i, **change))
    mock_client.get.side_effect = [listing_response, {"listings": rows}]
    result = performance.get_listing_performance(mock_client, listing_id=12345)
    assert result["success"]
    data = result["data"]
    assert data["days_listed"] == 2.5
    assert data["views_per_day"] == 16
    assert data["save_rate_pct"] == 20
    assert data["offer_rate_pct"] == 5
    assert data["buyer_total"] == "1309.25"
    assert data["discount_vs_new_pct"] == 13.4
    assert data["competition"] == {"count": 2, "median_buyer_total": "1360.25", "rank": 2}
    assert data["views"] == 40
    assert data["watches"] == 8
    assert data["offer_count"] == 2


def test_no_data(mock_client: MagicMock) -> None:
    from reverb_mcp.tools.performance import get_listing_performance

    mock_client.get.return_value = {"id": 1, "stats": {"views": 0}, "published_at": "invalid", "shipping": None}
    result = get_listing_performance(mock_client, listing_id=1)
    assert result["success"]
    for key in (
        "save_rate_pct",
        "offer_rate_pct",
        "views_per_day",
        "days_listed",
        "discount_vs_new_pct",
        "buyer_total",
        "competition",
        "watches",
    ):
        assert result["data"][key] is None
    mock_client.get.assert_called_once()


def test_free_shipping_no_comps(mock_client: MagicMock, listing_response: dict[str, Any]) -> None:
    from reverb_mcp.tools.performance import get_listing_performance

    listing_response["shipping"]["user_region_rate"]["rate"]["amount"] = "0"
    mock_client.get.side_effect = [listing_response, {"listings": []}]
    data = get_listing_performance(mock_client, listing_id=12345)["data"]
    assert data["buyer_total"] == "1299.00"
    assert data["competition"] == {"count": 0, "median_buyer_total": None, "rank": None}


def test_errors(mock_client: MagicMock, listing_response: dict[str, Any]) -> None:
    from reverb_mcp.tools.performance import get_listing_performance

    result = get_listing_performance(mock_client, listing_id=-1)
    assert not result["success"]
    assert "listing_id" in result["error"]["message"]
    mock_client.get.assert_not_called()
    mock_client.get.side_effect = [ReverbAPIError("failure"), listing_response, ReverbAPIError("search failed")]
    assert not get_listing_performance(mock_client, listing_id=12345)["success"]
    data = get_listing_performance(mock_client, listing_id=12345)["data"]
    assert data["competition"] is None
    assert data["competition_error"]


def test_no_cross_currency_totals(mock_client: MagicMock, listing_response: dict[str, Any]) -> None:
    from reverb_mcp.tools.performance import get_listing_performance

    listing_response["price"]["currency"] = "CAD"
    mock_client.get.return_value = listing_response
    data = get_listing_performance(mock_client, listing_id=12345)["data"]
    assert data["buyer_total"] is None
    assert data["discount_vs_new_pct"] is None
    mock_client.get.assert_called_once()


def test_bad_counts(mock_client: MagicMock) -> None:
    from reverb_mcp.tools.performance import get_listing_performance

    mock_client.get.return_value = {"id": 1, "stats": {"views": -1, "watches": "unknown"}, "offer_count": False}
    data = get_listing_performance(mock_client, listing_id=1)["data"]
    assert data["views"] is None
    assert data["watches"] is None
    assert data["offer_count"] is None
