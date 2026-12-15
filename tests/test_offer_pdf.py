"""Tests for offer PDF download."""

import json
from pathlib import Path

import pytest
import respx
from httpx import Response

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.api_client import SmallInvoiceClient
from smallinvoice_mcp.server import call_tool, sanitize_pdf_filename

BASE = "https://api.smallinvoice.com/v2"
TOKEN = {"token_type": "Bearer", "expires_in": 43200, "access_token": "t"}
PDF_URL = f"{BASE}/receivables/offers/20/pdf"
PDF_BYTES = b"%PDF-1.7\n3 0 obj\n<</Type/Page>>\nendobj\n%%EOF\n"
PDF_HEADERS = {
    "content-type": "application/pdf",
    "content-disposition": "attachment; filename=Offer_10003.pdf",
}


def _token(mock):
    mock.post(f"{BASE}/auth/access-tokens").mock(return_value=Response(200, json=TOKEN))


@pytest.fixture
def fresh_server_client():
    server_module._client = None
    yield
    server_module._client = None


class TestGetOfferPdf:
    async def test_returns_document(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            client = SmallInvoiceClient()
            document = await client.get_offer_pdf(20)

            assert document.content == PDF_BYTES
            assert document.filename == "Offer_10003.pdf"
            await client.close()

    async def test_rejects_non_pdf(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(
                    200, content=b"<html>error</html>", headers={"content-type": "text/html"}
                )
            )
            client = SmallInvoiceClient()
            with pytest.raises(ValueError, match="offer 20"):
                await client.get_offer_pdf(20)
            await client.close()


class TestCallToolGetOfferPdf:
    async def test_saves_pdf_and_reports_path(self, mock_env, tmp_path, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            result = await call_tool(
                "get_offer_pdf", {"offer_id": 20, "output_path": str(tmp_path)}
            )

        data = json.loads(result[0].text)
        saved = Path(data["path"])
        assert data["offer_id"] == 20
        assert saved == tmp_path / "Offer_10003.pdf"
        assert saved.read_bytes() == PDF_BYTES

    async def test_fallback_filename_names_offer(self, mock_env, tmp_path, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(
                    200, content=PDF_BYTES, headers={"content-type": "application/pdf"}
                )
            )
            result = await call_tool(
                "get_offer_pdf", {"offer_id": 20, "output_path": str(tmp_path)}
            )

        assert json.loads(result[0].text)["filename"] == "offer_20.pdf"


def test_sanitize_fallback_kind():
    assert sanitize_pdf_filename(None, 7, kind="offer") == "offer_7.pdf"
    assert sanitize_pdf_filename(None, 7) == "invoice_7.pdf"
