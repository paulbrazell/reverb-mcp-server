from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from reverb_mcp.exceptions import ReverbAPIError

if TYPE_CHECKING:
    from unittest.mock import MagicMock

    from pytest_mock import MockerFixture


@pytest.fixture(autouse=True)
def clear_pricing_cache() -> None:
    """Clear the pricing module cache between tests."""
    from reverb_mcp.tools import pricing

    pricing._cache._store.clear()


@pytest.mark.parametrize(("sort", "expected"), [("price_asc", "price|asc"), ("price_desc", "price|desc")])
def test_price_sort(mock_client: MagicMock, search_listings_response: dict[str, Any], sort: str, expected: str) -> None:
    from reverb_mcp.tools.pricing import search_listings

    mock_client.get.return_value = search_listings_response
    result = search_listings(mock_client, query="Roland", sort=sort)
    assert mock_client.get.call_args.kwargs["params"]["sort"] == expected
    prices = [float(x["price"]["amount"]) for x in result["data"]["listings"]]
    assert prices == sorted(prices, reverse=sort == "price_desc")


class TestSearchListings:
    """Tests for search_listings tool."""

    def test_success(self, mock_client: MagicMock, search_listings_response: dict[str, Any]) -> None:
        mock_client.get.return_value = search_listings_response

        from reverb_mcp.tools.pricing import search_listings

        result = search_listings(mock_client, query="Roland Juno-106")

        assert result["success"] is True
        assert "listings" in result["data"]
        assert len(result["data"]["listings"]) == 2

    def test_missing_query(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import search_listings

        result = search_listings(mock_client, query="")
        assert result["success"] is False
        assert result["error"] is not None
        assert "query" in result["error"].get("message", "").lower()

    def test_category_uuid_without_query(
        self, mock_client: MagicMock, search_listings_response: dict[str, Any]
    ) -> None:
        mock_client.get.return_value = search_listings_response

        from reverb_mcp.tools.pricing import search_listings

        result = search_listings(mock_client, category_uuid="abc-123")
        assert result["success"] is True
        assert "listings" in result["data"]

    def test_no_args_returns_error(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import search_listings

        result = search_listings(mock_client)
        assert result["success"] is False
        assert result["error"] is not None

    def test_no_page_param(self) -> None:
        """search_listings no longer accepts a page param - uses paginate_all."""
        import inspect

        from reverb_mcp.tools.pricing import search_listings

        sig = inspect.signature(search_listings)
        assert "page" not in sig.parameters

    def test_result_has_total_not_pages(self, mock_client: MagicMock, search_listings_response: dict[str, Any]) -> None:
        mock_client.get.return_value = search_listings_response

        from reverb_mcp.tools.pricing import search_listings

        result = search_listings(mock_client, query="Roland")
        assert "total" in result["data"]
        assert "total_pages" not in result["data"]
        assert "current_page" not in result["data"]

    def test_second_call_uses_cache(self, mock_client: MagicMock, search_listings_response: dict[str, Any]) -> None:
        mock_client.get.return_value = search_listings_response

        from reverb_mcp.tools.pricing import search_listings

        search_listings(mock_client, query="Juno")
        search_listings(mock_client, query="Juno")
        mock_client.get.assert_called_once()  # second call served from cache

    def test_api_error(self, mock_client: MagicMock) -> None:
        mock_client.get.side_effect = ReverbAPIError("Server error")

        from reverb_mcp.tools.pricing import search_listings

        result = search_listings(mock_client, query="Juno")
        assert result["success"] is False


class TestSearchSoldListings:
    """Tests for search_sold_listings."""

    def test_forces_state_sold(self, mock_client: MagicMock, sold_listings_response: dict[str, Any]) -> None:
        mock_client.get.return_value = sold_listings_response

        from reverb_mcp.tools.pricing import search_sold_listings

        result = search_sold_listings(mock_client, query="Roland Juno-106")

        assert result["success"] is True
        call_args = mock_client.get.call_args
        params = call_args[1].get("params", {})
        assert params["show_only_sold"] == "true"
        assert "state" not in params
        assert result["data"]["total"] == 3

    @pytest.mark.parametrize("state", [{"slug": "live"}, None, {}])
    def test_rejects_unverified_second_page(
        self, mock_client: MagicMock, sold_listings_response: dict[str, Any], state: dict[str, str] | None
    ) -> None:
        from reverb_mcp.tools.pricing import search_listings

        sold_listings_response["_links"] = {"next": {"href": "/listings?page=2&show_only_sold=true"}}
        mock_client.get.side_effect = [sold_listings_response, {"listings": [{"state": state}]}]
        result = search_listings(mock_client, query="Roland", state="sold")

        assert result["success"] is False
        assert result["error"]["code"] == "api_error"
        assert not result["data"]

    def test_missing_query(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import search_sold_listings

        result = search_sold_listings(mock_client, query="")
        assert result["success"] is False

    def test_second_call_uses_cache(self, mock_client: MagicMock, sold_listings_response: dict[str, Any]) -> None:
        mock_client.get.return_value = sold_listings_response

        from reverb_mcp.tools.pricing import search_sold_listings

        search_sold_listings(mock_client, query="Juno")
        search_sold_listings(mock_client, query="Juno")
        mock_client.get.assert_called_once()


class TestGetPriceGuide:
    """Tests for get_price_guide tool."""

    def test_success(self, mock_client: MagicMock, price_guide_response: dict[str, Any]) -> None:
        mock_client.get.return_value = price_guide_response

        from reverb_mcp.tools.pricing import get_price_guide

        result = get_price_guide(mock_client, query="Roland Juno-106")

        assert result["success"] is True
        assert result["data"]["price_basis"] == "asking_prices"
        assert result["data"]["comparison_shopping_pages"] == price_guide_response["comparison_shopping_pages"]
        assert "estimated_value" not in result["data"]

    def test_missing_query(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import get_price_guide

        result = get_price_guide(mock_client, query="")
        assert result["success"] is False

    def test_api_error(self, mock_client: MagicMock) -> None:
        mock_client.get.side_effect = ReverbAPIError("Server error")

        from reverb_mcp.tools.pricing import get_price_guide

        result = get_price_guide(mock_client, query="Juno")
        assert result["success"] is False

    def test_second_call_uses_cache(self, mock_client: MagicMock, price_guide_response: dict[str, Any]) -> None:
        mock_client.get.return_value = price_guide_response

        from reverb_mcp.tools.pricing import get_price_guide

        get_price_guide(mock_client, query="Juno")
        get_price_guide(mock_client, query="Juno")
        mock_client.get.assert_called_once()


class TestFindDeals:
    """Tests for find_deals tool."""

    @staticmethod
    def _listing(
        id_: int,
        make: str,
        model: str,
        price: str,
        condition: str = "Excellent",
    ) -> dict[str, Any]:
        return {
            "id": id_,
            "make": make,
            "model": model,
            "title": f"{make} {model}",
            "condition": {"display_name": condition, "uuid": "df268ad1"},
            "price": {"amount": price, "currency": "USD"},
            "inventory": 1,
            "state": {"slug": "live"},
            "slug": f"{make}-{model}-{id_}".lower().replace(" ", "-"),
        }

    @staticmethod
    def _ok(listings: list[dict[str, Any]]) -> dict[str, Any]:
        return {"success": True, "data": {"listings": listings, "total": len(listings)}, "error": None}

    def test_matching_sold_sample(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import find_deals

        active = self._listing(1, "Acme", "Fuzz", "100")
        sold = [
            self._listing(i, "Acme", "Fuzz", str(price))
            for i, price in enumerate([180, 190, 200, 210, 800, 999, 999, 999], 2)
        ]
        for row in sold:
            row["state"] = {"slug": "sold"}
        sold[5]["model"] = "Fuzz Jr"
        sold[6]["price"]["currency"] = "EUR"
        sold[7]["id"] = sold[0]["id"]
        mock_client.get.side_effect = [{"listings": [active]}, {"listings": sold}]
        deal = find_deals(mock_client, query="Acme Fuzz")["data"]["deals"][0]
        assert deal["market_price"] == 200
        assert deal["comp_count"] == 5
        assert deal["price_basis"] == "sold_listing_prices"

    def test_new_items_cannot_price_used_deals(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import find_deals

        active = self._listing(1, "Acme", "Fuzz", "100", "Very Good")
        sold = [self._listing(i, "Acme", "Fuzz", "250", "Brand New") for i in range(2, 8)]
        for row in sold:
            row["state"] = {"slug": "sold"}
        mock_client.get.side_effect = [{"listings": [active]}, {"listings": sold}]
        result = find_deals(mock_client, query="Acme Fuzz")
        assert result["data"]["deals"][0]["no_comps"]
        assert mock_client.get.call_args.kwargs["params"]["condition"] == "very-good"

    def test_sparse_sold_sample(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import find_deals

        active = self._listing(1, "Acme", "Fuzz", "100")
        sold = self._listing(2, "Acme", "Fuzz", "999")
        sold["state"] = {"slug": "sold"}
        mock_client.get.side_effect = [{"listings": [active]}, {"listings": [sold]}]
        deal = find_deals(mock_client, query="Acme Fuzz")["data"]["deals"][0]
        assert deal["no_comps"] is True
        assert deal["market_price"] is None

    def test_success_returns_deal(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        active = [self._listing(1, "Make Noise", "Morphagene", "350.00")]

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[460.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="eurorack-uuid")

        assert result["success"] is True
        assert len(result["data"]["deals"]) == 1
        deal = result["data"]["deals"][0]
        assert deal["list_price"] == 350.0
        assert deal["market_price"] == 460.0
        assert deal["discount_pct"] >= 15.0
        assert deal["est_profit_usd"] >= 20.0
        assert deal["competition_count"] == 1

    def test_missing_query_and_category_uuid(self, mock_client: MagicMock) -> None:
        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client)

        assert result["success"] is False
        assert result["error"] is not None

    def test_thin_market_returns_cheapest_with_no_comps_flag(
        self, mock_client: MagicMock, mocker: MockerFixture
    ) -> None:
        """No sold sample data: return cheapest listing in deals with no_comps=True."""
        active = [self._listing(1, "Obscure", "Module", "300.00")]
        no_data = []

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=no_data)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, query="Obscure Module")

        assert result["success"] is True
        deals = result["data"]["deals"]
        assert len(deals) == 1
        assert deals[0]["no_comps"] is True
        assert deals[0]["list_price"] == 300.0
        assert deals[0]["market_price"] is None
        assert deals[0]["discount_pct"] is None
        assert deals[0]["est_profit_usd"] is None
        assert result["data"]["thin_market_fallbacks"] == 1

    def test_no_deals_above_threshold(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        active = [self._listing(1, "Make Noise", "Maths", "255.00")]

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[260.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, query="Make Noise Maths")

        assert result["success"] is True
        assert result["data"]["deals"] == []

    def test_custom_min_discount_pct(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        active = [self._listing(1, "Make Noise", "Maths", "250.00")]

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[278.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        result_15 = find_deals(mock_client, query="Make Noise Maths", min_discount_pct=15, min_profit_usd=0.0)
        result_5 = find_deals(mock_client, query="Make Noise Maths", min_discount_pct=5, min_profit_usd=0.0)

        assert result_15["data"]["deals"] == []
        assert len(result_5["data"]["deals"]) == 1

    def test_active_listings_api_error(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        mocker.patch(
            "reverb_mcp.tools.pricing.search_listings",
            return_value={"success": False, "data": {}, "error": {"code": "api_error", "message": "failed"}},
        )

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is False

    def test_deals_sorted_by_profit_desc(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        active = [
            self._listing(1, "Make Noise", "Morphagene", "300.00"),
            self._listing(2, "Mutable Instruments", "Braids", "200.00"),
        ]

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch(
            "reverb_mcp.tools.pricing._sold_prices",
            side_effect=[[400.00] * 5, [500.00] * 5],
        )

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        deals = result["data"]["deals"]
        assert len(deals) == 2
        # Braids profit: 500*0.923-200=261.5 > Morphagene: 400*0.923-300=69.2
        assert deals[0]["make"] == "Mutable Instruments"
        assert deals[1]["make"] == "Make Noise"

    def test_listings_without_make_or_model_skipped(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        """Listings missing make or model field must be silently skipped."""
        active = [
            self._listing(1, "Make Noise", "Morphagene", "350.00"),
            {**self._listing(2, "", "Morphagene", "300.00")},  # empty make
            {**self._listing(3, "Make Noise", "", "300.00")},  # empty model
        ]

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[460.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        assert result["data"]["total_scanned"] == 3
        assert len(result["data"]["deals"]) == 1

    def test_multiple_listings_same_make_model_one_sold_comps_fetch(
        self, mock_client: MagicMock, mocker: MockerFixture
    ) -> None:
        """Two active listings with the same make+model must share a single sold sample fetch."""
        active = [
            self._listing(1, "Intellijel", "Sealegs", "320.00"),
            self._listing(2, "Intellijel", "Sealegs", "310.00"),
        ]

        mock_search = mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mock_guide = mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[420.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        assert len(result["data"]["deals"]) == 2
        mock_guide.assert_called_once()
        mock_search.assert_called_once()
        assert result["data"]["deals"][0]["competition_count"] == 2

    def test_sold_comps_failure_preserves_item(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        """A failed comparison preserves the fallback alongside qualified deals."""
        active = [
            self._listing(1, "Make Noise", "Morphagene", "300.00"),
            self._listing(2, "Mutable Instruments", "Braids", "200.00"),
        ]
        guide_err = None

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch(
            "reverb_mcp.tools.pricing._sold_prices",
            side_effect=[guide_err, [500.00] * 5],
        )

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        assert len(result["data"]["deals"]) == 2
        assert result["data"]["deals"][0]["make"] == "Mutable Instruments"
        fallback = result["data"]["deals"][1]
        assert fallback["make"] == "Make Noise"
        assert fallback["no_comps"] is True
        assert fallback["comparison_error"]
        assert result["data"]["total_deals"] == 1
        assert result["data"]["comparison_error_fallbacks"] == 1

    def test_result_metadata_fields(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        """total_scanned, total_deals, and thin_market_fallbacks are present and accurate."""
        active = [
            self._listing(1, "Make Noise", "Morphagene", "300.00"),
            self._listing(2, "Obscure", "Module", "100.00"),
        ]
        no_data = []

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch(
            "reverb_mcp.tools.pricing._sold_prices",
            side_effect=[[450.00] * 5, no_data],
        )

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        data = result["data"]
        assert data["total_scanned"] == 2
        assert data["total_deals"] == 1  # only comped deals count
        assert data["thin_market_fallbacks"] == 1
        assert data["comparison_error_fallbacks"] == 0
        # thin-market item still appears in deals with no_comps=True
        no_comps = [d for d in data["deals"] if d["no_comps"]]
        assert len(no_comps) == 1

    def test_condition_passed_to_both_searches(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        """Apply the requested condition to both samples."""
        active = [self._listing(1, "Make Noise", "Morphagene", "350.00", condition="Excellent")]

        mock_search = mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mock_guide = mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[460.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        find_deals(mock_client, category_uuid="uuid", condition="excellent")

        _, search_kwargs = mock_search.call_args
        assert search_kwargs.get("condition") == "excellent"

        _, guide_kwargs = mock_guide.call_args
        assert guide_kwargs["condition"] == "excellent"

    def test_thin_market_one_deal_per_make_model(self, mock_client: MagicMock, mocker: MockerFixture) -> None:
        """Multiple thin-market listings for the same make+model yield only the cheapest one in deals."""
        active = [
            self._listing(1, "Obscure", "Module", "300.00"),
            self._listing(2, "Obscure", "Module", "250.00"),
            self._listing(3, "Obscure", "Module", "280.00"),
        ]
        no_data = []

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=no_data)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, query="Obscure Module")

        assert result["success"] is True
        no_comps = [d for d in result["data"]["deals"] if d["no_comps"]]
        assert len(no_comps) == 1
        assert no_comps[0]["list_price"] == 250.0
        assert no_comps[0]["id"] == 2

    def test_thin_market_deals_sorted_by_price_after_comped_deals(
        self, mock_client: MagicMock, mocker: MockerFixture
    ) -> None:
        """Thin-market entries appear after comped deals, sorted by price ascending."""
        active = [
            self._listing(1, "Alpha", "One", "200.00"),
            self._listing(2, "Beta", "Two", "100.00"),
            self._listing(3, "Gamma", "Three", "150.00"),
        ]
        no_data = []

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=no_data)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, query="stuff")

        no_comps = [d for d in result["data"]["deals"] if d["no_comps"]]
        prices = [d["list_price"] for d in no_comps]
        assert prices == sorted(prices)

    def test_no_comps_flag_absent_when_sold_comps_available(
        self, mock_client: MagicMock, mocker: MockerFixture
    ) -> None:
        """Deals with sold sample data must have no_comps=False."""
        active = [self._listing(1, "Make Noise", "Morphagene", "350.00")]

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        mocker.patch("reverb_mcp.tools.pricing._sold_prices", return_value=[460.00] * 5)

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        for deal in result["data"]["deals"]:
            assert deal["no_comps"] is False

    def test_comped_deals_precede_no_comps_entries_in_mixed_result(
        self, mock_client: MagicMock, mocker: MockerFixture
    ) -> None:
        """In a mixed result, comped deals (no_comps=False) appear before thin-market entries (no_comps=True)."""
        active = [
            self._listing(1, "Make Noise", "Morphagene", "350.00"),
            self._listing(2, "Obscure", "Module", "100.00"),
        ]
        no_data = []

        mocker.patch("reverb_mcp.tools.pricing.search_listings", return_value=self._ok(active))
        # side_effect order matches dict insertion order of groups (Python 3.7+):
        # Make Noise is inserted first, Obscure second.
        mocker.patch(
            "reverb_mcp.tools.pricing._sold_prices",
            side_effect=[[460.00] * 5, no_data],
        )

        from reverb_mcp.tools.pricing import find_deals

        result = find_deals(mock_client, category_uuid="uuid")

        assert result["success"] is True
        deals = result["data"]["deals"]
        assert len(deals) == 2
        # comped deal first
        assert deals[0]["no_comps"] is False
        assert deals[0]["make"] == "Make Noise"
        # thin-market entry second
        assert deals[1]["no_comps"] is True
        assert deals[1]["make"] == "Obscure"


def test_search_shipping(mock_client: MagicMock, search_listings_response: dict[str, Any]) -> None:
    from reverb_mcp.tools.pricing import search_listings

    mock_client.get.return_value = search_listings_response
    result = search_listings(mock_client, query="Roland")
    assert result["data"]["listings"][0]["shipping"]["user_region_rate"]["rate"]["amount"] == "10.25"


@pytest.mark.parametrize("sold", [False, True])
def test_search_max_results_limits_pagination(mock_client: MagicMock, sold: bool) -> None:
    from reverb_mcp.tools.pricing import search_listings, search_sold_listings

    search = search_sold_listings if sold else search_listings
    mock_client.get.return_value = {
        "listings": [{"id": i, "state": {"slug": "sold" if sold else "live"}} for i in (1, 2)],
        "_links": {"next": {"href": "/listings?page=2"}},
    }
    result = search(mock_client, query="test limit", max_results=1)
    assert result["success"] is True
    assert result["data"]["total"] == 1
    assert result["data"]["listings"][0]["id"] == 1
    mock_client.get.assert_called_once()
    assert mock_client.get.call_args.kwargs["params"]["per_page"] == 1


def test_search_limit_and_page_size_independent(mock_client: MagicMock, mocker: MockerFixture) -> None:
    from reverb_mcp.tools.pricing import search_listings

    mocker.patch("reverb_mcp.config.SEARCH_MAX_RESULTS", 3)
    mock_client.get.side_effect = [
        {"listings": [{"id": 1}], "_links": {"next": {"href": "/listings?page=2"}}},
        {"listings": [{"id": 2}], "_links": {"next": {"href": "/listings?page=3"}}},
        {"listings": [{"id": 3}], "_links": {"next": {"href": "/listings?page=4"}}},
    ]
    result = search_listings(mock_client, query="test cap", max_results=10, per_page=1)
    assert result["data"]["total"] == 3
    assert mock_client.get.call_count == 3
    assert mock_client.get.call_args_list[0].kwargs["params"]["per_page"] == 1


@pytest.mark.parametrize("sold", [False, True])
def test_search_limit_has_distinct_cache_entries(mock_client: MagicMock, sold: bool) -> None:
    from reverb_mcp.tools.pricing import search_listings, search_sold_listings

    search = search_sold_listings if sold else search_listings
    mock_client.get.return_value = {
        "listings": [{"id": i, "state": {"slug": "sold" if sold else "live"}} for i in range(3)],
    }
    for limit in (1, 2, 1):
        result = search(mock_client, query="cache limits", max_results=limit)
        assert result["data"]["total"] == limit
    assert mock_client.get.call_count == 2


@pytest.mark.parametrize("limit", [0, -1])
def test_invalid_search_limit(mock_client: MagicMock, limit: int) -> None:
    from reverb_mcp.tools.pricing import search_listings

    result = search_listings(mock_client, query="invalid limit", max_results=limit)
    assert result["success"] is False
    assert result["error"]["code"] == "validation_error"
    assert "max_results" in result["error"]["message"]
    mock_client.get.assert_not_called()


def test_failed_sold_search_returns_cheapest_and_reports_failure(mock_client: MagicMock) -> None:
    from reverb_mcp.tools.pricing import find_deals

    active = [
        TestFindDeals._listing(1, "Acme", "Fuzz", "200"),
        TestFindDeals._listing(2, "Acme", "Fuzz", "100"),
        TestFindDeals._listing(3, "Acme", "Delay", "150"),
    ]
    mock_client.get.side_effect = [{"listings": active}, ReverbAPIError("Unavailable"), {"listings": []}]
    result = find_deals(mock_client, query="Acme")
    assert result["success"] is True
    data = result["data"]
    assert data["total_deals"] == 0
    assert data["comparison_error_fallbacks"] == 2
    assert data["thin_market_fallbacks"] == 1
    assert [deal["id"] for deal in data["deals"]] == [2, 3]
    failed, thin = data["deals"]
    assert failed["no_comps"] is True
    assert failed["market_price"] is None
    assert failed["est_profit_usd"] is None
    assert failed["comparison_error"]
    assert "comparison_error" not in thin
