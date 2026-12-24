from __future__ import annotations

import json

import pytest


@pytest.mark.integration
async def test_listing_performance(mcp_client: object, known_listing_id: str) -> None:
    content, _ = await mcp_client.call_tool("get_listing_performance", {"listing_id": int(known_listing_id)})
    result = json.loads(content[0].text)
    assert result["success"], result["error"]
    data = result["data"]
    assert data["listing_id"] == int(known_listing_id)
    assert "buyer_total" in data
    assert "competition" in data
    if data["views"] == 0:
        assert data["save_rate_pct"] is None
