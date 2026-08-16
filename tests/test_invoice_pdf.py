"""Tests for invoice PDF download and contact email exposure."""

import json
import tempfile
from pathlib import Path

import httpx
import pytest
import respx
from httpx import Response

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.api_client import SmallInvoiceClient
from smallinvoice_mcp.server import (
    call_tool,
    default_pdf_dir,
    resolve_pdf_path,
    sanitize_pdf_filename,
)

BASE = "https://api.smallinvoice.com/v2"
TOKEN = {"token_type": "Bearer", "expires_in": 43200, "access_token": "t"}
PDF_URL = f"{BASE}/receivables/invoices/10/pdf"
# Minimal but realistic payload: the client only checks the %PDF magic bytes.
PDF_BYTES = b"%PDF-1.7\n3 0 obj\n<</Type/Page>>\nendobj\n%%EOF\n"
PDF_HEADERS = {
    "content-type": "application/pdf",
    "content-disposition": "attachment; filename=Invoice_10001.pdf",
}


def _token(mock):
    mock.post(f"{BASE}/auth/access-tokens").mock(return_value=Response(200, json=TOKEN))


@pytest.fixture
def fresh_server_client():
    """Reset the server's cached API client around a call_tool test."""
    server_module._client = None
    yield
    server_module._client = None


@pytest.fixture
def pdf_dir(tmp_path, monkeypatch):
    """Point the default PDF output directory at a temp dir."""
    target = tmp_path / "out"
    monkeypatch.setenv("SMALLINVOICE_PDF_DIR", str(target))
    return target


class TestFilenameFromDisposition:
    """Content-Disposition parsing, including hostile values."""

    parse = staticmethod(SmallInvoiceClient._filename_from_disposition)

    def test_unquoted_filename(self):
        assert self.parse("attachment; filename=Invoice_10001.pdf") == "Invoice_10001.pdf"

    def test_quoted_filename(self):
        assert self.parse('attachment; filename="Invoice 10001.pdf"') == "Invoice 10001.pdf"

    def test_rfc5987_encoded_filename(self):
        header = "attachment; filename*=UTF-8''Rechnung%20f%C3%BCr%20Muster.pdf"
        assert self.parse(header) == "Rechnung für Muster.pdf"

    def test_rfc5987_wins_over_plain(self):
        header = "attachment; filename=\"fallback.pdf\"; filename*=UTF-8''echt.pdf"
        assert self.parse(header) == "echt.pdf"

    def test_rfc5987_unknown_charset_falls_back(self):
        header = "attachment; filename*=made-up-charset''name.pdf"
        assert self.parse(header) == "name.pdf"

    def test_rfc5987_without_charset_section(self):
        assert self.parse("attachment; filename*=plain%20name.pdf") == "plain name.pdf"

    def test_case_insensitive(self):
        assert self.parse("ATTACHMENT; FILENAME=Doc.pdf") == "Doc.pdf"

    def test_missing_header(self):
        assert self.parse(None) is None

    def test_empty_header(self):
        assert self.parse("") is None

    def test_header_without_filename(self):
        assert self.parse("inline") is None

    def test_empty_quoted_filename(self):
        assert self.parse('attachment; filename=""') is None

    def test_strips_posix_path_traversal(self):
        assert self.parse('attachment; filename="../../etc/passwd"') == "passwd"

    def test_strips_windows_path(self):
        assert self.parse('attachment; filename="..\\\\..\\\\evil.pdf"') == "evil.pdf"

    def test_ignores_trailing_parameters(self):
        header = "attachment; filename=Doc.pdf; size=123"
        assert self.parse(header) == "Doc.pdf"


