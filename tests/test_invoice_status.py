"""Tests for changing an invoice's status (draft, sent, paid, deleted)."""

import json

import httpx
import pytest
import respx
from httpx import Response

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.api_client import SmallInvoiceClient
from smallinvoice_mcp.server import call_tool

BASE = "https://api.smallinvoice.com/v2"
TOKEN = {"token_type": "Bearer", "expires_in": 43200, "access_token": "t"}
STATUS_URL = f"{BASE}/receivables/invoices/10/change-status"
SENT_INVOICE = {
    "item": {
        "id": 10,
        "number": "10001",
        "currency": "CHF",
        "total": 606.1,
        "status": "S",
    }
}


def _token(mock):
    mock.post(f"{BASE}/auth/access-tokens").mock(return_value=Response(200, json=TOKEN))


@pytest.fixture
def fresh_server_client():
    """Reset the server's cached API client around a call_tool test."""
    server_module._client = None
    yield
    server_module._client = None


class TestChangeInvoiceStatus:
    """Client behaviour for the change-status endpoint."""

    async def test_sends_patch_with_status(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_INVOICE)
            )
            client = SmallInvoiceClient()
            result = await client.change_invoice_status(10, "S")

            assert route.calls.last.request.method == "PATCH"
            assert json.loads(route.calls.last.request.content) == {"status": "S"}
            assert result["item"]["status"] == "S"
            await client.close()

    async def test_normalizes_lowercase(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_INVOICE)
            )
            client = SmallInvoiceClient()
            await client.change_invoice_status(10, "s")

            assert json.loads(route.calls.last.request.content) == {"status": "S"}
            await client.close()

    async def test_strips_whitespace(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_INVOICE)
            )
            client = SmallInvoiceClient()
            await client.change_invoice_status(10, "  dr  ")

            assert json.loads(route.calls.last.request.content) == {"status": "DR"}
            await client.close()

    async def test_empty_status_rejected(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="status code is required"):
            await client.change_invoice_status(10, "")
        await client.close()

    async def test_whitespace_status_rejected(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="status code is required"):
            await client.change_invoice_status(10, "   ")
        await client.close()

    async def test_none_status_rejected(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="status code is required"):
            await client.change_invoice_status(10, None)
        await client.close()

    async def test_no_request_on_invalid_status(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_INVOICE)
            )
            client = SmallInvoiceClient()
            with pytest.raises(ValueError):
                await client.change_invoice_status(10, "")

            assert route.call_count == 0
            await client.close()

    async def test_rejected_status_surfaces_api_error(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(
                return_value=Response(
                    422,
                    json={
                        "code": 1000,
                        "message": "Invalid data",
                        "meta": {
                            "errors": [
                                {"key": "status", "code": 1102, "message": "Invalid value"}
                            ]
                        },
                    },
                )
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.change_invoice_status(10, "ZZ")

            assert "Invalid value" in str(exc.value)
            await client.close()

    async def test_unknown_invoice_surfaces_error(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(
                return_value=Response(404, json={"message": "Entity not found"})
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.change_invoice_status(10, "S")

            assert "Entity not found" in str(exc.value)
            await client.close()

    async def test_forbidden_surfaces_error(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(return_value=Response(403, content=b""))
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.change_invoice_status(10, "S")

            assert "403" in str(exc.value)
            await client.close()

    async def test_targets_the_given_invoice(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(
                f"{BASE}/receivables/invoices/999/change-status"
            ).mock(return_value=Response(200, json=SENT_INVOICE))
            client = SmallInvoiceClient()
            await client.change_invoice_status(999, "S")

            assert route.call_count == 1
            await client.close()

    @pytest.mark.parametrize("status", ["DR", "S", "P", "D"])
    async def test_accepts_known_status_codes(self, mock_env, status):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_INVOICE)
            )
            client = SmallInvoiceClient()
            await client.change_invoice_status(10, status)

            assert json.loads(route.calls.last.request.content) == {"status": status}
            await client.close()


class TestCallToolChangeInvoiceStatus:
    """Tool wiring for change_invoice_status."""

    async def test_reports_new_status(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(return_value=Response(200, json=SENT_INVOICE))
            result = await call_tool(
                "change_invoice_status", {"invoice_id": 10, "status": "S"}
            )

        text = result[0].text
        assert "Invoice status changed!" in text
        assert "Number: 10001" in text
        assert "Status: S" in text

    async def test_passes_status_through(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.patch(STATUS_URL).mock(
                return_value=Response(200, json=SENT_INVOICE)
            )
            await call_tool("change_invoice_status", {"invoice_id": 10, "status": "d"})

            assert json.loads(route.calls.last.request.content) == {"status": "D"}

    async def test_api_error_reported(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.patch(STATUS_URL).mock(
                return_value=Response(422, json={"message": "Invalid data"})
            )
            result = await call_tool(
                "change_invoice_status", {"invoice_id": 10, "status": "ZZ"}
            )

        assert result[0].text.startswith("Error:")
        assert "Invalid data" in result[0].text

    async def test_missing_status_reported(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            result = await call_tool("change_invoice_status", {"invoice_id": 10})

        assert result[0].text.startswith("Error:")

    async def test_missing_invoice_id_reported(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            result = await call_tool("change_invoice_status", {"status": "S"})

        assert result[0].text.startswith("Error:")

    async def test_empty_status_reported(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            result = await call_tool(
                "change_invoice_status", {"invoice_id": 10, "status": "  "}
            )

        assert result[0].text.startswith("Error:")
        assert "status code is required" in result[0].text
