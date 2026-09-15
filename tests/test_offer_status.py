"""Tests for changing an offer's status (draft, sent, declined, deleted)."""

import json

import httpx
import pytest
import respx
from httpx import Response

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.api_client import SmallInvoiceClient
from smallinvoice_mcp.server import call_tool, list_tools

BASE = "https://api.smallinvoice.com/v2"
TOKEN = {"token_type": "Bearer", "expires_in": 43200, "access_token": "t"}
STATUS_URL = f"{BASE}/receivables/offers/20/change-status"
SENT_OFFER = {
    "item": {
        "id": 20,
        "number": "10002",
        "currency": "CHF",
        "total": 6192.0,
        "status": "S",
    }
}


def _token(mock):
    mock.post(f"{BASE}/auth/access-tokens").mock(return_value=Response(200, json=TOKEN))


class TestChangeOfferStatus:
    """The client patches the offer specific change-status endpoint."""

    async def test_sends_status_to_the_offer_endpoint(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_OFFER)
            )
            client = SmallInvoiceClient()
            result = await client.change_offer_status(20, "S")

            assert json.loads(route.calls.last.request.content) == {"status": "S"}
            assert result["item"]["status"] == "S"
            await client.close()

    async def test_status_is_normalised(self, mock_env):
        """Lowercase and stray spacing must not reach the API."""
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_OFFER)
            )
            client = SmallInvoiceClient()
            await client.change_offer_status(20, "  de  ")

            assert json.loads(route.calls.last.request.content) == {"status": "DE"}
            await client.close()

    @pytest.mark.parametrize("status", ["", "   ", None])
    async def test_empty_status_is_rejected_before_the_call(self, mock_env, status):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL)
            client = SmallInvoiceClient()

            with pytest.raises(ValueError, match="status code is required"):
                await client.change_offer_status(20, status)

            assert not route.called
            await client.close()

    async def test_api_rejection_surfaces(self, mock_env):
        """A transition the API refuses must not be swallowed."""
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(
                return_value=Response(
                    422, json={"code": 1000, "message": "Invalid data"}
                )
            )
            client = SmallInvoiceClient()

            with pytest.raises(httpx.HTTPStatusError, match="Invalid data"):
                await client.change_offer_status(20, "ZZ")
            await client.close()


class TestChangeOfferStatusTool:
    """The MCP tool is registered and reports the new status back."""

    async def test_tool_is_registered(self):
        tools = {t.name: t for t in await list_tools()}
        assert "change_offer_status" in tools
        assert tools["change_offer_status"].input_schema["required"] == [
            "offer_id",
            "status",
        ]

    async def test_tool_reports_the_new_status(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_OFFER)
            )
            result = await call_tool(
                "change_offer_status", {"offer_id": 20, "status": "S"}
            )

        text = result[0].text
        assert "Offer status changed" in text
        assert "10002" in text
        assert "Status: S" in text
        server_module._client = None

    async def test_tool_surfaces_the_error(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(
                return_value=Response(422, json={"message": "Invalid data"})
            )
            result = await call_tool(
                "change_offer_status", {"offer_id": 20, "status": "ZZ"}
            )

        assert result[0].text.startswith("Error:")
        server_module._client = None