class TestGetInvoicePdf:
    """The client fetches raw PDF bytes and validates them."""

    async def test_returns_document(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            client = SmallInvoiceClient()
            document = await client.get_invoice_pdf(10)

            assert document.content == PDF_BYTES
            assert document.content_type == "application/pdf"
            assert document.filename == "Invoice_10001.pdf"
            await client.close()

    async def test_sends_auth_and_accept_headers(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            client = SmallInvoiceClient()
            await client.get_invoice_pdf(10)

            headers = route.calls.last.request.headers
            assert headers["authorization"] == "Bearer t"
            assert headers["accept"] == "application/pdf"
            await client.close()

    async def test_without_content_disposition(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(
                    200, content=PDF_BYTES, headers={"content-type": "application/pdf"}
                )
            )
            client = SmallInvoiceClient()
            document = await client.get_invoice_pdf(10)

            assert document.filename is None
            await client.close()

    async def test_binary_payload_is_not_mangled(self, mock_env):
        payload = b"%PDF-1.7\n" + bytes(range(256)) * 40
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=payload, headers=PDF_HEADERS)
            )
            client = SmallInvoiceClient()
            document = await client.get_invoice_pdf(10)

            assert document.content == payload
            await client.close()

    async def test_reuses_token_across_calls(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            token_route = mock.post(f"{BASE}/auth/access-tokens").mock(
                return_value=Response(200, json=TOKEN)
            )
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            client = SmallInvoiceClient()
            await client.get_invoice_pdf(10)
            await client.get_invoice_pdf(10)

            assert token_route.call_count == 1
            await client.close()

    async def test_404_surfaces_error_body(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(404, json={"message": "Entity not found"})
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.get_invoice_pdf(10)

            assert "Entity not found" in str(exc.value)
            await client.close()

    async def test_403_missing_feature_surfaces_body(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(403, json={"message": "feature is missing"})
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.get_invoice_pdf(10)

            assert "feature is missing" in str(exc.value)
            await client.close()

    async def test_error_body_is_truncated(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(500, content=b"x" * 5000)
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.get_invoice_pdf(10)

            # 500 chars of body plus the status line, nowhere near the full 5000.
            assert len(str(exc.value)) < 1000
            await client.close()

    async def test_empty_error_body_leaves_no_dangling_separator(self, mock_env):
        # smallinvoice answers 403 with an empty body for foreign entities.
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(return_value=Response(403, content=b""))
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await client.get_invoice_pdf(10)

            assert "403" in str(exc.value)
            assert not str(exc.value).rstrip().endswith("-")
            await client.close()

    async def test_json_body_rejected(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, json={"item": {"id": 10}})
            )
            client = SmallInvoiceClient()
            with pytest.raises(ValueError, match="Expected a PDF"):
                await client.get_invoice_pdf(10)
            await client.close()

    async def test_empty_body_rejected(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=b"", headers={"content-type": "application/pdf"})
            )
            client = SmallInvoiceClient()
            with pytest.raises(ValueError, match="0 bytes"):
                await client.get_invoice_pdf(10)
            await client.close()

    async def test_html_body_rejected(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(
                    200, content=b"<html>login</html>", headers={"content-type": "text/html"}
                )
            )
            client = SmallInvoiceClient()
            with pytest.raises(ValueError, match="text/html"):
                await client.get_invoice_pdf(10)
            await client.close()

    async def test_missing_content_type_reported(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(PDF_URL)
            route.mock(return_value=Response(200, content=b"nope"))
            client = SmallInvoiceClient()
            with pytest.raises(ValueError) as exc:
                await client.get_invoice_pdf(10)

            # httpx supplies a default content type; the message stays useful either way.
            assert "Expected a PDF for invoice 10" in str(exc.value)
            await client.close()


class TestSanitizePdfFilename:
    """API-suggested filenames are made safe for the local filesystem."""

    def test_keeps_plain_name(self):
        assert sanitize_pdf_filename("Invoice_10001.pdf", 10) == "Invoice_10001.pdf"

    def test_none_falls_back_to_invoice_id(self):
        assert sanitize_pdf_filename(None, 10) == "invoice_10.pdf"

    def test_blank_falls_back(self):
        assert sanitize_pdf_filename("   ", 42) == "invoice_42.pdf"

    def test_dots_only_falls_back(self):
        assert sanitize_pdf_filename("...", 42) == "invoice_42.pdf"

    def test_appends_missing_suffix(self):
        assert sanitize_pdf_filename("Rechnung", 10) == "Rechnung.pdf"

    def test_uppercase_suffix_not_doubled(self):
        assert sanitize_pdf_filename("Rechnung.PDF", 10) == "Rechnung.PDF"

    def test_strips_traversal(self):
        assert sanitize_pdf_filename("../../etc/passwd", 10) == "passwd.pdf"

    def test_strips_windows_path(self):
        assert sanitize_pdf_filename(r"C:\temp\evil.pdf", 10) == "evil.pdf"

    def test_replaces_reserved_characters(self):
        assert sanitize_pdf_filename('a<b>c:"d|e?f*g.pdf', 10) == "a_b_c__d_e_f_g.pdf"

    def test_strips_control_characters(self):
        assert sanitize_pdf_filename("bad\x00name\x1f.pdf", 10) == "bad_name_.pdf"

    def test_keeps_unicode(self):
        assert sanitize_pdf_filename("Rechnung_Grün.pdf", 10) == "Rechnung_Grün.pdf"


class TestResolvePdfPath:
    """Output paths may be a directory, a file, or omitted entirely."""

    def test_default_dir_without_env(self, monkeypatch):
        monkeypatch.delenv("SMALLINVOICE_PDF_DIR", raising=False)
        expected = Path(tempfile.gettempdir()) / "smallinvoice-pdfs"
        assert default_pdf_dir() == expected

    def test_env_dir_is_used(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SMALLINVOICE_PDF_DIR", str(tmp_path / "pdfs"))
        target = resolve_pdf_path(None, "a.pdf")

        assert target == tmp_path / "pdfs" / "a.pdf"
        assert target.parent.is_dir()

    def test_env_dir_expands_user(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("SMALLINVOICE_PDF_DIR", "~/invoices")

        assert default_pdf_dir() == tmp_path / "invoices"

    def test_blank_env_falls_back_to_temp(self, monkeypatch):
        monkeypatch.setenv("SMALLINVOICE_PDF_DIR", "   ")
        expected = Path(tempfile.gettempdir()) / "smallinvoice-pdfs"

        assert default_pdf_dir() == expected

    def test_existing_directory(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SMALLINVOICE_PDF_DIR", str(tmp_path / "unused"))
        target = resolve_pdf_path(str(tmp_path), "a.pdf")

        assert target == tmp_path / "a.pdf"

    def test_missing_directory_is_created(self, tmp_path):
        target = resolve_pdf_path(str(tmp_path / "deep" / "nested"), "a.pdf")

        assert target == tmp_path / "deep" / "nested" / "a.pdf"
        assert target.parent.is_dir()

    def test_trailing_slash_is_a_directory(self, tmp_path):
        target = resolve_pdf_path(f"{tmp_path}/sub/", "a.pdf")

        assert target == tmp_path / "sub" / "a.pdf"

    def test_explicit_file_path(self, tmp_path):
        target = resolve_pdf_path(str(tmp_path / "custom.pdf"), "ignored.pdf")

        assert target == tmp_path / "custom.pdf"

    def test_explicit_file_path_creates_parent(self, tmp_path):
        target = resolve_pdf_path(str(tmp_path / "new" / "custom.pdf"), "a.pdf")

        assert target == tmp_path / "new" / "custom.pdf"
        assert target.parent.is_dir()

    def test_uppercase_suffix_is_a_file(self, tmp_path):
        target = resolve_pdf_path(str(tmp_path / "Custom.PDF"), "a.pdf")

        assert target == tmp_path / "Custom.PDF"

    def test_whitespace_only_path_uses_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SMALLINVOICE_PDF_DIR", str(tmp_path / "pdfs"))
        target = resolve_pdf_path("   ", "a.pdf")

        assert target == tmp_path / "pdfs" / "a.pdf"

    def test_file_path_expands_user(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        target = resolve_pdf_path("~/docs/inv.pdf", "a.pdf")

        assert target == tmp_path / "docs" / "inv.pdf"

    def test_directory_named_like_a_pdf_is_still_a_directory(self, tmp_path):
        odd = tmp_path / "archive.pdf"
        odd.mkdir()
        target = resolve_pdf_path(str(odd), "a.pdf")

        assert target == odd / "a.pdf"

    def test_existing_file_as_directory_is_rejected(self, tmp_path):
        blocker = tmp_path / "notes.txt"
        blocker.write_text("in the way")

        with pytest.raises(ValueError, match="not a directory"):
            resolve_pdf_path(str(blocker), "a.pdf")

    def test_file_path_under_an_existing_file_is_rejected(self, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("in the way")

        with pytest.raises(ValueError, match="not a directory"):
            resolve_pdf_path(str(blocker / "inv.pdf"), "a.pdf")


class TestCallToolGetInvoicePdf:
    """End to end wiring of the get_invoice_pdf tool."""

    async def test_saves_pdf_and_reports_path(self, mock_env, tmp_path, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(tmp_path)}
            )

        data = json.loads(result[0].text)
        saved = Path(data["path"])
        assert data["invoice_id"] == 10
        assert data["filename"] == "Invoice_10001.pdf"
        assert data["size_bytes"] == len(PDF_BYTES)
        assert data["content_type"] == "application/pdf"
        assert saved == tmp_path / "Invoice_10001.pdf"
        assert saved.read_bytes() == PDF_BYTES

    async def test_defaults_to_configured_dir(self, mock_env, pdf_dir, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            result = await call_tool("get_invoice_pdf", {"invoice_id": 10})

        data = json.loads(result[0].text)
        assert Path(data["path"]) == pdf_dir / "Invoice_10001.pdf"
        assert (pdf_dir / "Invoice_10001.pdf").read_bytes() == PDF_BYTES

    async def test_explicit_file_path(self, mock_env, tmp_path, fresh_server_client):
        destination = tmp_path / "mails" / "Rechnung.pdf"
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(destination)}
            )

        data = json.loads(result[0].text)
        assert Path(data["path"]) == destination
        assert destination.read_bytes() == PDF_BYTES

    async def test_fallback_filename(self, mock_env, tmp_path, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(
                    200, content=PDF_BYTES, headers={"content-type": "application/pdf"}
                )
            )
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(tmp_path)}
            )

        data = json.loads(result[0].text)
        assert data["filename"] == "invoice_10.pdf"
        assert (tmp_path / "invoice_10.pdf").exists()

    async def test_hostile_filename_stays_in_target_dir(
        self, mock_env, tmp_path, fresh_server_client
    ):
        target = tmp_path / "out"
        target.mkdir()
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(
                    200,
                    content=PDF_BYTES,
                    headers={
                        "content-type": "application/pdf",
                        "content-disposition": 'attachment; filename="../../escaped.pdf"',
                    },
                )
            )
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(target)}
            )

        data = json.loads(result[0].text)
        assert Path(data["path"]).parent == target
        assert not (tmp_path.parent / "escaped.pdf").exists()

    async def test_overwrites_existing_file(self, mock_env, tmp_path, fresh_server_client):
        existing = tmp_path / "Invoice_10001.pdf"
        existing.write_bytes(b"stale")
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(tmp_path)}
            )

        assert existing.read_bytes() == PDF_BYTES

    async def test_api_error_writes_nothing(self, mock_env, tmp_path, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(404, json={"message": "Entity not found"})
            )
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(tmp_path)}
            )

        assert result[0].text.startswith("Error:")
        assert "Entity not found" in result[0].text
        assert list(tmp_path.iterdir()) == []

    async def test_non_pdf_response_writes_nothing(
        self, mock_env, tmp_path, fresh_server_client
    ):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(return_value=Response(200, json={"item": {}}))
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(tmp_path)}
            )

        assert result[0].text.startswith("Error:")
        assert "Expected a PDF" in result[0].text
        assert list(tmp_path.iterdir()) == []

    async def test_blocked_output_path_reports_error(
        self, mock_env, tmp_path, fresh_server_client
    ):
        blocker = tmp_path / "notes.txt"
        blocker.write_text("in the way")
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(PDF_URL).mock(
                return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
            )
            result = await call_tool(
                "get_invoice_pdf", {"invoice_id": 10, "output_path": str(blocker)}
            )

        assert result[0].text.startswith("Error:")
        assert "not a directory" in result[0].text
        assert blocker.read_text() == "in the way"

    async def test_unwritable_directory_reports_error(
        self, mock_env, tmp_path, fresh_server_client
    ):
        locked = tmp_path / "locked"
        locked.mkdir(mode=0o500)
        try:
            with respx.mock(assert_all_called=False) as mock:
                _token(mock)
                mock.get(PDF_URL).mock(
                    return_value=Response(200, content=PDF_BYTES, headers=PDF_HEADERS)
                )
                result = await call_tool(
                    "get_invoice_pdf", {"invoice_id": 10, "output_path": str(locked)}
                )

            assert result[0].text.startswith("Error:")
            assert list(locked.iterdir()) == []
        finally:
            locked.chmod(0o700)

    async def test_missing_invoice_id_reports_error(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            result = await call_tool("get_invoice_pdf", {})

        assert result[0].text.startswith("Error:")


class TestListContactsEmail:
    """Contact emails are needed to send invoices by mail."""

    async def test_email_and_phone_are_returned(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": 111111111,
                                "name": "Fahrschule Muster",
                                "type": "C",
                                "email": "buchhaltung@example.ch",
                                "phone": "044 000 00 00",
                                "main_address_id": 222222222,
                            }
                        ]
                    },
                )
            )
            result = await call_tool("list_contacts", {"query": "Muster"})

        contact = json.loads(result[0].text)["contacts"][0]
        assert contact["email"] == "buchhaltung@example.ch"
        assert contact["phone"] == "044 000 00 00"
        assert contact["main_address_id"] == 222222222

    async def test_null_email_stays_null(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(
                    200,
                    json={"items": [{"id": 1, "name": "Beispiel AG", "email": None, "phone": None}]},
                )
            )
            result = await call_tool("list_contacts", {})

        contact = json.loads(result[0].text)["contacts"][0]
        assert contact["email"] is None
        assert contact["phone"] is None

    async def test_missing_email_key_is_none(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(200, json={"items": [{"id": 1, "name": "No Email Co"}]})
            )
            result = await call_tool("list_contacts", {})

        contact = json.loads(result[0].text)["contacts"][0]
        assert contact["email"] is None
        assert contact["phone"] is None
        assert contact["addresses"] == []

    async def test_unicode_email_and_name(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(
                    200,
                    json={
                        "items": [
                            {"id": 1, "name": "Bäckerei Müller", "email": "grüezi@example.ch"}
                        ]
                    },
                )
            )
            result = await call_tool("list_contacts", {})

        assert "Bäckerei Müller" in result[0].text
        assert json.loads(result[0].text)["contacts"][0]["email"] == "grüezi@example.ch"

    async def test_multiple_contacts_keep_their_emails(self, mock_env, fresh_server_client):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(
                    200,
                    json={
                        "items": [
                            {"id": 1, "name": "A", "email": "a@example.ch"},
                            {"id": 2, "name": "B", "email": None},
                            {"id": 3, "name": "C", "email": "c@example.ch"},
                        ]
                    },
                )
            )
            result = await call_tool("list_contacts", {})

        data = json.loads(result[0].text)
        assert data["total_count"] == 3
        assert [c["email"] for c in data["contacts"]] == [
            "a@example.ch",
            None,
            "c@example.ch",
        ]
