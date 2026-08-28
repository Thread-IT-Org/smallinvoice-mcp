"""Tests for contact assignment, address resolution, and QR/ISR defaults."""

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
INVOICE = {"item": {"id": 10, "number": "INV-001", "currency": "CHF", "total": 100.0, "status": "DR"}}
OFFER = {"item": {"id": 20, "number": "OF-001", "currency": "CHF", "total": 100.0, "status": "DR"}}


def _token(mock):
    mock.post(f"{BASE}/auth/access-tokens").mock(return_value=Response(200, json=TOKEN))


class TestQrIsrDefaults:
    """The configured QR/ISR slip is attached to new invoices automatically."""

    async def test_create_invoice_applies_default_isr(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient(default_isr_id=123456789)
            await client.create_invoice(positions=[{"name": "S", "price": 100}])

            payload = json.loads(route.calls.last.request.content)
            assert payload["isr_id"] == 123456789
            assert payload["isr_position"] == "L"
            await client.close()

    async def test_create_invoice_isr_override(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient(default_isr_id=123456789)
            await client.create_invoice(
                positions=[{"name": "S", "price": 100}], isr_id=99, isr_position="R"
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["isr_id"] == 99
            assert payload["isr_position"] == "R"
            await client.close()

    async def test_create_invoice_no_isr_when_unconfigured(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            # default_isr_id falls back to 0 (env var not set by mock_env)
            client = SmallInvoiceClient()
            await client.create_invoice(positions=[{"name": "S", "price": 100}])

            payload = json.loads(route.calls.last.request.content)
            assert "isr_id" not in payload
            assert "isr_position" not in payload
            await client.close()


class TestContactAssignment:
    """contact_id assigns the customer; the address is resolved automatically."""

    async def test_explicit_contact_and_address(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            # No /addresses route mocked: resolution must NOT be called when the
            # address is provided explicitly (respx would raise otherwise).
            client = SmallInvoiceClient()
            await client.create_invoice(
                positions=[{"name": "S", "price": 1}],
                contact_id=555,
                contact_address_id=333,
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 333
            await client.close()

    async def test_contact_id_resolves_main_address(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(
                    200,
                    json={"items": [{"id": 111, "main": False}, {"id": 222, "main": True}]},
                )
            )
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient()
            await client.create_invoice(
                positions=[{"name": "S", "price": 1}], contact_id=555
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 222  # the main address
            await client.close()

    async def test_address_falls_back_to_default_when_resolution_fails(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": []})
            )
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient()  # default_address_id = 67890 from mock_env
            await client.create_invoice(
                positions=[{"name": "S", "price": 1}], contact_id=555
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_address_id"] == 67890
            await client.close()

    async def test_update_invoice_reassign_contact_and_isr(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": [{"id": 222, "main": True}]})
            )
            route = mock.put(f"{BASE}/receivables/invoices/10").mock(
                return_value=Response(200, json=INVOICE)
            )
            client = SmallInvoiceClient()
            await client.update_invoice(invoice_id=10, contact_id=555, isr_id=42)

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 222
            assert payload["isr_id"] == 42
            assert payload["isr_position"] == "L"
            await client.close()


class TestListContactNames:
    """The list endpoints name the customer, not just its id."""

    async def test_invoice_list_asks_for_the_contact_name(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(f"{BASE}/receivables/invoices").mock(
                return_value=Response(200, json={"items": []})
            )
            client = SmallInvoiceClient()
            await client.list_invoices()

            assert route.calls.last.request.url.params["with"] == "positions,contact_name"
            await client.close()

    async def test_offer_list_asks_for_the_contact_name(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(f"{BASE}/receivables/offers").mock(
                return_value=Response(200, json={"items": []})
            )
            client = SmallInvoiceClient()
            await client.list_offers()

            assert route.calls.last.request.url.params["with"] == "positions,contact_name"
            await client.close()

    async def test_list_invoices_tool_shows_the_name(self, mock_env):
        """Without this a draft in the list cannot be told apart by customer."""
        server_module._client = None
        listing = {"items": [{
            "id": 1, "number": "10003", "contact_name": "Beispiel GmbH",
            "date": "2026-08-27", "due": "2026-09-11", "total": 110.0,
            "total_paid": 0.0, "currency": "CHF", "status": "DR",
        }]}
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/receivables/invoices").mock(
                return_value=Response(200, json=listing)
            )
            result = await call_tool("list_invoices", {})

        parsed = json.loads(result[0].text)
        assert parsed["invoices"][0]["contact_name"] == "Beispiel GmbH"
        server_module._client = None

    async def test_list_offers_tool_shows_the_name(self, mock_env):
        server_module._client = None
        listing = {"items": [{
            "id": 2, "number": "10004", "contact_name": "Fahrschule Muster",
            "date": "2026-08-29", "valid_until": "2026-09-30", "total": 6494.7,
            "currency": "CHF", "status": "DR",
        }]}
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/receivables/offers").mock(
                return_value=Response(200, json=listing)
            )
            result = await call_tool("list_offers", {})

        parsed = json.loads(result[0].text)
        assert parsed["offers"][0]["contact_name"] == "Fahrschule Muster"
        server_module._client = None


class TestOfferContactAssignment:
    """Offers take a contact the same way invoices do."""

    async def test_explicit_contact_and_address(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/offers").mock(
                return_value=Response(201, json=OFFER)
            )
            # No /addresses route mocked: an explicit address must skip resolution.
            client = SmallInvoiceClient()
            await client.create_offer(
                positions=[{"name": "S", "price": 1}],
                contact_id=555,
                contact_address_id=333,
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 333
            await client.close()

    async def test_contact_id_resolves_main_address(self, mock_env):
        """Without this the offer would carry the default contact's address."""
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(
                    200,
                    json={"items": [{"id": 111, "main": False}, {"id": 222, "main": True}]},
                )
            )
            route = mock.post(f"{BASE}/receivables/offers").mock(
                return_value=Response(201, json=OFFER)
            )
            client = SmallInvoiceClient()
            await client.create_offer(
                positions=[{"name": "S", "price": 1}], contact_id=555
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 222  # the main address
            await client.close()

    async def test_address_falls_back_to_default_when_resolution_fails(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": []})
            )
            mock.get(f"{BASE}/contacts/555").mock(
                return_value=Response(200, json={"item": {"id": 555}})
            )
            route = mock.post(f"{BASE}/receivables/offers").mock(
                return_value=Response(201, json=OFFER)
            )
            client = SmallInvoiceClient()  # default_address_id = 67890 from mock_env
            await client.create_offer(
                positions=[{"name": "S", "price": 1}], contact_id=555
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_address_id"] == 67890
            await client.close()

    async def test_no_contact_keeps_the_configured_defaults(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/offers").mock(
                return_value=Response(201, json=OFFER)
            )
            client = SmallInvoiceClient()
            await client.create_offer(positions=[{"name": "S", "price": 1}])

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 12345
            assert payload["contact_address_id"] == 67890
            await client.close()

    async def test_update_offer_reassigns_contact(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": [{"id": 222, "main": True}]})
            )
            route = mock.put(f"{BASE}/receivables/offers/20").mock(
                return_value=Response(200, json=OFFER)
            )
            client = SmallInvoiceClient()
            await client.update_offer(offer_id=20, contact_id=555)

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 222
            await client.close()

    async def test_update_offer_without_contact_leaves_it_alone(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.put(f"{BASE}/receivables/offers/20").mock(
                return_value=Response(200, json=OFFER)
            )
            client = SmallInvoiceClient()
            await client.update_offer(offer_id=20, notes="n")

            payload = json.loads(route.calls.last.request.content)
            assert "contact_id" not in payload
            assert "contact_address_id" not in payload
            await client.close()


class TestOfferContactTools:
    """The MCP offer tools expose and forward the contact arguments."""

    async def test_offer_schemas_accept_contact_arguments(self):
        from smallinvoice_mcp.server import list_tools

        tools = {t.name: t for t in await list_tools()}
        for name in ("create_offer", "update_offer"):
            properties = tools[name].input_schema["properties"]
            assert "contact_id" in properties, name
            assert "contact_address_id" in properties, name
        assert "reassigned manually" not in tools["create_offer"].description

    async def test_create_offer_tool_forwards_the_contact(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": [{"id": 222, "main": True}]})
            )
            route = mock.post(f"{BASE}/receivables/offers").mock(
                return_value=Response(201, json=OFFER)
            )
            result = await call_tool(
                "create_offer",
                {"positions": [{"name": "S", "price": 1}], "contact_id": 555},
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 222
            assert "Offer created successfully" in result[0].text
        server_module._client = None

    async def test_update_offer_tool_forwards_the_contact(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.put(f"{BASE}/receivables/offers/20").mock(
                return_value=Response(200, json=OFFER)
            )
            await call_tool(
                "update_offer",
                {"offer_id": 20, "contact_id": 555, "contact_address_id": 333},
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 333
        server_module._client = None


class TestContactAndIsrListing:
    """list_contacts / list_isrs lookups."""

    async def test_list_contacts(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(f"{BASE}/contacts").mock(
                return_value=Response(
                    200,
                    json={"items": [{"id": 1, "name": "Beispiel Raum GmbH", "addresses": [{"id": 9}]}]},
                )
            )
            client = SmallInvoiceClient()
            res = await client.list_contacts(query="Raum")

            assert res["items"][0]["id"] == 1
            assert res["items"][0]["name"] == "Beispiel Raum GmbH"
            # query is passed through; no invalid `with` key is sent
            assert route.calls.last.request.url.params["q"] == "Raum"
            assert "with" not in route.calls.last.request.url.params
            await client.close()

    async def test_list_isrs(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/receivables/configuration/isrs").mock(
                return_value=Response(200, json={"items": [{"id": 123456789, "name": "Bank QR"}]})
            )
            client = SmallInvoiceClient()
            res = await client.list_isrs()

            assert res["items"][0]["id"] == 123456789
            await client.close()

    async def test_list_contacts_caps_limit_and_paginates(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(f"{BASE}/contacts").mock(
                return_value=Response(200, json={"items": []})
            )
            client = SmallInvoiceClient()
            await client.list_contacts(query="x", limit=500, offset=40)

            params = route.calls.last.request.url.params
            assert params["limit"] == "200"  # capped
            assert params["offset"] == "40"
            await client.close()


def _invalid_scopes_response(invalid):
    """Build a smallinvoice token error flagging the given scopes as invalid."""
    hint = "Invalid scopes: [" + ", ".join(f"`{s}`" for s in invalid) + "]"
    return Response(
        400,
        json={
            "code": 12,
            "message": "Some of the requested scopes are invalid, unknown, or malformed",
            "meta": {"error_type": "invalid_scopes", "hint": hint},
        },
    )


class TestTokenScopeNegotiation:
    """The token request drops scopes the credential is not authorized for."""

    async def test_drops_unauthorized_scopes_and_retries(self, mock_env):
        # contact + configuration are not enabled on the credential.
        scopes = []

        def token_handler(request):
            scope = json.loads(request.content)["scope"]
            scopes.append(scope)
            requested = set(scope.split())
            invalid = requested & {"contact", "configuration"}
            if invalid:
                return _invalid_scopes_response(invalid)
            return Response(200, json=TOKEN)

        with respx.mock(assert_all_called=False) as mock:
            mock.post(f"{BASE}/auth/access-tokens").mock(side_effect=token_handler)
            mock.get(f"{BASE}/receivables/invoices").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            client = SmallInvoiceClient()
            await client.list_invoices()

            assert scopes == ["configuration contact offer invoice", "offer invoice"]
            assert client._token.access_token == "t"
            assert client.granted_scope == "offer invoice"
            await client.close()

    async def test_partial_enablement_keeps_authorized_scope(self, mock_env):
        # Only `contact` is missing; `configuration` is enabled.
        scopes = []

        def token_handler(request):
            scope = json.loads(request.content)["scope"]
            scopes.append(scope)
            if "contact" in scope.split():
                return _invalid_scopes_response({"contact"})
            return Response(200, json=TOKEN)

        with respx.mock(assert_all_called=False) as mock:
            mock.post(f"{BASE}/auth/access-tokens").mock(side_effect=token_handler)
            mock.get(f"{BASE}/receivables/invoices").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            client = SmallInvoiceClient()
            await client.list_invoices()

            assert scopes == [
                "configuration contact offer invoice",
                "configuration offer invoice",
            ]
            assert client.granted_scope == "configuration offer invoice"
            await client.close()

    async def test_no_retry_when_full_scope_works(self, mock_env):
        scopes = []

        def token_handler(request):
            scopes.append(json.loads(request.content)["scope"])
            return Response(200, json=TOKEN)

        with respx.mock(assert_all_called=False) as mock:
            mock.post(f"{BASE}/auth/access-tokens").mock(side_effect=token_handler)
            mock.get(f"{BASE}/receivables/invoices").mock(
                return_value=Response(200, json={"items": [], "pagination": {}})
            )
            client = SmallInvoiceClient()
            await client.list_invoices()

            assert scopes == ["configuration contact offer invoice"]  # one attempt
            assert client.granted_scope == "configuration contact offer invoice"
            await client.close()

    async def test_raises_when_token_fails_without_scope_hint(self, mock_env):
        # A non-scope error (e.g. bad credentials) is surfaced, not looped.
        with respx.mock(assert_all_called=False) as mock:
            mock.post(f"{BASE}/auth/access-tokens").mock(
                return_value=Response(401, json={"error": "invalid_client"})
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError) as exc_info:
                await client.list_invoices()

            assert exc_info.value.response.status_code == 401
            await client.close()


class TestAddressResolution:
    """_resolve_main_address_id picks the right address across shapes."""

    async def _resolve(self, addresses_response_status, addresses_json, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/7/addresses").mock(
                return_value=Response(addresses_response_status, json=addresses_json)
            )
            client = SmallInvoiceClient()
            result = await client._resolve_main_address_id(7)
            await client.close()
            return result

    async def test_picks_is_main_variant(self, mock_env):
        result = await self._resolve(
            200, {"items": [{"id": 1}, {"id": 2, "is_main": True}]}, mock_env
        )
        assert result == 2

    async def test_picks_default_variant(self, mock_env):
        result = await self._resolve(
            200, {"items": [{"id": 1}, {"id": 9, "default": True}]}, mock_env
        )
        assert result == 9

    async def test_falls_back_to_first_when_no_main(self, mock_env):
        result = await self._resolve(200, {"items": [{"id": 4}, {"id": 5}]}, mock_env)
        assert result == 4

    async def test_returns_none_on_empty(self, mock_env):
        result = await self._resolve(200, {"items": []}, mock_env)
        assert result is None

    async def test_returns_none_on_endpoint_error(self, mock_env):
        # A 500 from the addresses endpoint must not crash invoice creation.
        result = await self._resolve(500, {"error": "boom"}, mock_env)
        assert result is None


class TestCreateInvoiceEdgeCases:
    """Edge cases for create_invoice contact/ISR handling."""

    async def test_isr_id_zero_opts_out(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient(default_isr_id=123456789)
            await client.create_invoice(positions=[{"name": "S", "price": 1}], isr_id=0)

            payload = json.loads(route.calls.last.request.content)
            assert "isr_id" not in payload  # 0 suppresses the slip
            await client.close()

    async def test_explicit_address_without_contact_skips_resolution(self, mock_env):
        # contact_address_id given, contact_id omitted: default contact, no lookup.
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient()
            await client.create_invoice(
                positions=[{"name": "S", "price": 1}], contact_address_id=333
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 12345  # default from mock_env
            assert payload["contact_address_id"] == 333
            await client.close()

    async def test_contact_and_default_isr_together(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": [{"id": 222, "main": True}]})
            )
            route = mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            client = SmallInvoiceClient(default_isr_id=123456789)
            await client.create_invoice(
                positions=[{"name": "S", "price": 1}], contact_id=555
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert payload["contact_address_id"] == 222
            assert payload["isr_id"] == 123456789
            await client.close()


class TestUpdateInvoiceEdgeCases:
    """Edge cases for update_invoice contact/ISR handling."""

    async def test_isr_position_only(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.put(f"{BASE}/receivables/invoices/10").mock(
                return_value=Response(200, json=INVOICE)
            )
            client = SmallInvoiceClient()
            await client.update_invoice(invoice_id=10, isr_position="R")

            payload = json.loads(route.calls.last.request.content)
            assert payload == {"isr_position": "R"}
            await client.close()

    async def test_address_only(self, mock_env):
        # contact_address_id without contact_id: no resolution call, address set.
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.put(f"{BASE}/receivables/invoices/10").mock(
                return_value=Response(200, json=INVOICE)
            )
            client = SmallInvoiceClient()
            await client.update_invoice(invoice_id=10, contact_address_id=333)

            payload = json.loads(route.calls.last.request.content)
            assert payload == {"contact_address_id": 333}
            await client.close()

    async def test_contact_with_failed_resolution_sends_contact_only(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(500, json={"error": "boom"})
            )
            route = mock.put(f"{BASE}/receivables/invoices/10").mock(
                return_value=Response(200, json=INVOICE)
            )
            client = SmallInvoiceClient()
            await client.update_invoice(invoice_id=10, contact_id=555)

            payload = json.loads(route.calls.last.request.content)
            assert payload["contact_id"] == 555
            assert "contact_address_id" not in payload
            await client.close()


class TestServerNewTools:
    """call_tool wiring for list_contacts / list_isrs and pass-through."""

    async def test_call_list_contacts_formats_output(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(
                    200,
                    json={
                        "items": [
                            {
                                "id": 555,
                                "name": "Beispiel Raum GmbH",
                                "main_address_id": 222,
                                "addresses": [
                                    {"id": 222, "street": "Hauptstrasse 1", "city": "Musterdorf", "postcode": "9000"}
                                ],
                            }
                        ]
                    },
                )
            )
            result = await call_tool("list_contacts", {"query": "Raum"})

        data = json.loads(result[0].text)
        assert data["total_count"] == 1
        contact = data["contacts"][0]
        assert contact["id"] == 555
        assert contact["main_address_id"] == 222
        assert contact["addresses"][0]["id"] == 222
        server_module._client = None

    async def test_call_list_contacts_handles_missing_addresses(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(200, json={"items": [{"id": 1, "name": "No Address Co"}]})
            )
            result = await call_tool("list_contacts", {})

        data = json.loads(result[0].text)
        assert data["contacts"][0]["addresses"] == []
        server_module._client = None

    async def test_call_list_contacts_preserves_unicode(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(200, json={"items": [{"id": 1, "name": "Bäckerei Müller"}]})
            )
            result = await call_tool("list_contacts", {"query": "Logo"})

        assert "Bäckerei Müller" in result[0].text  # not escaped to \\u...
        server_module._client = None

    async def test_call_list_isrs(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/receivables/configuration/isrs").mock(
                return_value=Response(200, json={"items": [{"id": 123456789, "name": "Bank QR"}]})
            )
            result = await call_tool("list_isrs", {})

        data = json.loads(result[0].text)
        assert data[0]["id"] == 123456789
        server_module._client = None

    async def test_call_list_isrs_without_items_key(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/receivables/configuration/isrs").mock(
                return_value=Response(200, json={"unexpected": "shape"})
            )
            result = await call_tool("list_isrs", {})

        data = json.loads(result[0].text)
        assert data == {"unexpected": "shape"}  # falls back to raw result
        server_module._client = None

    async def test_call_list_contacts_error_path(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts").mock(
                return_value=Response(500, json={"error": "boom"})
            )
            result = await call_tool("list_contacts", {"query": "x"})

        assert "Error" in result[0].text
        server_module._client = None

    async def test_call_create_invoice_with_contact_id(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": [{"id": 222, "main": True}]})
            )
            mock.post(f"{BASE}/receivables/invoices").mock(
                return_value=Response(201, json=INVOICE)
            )
            result = await call_tool(
                "create_invoice",
                {"positions": [{"name": "S", "price": 1}], "contact_id": 555},
            )

        assert "Invoice created successfully" in result[0].text
        server_module._client = None

    async def test_call_update_invoice_with_contact_and_isr(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/555/addresses").mock(
                return_value=Response(200, json={"items": [{"id": 222, "main": True}]})
            )
            mock.put(f"{BASE}/receivables/invoices/10").mock(
                return_value=Response(200, json=INVOICE)
            )
            result = await call_tool(
                "update_invoice",
                {"invoice_id": 10, "contact_id": 555, "isr_id": 42},
            )

        assert "Invoice updated successfully" in result[0].text
        server_module._client = None
