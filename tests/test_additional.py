"""Additional coverage: OAuth flow, CLI, list formatting, extra status codes,
network errors, default contact/address fallback, business config edge cases."""

import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import respx
from httpx import Response

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.api_client import SmallInvoiceClient


# ---------------------------------------------------------------------------
# 1. OAuth token flow: fetch, cache, refresh-on-expiry
# ---------------------------------------------------------------------------

class TestOAuthTokenFlow:
    @pytest.mark.asyncio
    async def test_token_fetched_on_first_call(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            token_route = mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            assert api_client._token is None
            await api_client.list_offers()
            assert token_route.call_count == 1
            assert api_client._token is not None
            assert api_client._token.access_token == "test_access_token"
        await api_client.close()

    @pytest.mark.asyncio
    async def test_token_cached_across_calls(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            token_route = mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            await api_client.list_offers()
            await api_client.list_offers()
            await api_client.list_offers()
            assert token_route.call_count == 1
        await api_client.close()

    @pytest.mark.asyncio
    async def test_token_refreshed_when_expired(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            token_route = mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            await api_client.list_offers()
            # Force token expiry
            api_client._token.expires_at = time.time() - 1
            await api_client.list_offers()
            assert token_route.call_count == 2
        await api_client.close()

    @pytest.mark.asyncio
    async def test_token_request_uses_configured_scope(
        self, api_client, mock_token_response
    ):
        captured = {}

        def capture(request):
            captured["body"] = json.loads(request.content)
            return Response(200, json=mock_token_response)

        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(side_effect=capture)
            mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            await api_client.list_offers()
        assert captured["body"]["scope"] == "configuration contact offer invoice"
        assert captured["body"]["grant_type"] == "client_credentials"
        assert captured["body"]["client_id"] == "test_client_id"
        await api_client.close()

    def test_missing_credentials_raises(self, monkeypatch):
        monkeypatch.delenv("SMALLINVOICE_CLIENT_ID", raising=False)
        monkeypatch.delenv("SMALLINVOICE_CLIENT_SECRET", raising=False)
        with pytest.raises(ValueError, match="CLIENT_ID"):
            SmallInvoiceClient()


# ---------------------------------------------------------------------------
# 2. CLI entry point (local stdio server)
# --------------------------------------------------------class TestCliArgs:
    def test_cli_runs_stdio_server(self, mock_env):
        with patch.object(sys, "argv", ["smallinvoice-mcp"]), \
             patch.object(server_module, "asyncio") as mock_asyncio, \
             patch.object(server_module, "run_stdio_server") as mock_stdio:
            server_module.main()
        mock_asyncio.run.assert_called_once()
        mock_stdio.assert_called_once()

    def test_cli_rejects_unknown_flags(self, mock_env):
        """Old hosting flags must fail loudly rather than start a stdio server."""
        for argv in (
            ["smallinvoice-mcp", "--http"],
            ["smallinvoice-mcp", "--port", "8000"],
        ):
            with patch.object(sys, "argv", argv), \
                 patch.object(server_module, "run_stdio_server") as mock_stdio:
                with pytest.raises(SystemExit):
                    server_module.main()
                mock_stdio.assert_not_called()

    def test_cli_keyboard_interrupt_exits_cleanly(self, mock_env):
        with patch.object(sys, "argv", ["smallinvoice-mcp"]), \
             patch.object(server_module.asyncio, "run", side_effect=KeyboardInterrupt):
            server_module.main()  # Must not raise


  # Must not raise


# ---------------------------------------------------------------------------
# 3. list_offers formatting (parallel to existing list_invoices formatting)
# ---------------------------------------------------------------------------

class TestListOffersFormatting:
    @pytest.mark.asyncio
    async def test_list_offers_formatted_fields(self, mock_env, mock_api):
        result = await server_module.call_tool("list_offers", {})
        payload = json.loads(result[0].text)
        assert "offers" in payload
        assert payload["total_count"] == 1
        offer = payload["offers"][0]
        assert offer["id"] == 1
        assert offer["number"] == "OFF-001"
        assert offer["total"] == 1500.00
        assert offer["currency"] == "CHF"
        assert offer["status"] == "DR"
        assert offer["valid_until"] == "2024-02-14"
        # Reset for next test — module-level client holds stale token otherwise
        server_module._client = None

    @pytest.mark.asyncio
    async def test_list_offers_passes_query(
        self, mock_env, mock_token_response, mock_offers_list
    ):
        captured = {}

        def capture(request):
            captured["url"] = str(request.url)
            return Response(200, json=mock_offers_list)

        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
                side_effect=capture
            )
            await server_module.call_tool("list_offers", {"query": "acme"})
        assert "q=acme" in captured["url"]
        server_module._client = None


# ---------------------------------------------------------------------------
# 4. Status code mapping: 403/404/429
# ---------------------------------------------------------------------------

class TestAdditionalStatusCodes:
    @pytest.mark.asyncio
    async def test_403_forbidden(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers/1").mock(
                return_value=Response(403, json={"error": "Forbidden"})
            )
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await api_client.get_offer(1)
            assert exc.value.response.status_code == 403
        await api_client.close()

    @pytest.mark.asyncio
    async def test_404_not_found(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers/999").mock(
                return_value=Response(404, json={"error": "Not Found"})
            )
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await api_client.get_offer(999)
            assert exc.value.response.status_code == 404
        await api_client.close()

    @pytest.mark.asyncio
    async def test_429_rate_limited(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/invoices").mock(
                return_value=Response(429, json={"error": "Too Many Requests"})
            )
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await api_client.list_invoices()
            assert exc.value.response.status_code == 429
        await api_client.close()


# ---------------------------------------------------------------------------
# 5. Network errors (timeout, connection error)
# ---------------------------------------------------------------------------

class TestNetworkErrors:
    @pytest.mark.asyncio
    async def test_read_timeout(self, api_client, mock_token_response):
        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(return_value=Response(200, json=mock_token_response))
            mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
                side_effect=httpx.ReadTimeout("timed out")
            )
            with pytest.raises(httpx.ReadTimeout):
                await api_client.list_offers()
        await api_client.close()

    @pytest.mark.asyncio
    async def test_connect_error(self, api_client):
        with respx.mock(assert_all_called=False) as mock:
            mock.post(
                "https://api.smallinvoice.com/v2/auth/access-tokens"
            ).mock(side_effect=httpx.ConnectError("connection refused"))
            with pytest.raises(httpx.ConnectError):
                await api_client.list_offers()
        await api_client.close()


# ---------------------------------------------------------------------------
# 6. Default contact/address fallback in payloads
# ---------------------------------------------------------------------------

class TestDefaultContactAddressFallback:
    @pytest.mark.asyncio
    async def test_create_offer_uses_env_defaults(
        self, api_client, mock_api_with_request_capture
    ):
        _, captured = mock_api_with_request_capture
        await api_client.create_offer(
            positions=[{"name": "X", "price": 10.0}]
        )
        payload = captured[0]["content"]
        assert payload["contact_id"] == 12345
        assert payload["contact_address_id"] == 67890
        await api_client.close()

    @pytest.mark.asyncio
    async def test_create_offer_explicit_overrides_default(
        self, api_client, mock_api_with_request_capture
    ):
        _, captured = mock_api_with_request_capture
        await api_client.create_offer(
            positions=[{"name": "X", "price": 10.0}],
            contact_id=999,
            contact_address_id=888,
        )
        payload = captured[0]["content"]
        assert payload["contact_id"] == 999
        assert payload["contact_address_id"] == 888
        await api_client.close()

    @pytest.mark.asyncio
    async def test_create_invoice_uses_env_defaults(
        self, api_client, mock_api_with_request_capture
    ):
        _, captured = mock_api_with_request_capture
        await api_client.create_invoice(
            positions=[{"name": "X", "price": 10.0}]
        )
        payload = captured[0]["content"]
        assert payload["contact_id"] == 12345
        assert payload["contact_address_id"] == 67890
        await api_client.close()

    @pytest.mark.asyncio
    async def test_create_invoice_explicit_overrides_default(
        self, api_client, mock_api_with_request_capture
    ):
        _, captured = mock_api_with_request_capture
        await api_client.create_invoice(
            positions=[{"name": "X", "price": 10.0}],
            contact_id=111,
            contact_address_id=222,
        )
        payload = captured[0]["content"]
        assert payload["contact_id"] == 111
        assert payload["contact_address_id"] == 222
        await api_client.close()


# ---------------------------------------------------------------------------
# 7. Business config edge cases
# ---------------------------------------------------------------------------

class TestBusinessConfigEdgeCases:
    def test_malformed_json_raises(self, monkeypatch, tmp_path):
        bad = tmp_path / "business_config.json"
        bad.write_text("{ not valid json", encoding="utf-8")
        # Redirect load_business_config to our malformed file
        monkeypatch.setattr(
            server_module, "load_business_config",
            lambda: json.loads(bad.read_text())
        )
        server_module._business_config = None
        with pytest.raises(json.JSONDecodeError):
            server_module.get_business_config()
        server_module._business_config = None

    def test_empty_json_object(self, monkeypatch, tmp_path):
        empty = tmp_path / "business_config.json"
        empty.write_text("{}", encoding="utf-8")
        monkeypatch.setattr(
            server_module, "load_business_config",
            lambda: json.loads(empty.read_text())
        )
        server_module._business_config = None
        assert server_module.get_business_config() == {}
        server_module._business_config = None

    def test_missing_file_returns_defaults(self, monkeypatch, tmp_path):
        monkeypatch.delenv("SMALLINVOICE_BUSINESS_CONFIG", raising=False)
        monkeypatch.setattr(
            server_module, "business_config_candidates",
            lambda: [tmp_path / "absent.json"],
        )
        config = server_module.load_business_config()
        assert config == server_module.DEFAULT_BUSINESS_CONFIG
        # A copy, so callers cannot mutate the module-level defaults.
        config["invoice_defaults"]["due_days"] = 99
        assert server_module.DEFAULT_BUSINESS_CONFIG["invoice_defaults"]["due_days"] == 30


class TestBusinessConfigLookup:
    """Where load_business_config looks for its file."""

    def test_env_var_points_at_file(self, monkeypatch, tmp_path):
        cfg = tmp_path / "custom.json"
        cfg.write_text(json.dumps({"company": {"name": "Muster AG"}}), encoding="utf-8")
        monkeypatch.setenv("SMALLINVOICE_BUSINESS_CONFIG", str(cfg))
        assert server_module.load_business_config() == {"company": {"name": "Muster AG"}}

    def test_env_var_is_the_only_candidate(self, monkeypatch, tmp_path):
        monkeypatch.setenv("SMALLINVOICE_BUSINESS_CONFIG", str(tmp_path / "x.json"))
        assert server_module.business_config_candidates() == [tmp_path / "x.json"]

    def test_env_var_expands_home(self, monkeypatch):
        monkeypatch.setenv("SMALLINVOICE_BUSINESS_CONFIG", "~/biz.json")
        [candidate] = server_module.business_config_candidates()
        assert candidate == server_module.Path.home() / "biz.json"

    def test_env_var_missing_file_raises(self, monkeypatch, tmp_path):
        missing = tmp_path / "missing.json"
        monkeypatch.setenv("SMALLINVOICE_BUSINESS_CONFIG", str(missing))
        with pytest.raises(FileNotFoundError, match="SMALLINVOICE_BUSINESS_CONFIG"):
            server_module.load_business_config()

    def test_blank_env_var_is_ignored(self, monkeypatch):
        monkeypatch.setenv("SMALLINVOICE_BUSINESS_CONFIG", "   ")
        candidates = server_module.business_config_candidates()
        assert len(candidates) == 2

    def test_default_candidates_order(self, monkeypatch):
        monkeypatch.delenv("SMALLINVOICE_BUSINESS_CONFIG", raising=False)
        checkout, user = server_module.business_config_candidates()
        assert checkout.name == "business_config.json"
        assert checkout.parent == server_module.Path(server_module.__file__).parent.parent.parent
        assert user == (
            server_module.Path.home() / ".config" / "smallinvoice-mcp" / "business_config.json"
        )

    def test_first_existing_candidate_wins(self, monkeypatch, tmp_path):
        monkeypatch.delenv("SMALLINVOICE_BUSINESS_CONFIG", raising=False)
        first = tmp_path / "first.json"
        second = tmp_path / "second.json"
        second.write_text('{"source": "second"}', encoding="utf-8")
        monkeypatch.setattr(
            server_module, "business_config_candidates", lambda: [first, second]
        )
        assert server_module.load_business_config() == {"source": "second"}
        first.write_text('{"source": "first"}', encoding="utf-8")
        assert server_module.load_business_config() == {"source": "first"}

    def test_directory_is_not_a_config_file(self, monkeypatch, tmp_path):
        monkeypatch.delenv("SMALLINVOICE_BUSINESS_CONFIG", raising=False)
        folder = tmp_path / "business_config.json"
        folder.mkdir()
        monkeypatch.setattr(
            server_module, "business_config_candidates", lambda: [folder]
        )
        assert server_module.load_business_config() == server_module.DEFAULT_BUSINESS_CONFIG

    def test_example_file_matches_default_shape(self):
        example = (
            server_module.Path(__file__).parent.parent / "business_config.example.json"
        )
        data = json.loads(example.read_text(encoding="utf-8"))
        assert set(data) == set(server_module.DEFAULT_BUSINESS_CONFIG)
        assert data["offer_defaults"] == server_module.DEFAULT_BUSINESS_CONFIG["offer_defaults"]
        assert data["invoice_defaults"] == server_module.DEFAULT_BUSINESS_CONFIG["invoice_defaults"]


# ---------------------------------------------------------------------------
# 8. Optional integer settings from the environment
# ---------------------------------------------------------------------------

class TestOptionalIntegerEnv:
    @pytest.mark.parametrize("value", ["", "   "])
    def test_blank_values_mean_not_configured(self, mock_env, monkeypatch, value):
        from smallinvoice_mcp.api_client import SmallInvoiceClient

        monkeypatch.setenv("SMALLINVOICE_DEFAULT_CONTACT_ID", value)
        monkeypatch.setenv("SMALLINVOICE_DEFAULT_ADDRESS_ID", value)
        monkeypatch.setenv("SMALLINVOICE_DEFAULT_ISR_ID", value)
        client = SmallInvoiceClient()
        assert client.default_contact_id == 0
        assert client.default_address_id == 0
        assert client.default_isr_id == 0

    def test_whitespace_around_number_is_ignored(self, mock_env, monkeypatch):
        from smallinvoice_mcp.api_client import SmallInvoiceClient

        monkeypatch.setenv("SMALLINVOICE_DEFAULT_ISR_ID", " 42 ")
        assert SmallInvoiceClient().default_isr_id == 42

    def test_invalid_value_names_the_variable(self, mock_env, monkeypatch):
        from smallinvoice_mcp.api_client import SmallInvoiceClient

        monkeypatch.setenv("SMALLINVOICE_DEFAULT_ISR_ID", "abc")
        with pytest.raises(ValueError, match="SMALLINVOICE_DEFAULT_ISR_ID"):
            SmallInvoiceClient()
