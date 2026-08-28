"""Tests for contact create/read/update/delete via client and MCP tools.

Field names mirror what the smallinvoice API actually stores (verified against
the live API on 2026-08-19): a contact carries ``relation`` codes, a
``main_address`` on creation and ``name_addition``/``notes``/
``communication_language``/``vat_identification``; addresses use
``street_no``/``street2``/``default``.
"""

import json

import httpx
import pytest
import respx
from httpx import Response

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.api_client import SmallInvoiceClient
from smallinvoice_mcp.server import address_from_arguments, call_tool, list_tools

BASE = "https://api.smallinvoice.com/v2"
TOKEN = {"token_type": "Bearer", "expires_in": 43200, "access_token": "t"}

CONTACT = {
    "item": {
        "id": 777,
        "number": "1025",
        "name": "Muster Montagen GmbH",
        "type": "C",
        "relation": ["CL"],
        "main_address_id": 888,
    }
}
ADDRESSES = {
    "items": [
        {
            "id": 888,
            "default": True,
            "country": "CH",
            "street": "Musterstrasse",
            "street_no": "1",
            "postcode": "8000",
            "city": "Musterhausen",
        }
    ]
}
ADDRESS = {"street": "Musterstrasse", "street_no": "1", "postcode": "8000", "city": "Musterhausen"}


def _token(mock):
    mock.post(f"{BASE}/auth/access-tokens").mock(return_value=Response(200, json=TOKEN))


def _contact_reads(mock, contact_id: int = 777):
    """Mock the pair of reads create/update do after writing."""
    mock.get(f"{BASE}/contacts/{contact_id}").mock(return_value=Response(200, json=CONTACT))
    mock.get(f"{BASE}/contacts/{contact_id}/addresses").mock(
        return_value=Response(200, json=ADDRESSES)
    )


class TestBuildAddress:
    """_build_address only forwards known keys and defaults the country."""

    def test_keeps_known_keys_and_defaults_country(self):
        assert SmallInvoiceClient._build_address(ADDRESS) == {
            "street": "Musterstrasse",
            "street_no": "1",
            "postcode": "8000",
            "city": "Musterhausen",
            "country": "CH",
        }

    def test_drops_unknown_and_empty_keys(self):
        built = SmallInvoiceClient._build_address(
            {"street": "Weg 2", "city": "", "secret": "x", "postcode": None}
        )
        assert built == {"street": "Weg 2", "country": "CH"}

    def test_explicit_country_wins(self):
        assert SmallInvoiceClient._build_address({"street": "A", "country": "DE"})["country"] == "DE"

    def test_supports_street2_and_default_flag(self):
        built = SmallInvoiceClient._build_address(
            {"street": "A", "street2": "Postfach 12", "default": False}
        )
        assert built["street2"] == "Postfach 12"
        assert built["default"] is False


class TestCreateContact:
    """POST /contacts carries main_address; the contact is re-read afterwards."""

    async def test_payload_uses_api_field_names(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/contacts").mock(
                return_value=Response(201, json=CONTACT)
            )
            _contact_reads(mock)
            client = SmallInvoiceClient()
            await client.create_contact(
                name="Muster Montagen GmbH",
                address=ADDRESS,
                email="info@example.ch",
                phone="044 000 00 00",
                vat_identification="CHE-123.456.789",
                name_addition="Buchhaltung",
                notes="aus CRM uebernommen",
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["type"] == "C"
            assert payload["name"] == "Muster Montagen GmbH"
            assert payload["relation"] == ["CL"]
            assert payload["communication_language"] == "de"
            assert payload["currency"] == "CHF"
            assert payload["email"] == "info@example.ch"
            assert payload["vat_identification"] == "CHE-123.456.789"
            assert payload["name_addition"] == "Buchhaltung"
            assert payload["notes"] == "aus CRM uebernommen"
            assert payload["main_address"] == {
                "street": "Musterstrasse",
                "street_no": "1",
                "postcode": "8000",
                "city": "Musterhausen",
                "country": "CH",
            }
            await client.close()

    async def test_omits_optional_fields_when_not_given(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/contacts").mock(
                return_value=Response(201, json=CONTACT)
            )
            _contact_reads(mock)
            client = SmallInvoiceClient()
            await client.create_contact(name="Solo AG", address={"city": "Wil"})

            payload = json.loads(route.calls.last.request.content)
            assert "email" not in payload
            assert "phone" not in payload
            assert "notes" not in payload
            await client.close()

    async def test_returns_contact_with_addresses_attached(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.post(f"{BASE}/contacts").mock(return_value=Response(201, json=CONTACT))
            _contact_reads(mock)
            client = SmallInvoiceClient()
            result = await client.create_contact(name="Muster Montagen GmbH", address=ADDRESS)

            item = result["item"]
            assert item["main_address_id"] == 888
            assert item["addresses"][0]["street_no"] == "1"
            await client.close()

    async def test_person_type_and_custom_relation(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/contacts").mock(
                return_value=Response(201, json=CONTACT)
            )
            _contact_reads(mock)
            client = SmallInvoiceClient()
            await client.create_contact(
                name="Martina Baker",
                address={"city": "Wil"},
                contact_type="p",
                relation=["SU"],
            )

            payload = json.loads(route.calls.last.request.content)
            assert payload["type"] == "P"
            assert payload["relation"] == ["SU"]
            await client.close()

    async def test_rejects_empty_name(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="name is required"):
            await client.create_contact(name="   ", address=ADDRESS)
        await client.close()

    async def test_rejects_unknown_type(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="C \\(company\\) or P \\(person\\)"):
            await client.create_contact(name="X AG", address=ADDRESS, contact_type="Z")
        await client.close()

    async def test_rejects_missing_address(self, mock_env):
        """The API rejects a contact without main_address; fail before the call."""
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="requires a main address"):
            await client.create_contact(name="X AG", address={})
        with pytest.raises(ValueError, match="requires a main address"):
            await client.create_contact(name="X AG", address={"country": "CH"})
        await client.close()

    async def test_surfaces_api_error_body(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.post(f"{BASE}/contacts").mock(
                return_value=Response(
                    422,
                    json={"message": "Invalid data", "meta": {"errors": [{"key": "relation"}]}},
                )
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError, match="relation"):
                await client.create_contact(name="Dup AG", address=ADDRESS)
            await client.close()


class TestGetContact:
    async def test_merges_addresses_from_subresource(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            contact_route = mock.get(f"{BASE}/contacts/777").mock(
                return_value=Response(200, json=CONTACT)
            )
            mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json=ADDRESSES)
            )
            client = SmallInvoiceClient()
            result = await client.get_contact(777)

            # The contact endpoint rejects `with=addresses`, so it must not be sent.
            assert "with" not in contact_route.calls.last.request.url.params
            assert result["item"]["addresses"][0]["id"] == 888
            await client.close()

    async def test_falls_back_to_single_address_while_list_lags(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/777").mock(return_value=Response(200, json=CONTACT))
            mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json={"items": []})
            )
            single = mock.get(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": ADDRESSES["items"][0]})
            )
            client = SmallInvoiceClient()
            result = await client.get_contact(777)

            assert single.called
            assert result["item"]["addresses"][0]["id"] == 888
            await client.close()

    async def test_contact_survives_failing_address_lookup(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/777").mock(return_value=Response(200, json=CONTACT))
            mock.get(f"{BASE}/contacts/777/addresses").mock(return_value=Response(403))
            client = SmallInvoiceClient()
            result = await client.get_contact(777)

            assert result["item"]["id"] == 777
            assert "addresses" not in result["item"]
            await client.close()

    async def test_can_skip_addresses(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/777").mock(return_value=Response(200, json=CONTACT))
            address_route = mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json=ADDRESSES)
            )
            client = SmallInvoiceClient()
            await client.get_contact(777, with_addresses=False)

            assert not address_route.called
            await client.close()


class TestUpdateContact:
    async def test_sends_only_given_fields(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.put(f"{BASE}/contacts/777").mock(
                return_value=Response(200, json=CONTACT)
            )
            _contact_reads(mock)
            client = SmallInvoiceClient()
            await client.update_contact(777, email="neu@example.ch", language="fr")

            payload = json.loads(route.calls.last.request.content)
            assert payload == {"email": "neu@example.ch", "communication_language": "fr"}
            await client.close()

    async def test_updates_main_address_in_place(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(
                    200,
                    json={"items": [{"id": 111, "default": False}, {"id": 888, "default": True}]},
                )
            )
            address_route = mock.put(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": {"id": 888}})
            )
            mock.get(f"{BASE}/contacts/777").mock(return_value=Response(200, json=CONTACT))
            client = SmallInvoiceClient()
            await client.update_contact(777, address={"city": "Musterhausen"})

            assert address_route.called
            assert json.loads(address_route.calls.last.request.content) == {
                "city": "Musterhausen",
                "country": "CH",
            }
            await client.close()

    async def test_explicit_address_id_skips_resolution(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            address_route = mock.put(f"{BASE}/contacts/777/addresses/999").mock(
                return_value=Response(200, json={"item": {"id": 999}})
            )
            _contact_reads(mock)
            client = SmallInvoiceClient()
            await client.update_contact(777, address={"city": "Wil"}, address_id=999)

            assert address_route.called
            await client.close()

    async def test_creates_address_when_contact_has_none(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json={"items": []})
            )
            create_route = mock.post(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(201, json={"item": {"id": 888}})
            )
            # No main_address_id either, so there is genuinely nothing to update.
            mock.get(f"{BASE}/contacts/777").mock(
                return_value=Response(200, json={"item": {"id": 777, "name": "X AG"}})
            )
            client = SmallInvoiceClient()
            await client.update_contact(777, address={"street": "Weg 2", "city": "Wil"})

            assert create_route.called
            await client.close()

    async def test_updates_main_address_while_list_still_lags(self, mock_env):
        """Right after creation the address list is empty; main_address_id wins."""
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json={"items": []})
            )
            mock.get(f"{BASE}/contacts/777").mock(return_value=Response(200, json=CONTACT))
            mock.get(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": ADDRESSES["items"][0]})
            )
            update_route = mock.put(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": {"id": 888}})
            )
            create_route = mock.post(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(201, json={"item": {"id": 999}})
            )
            client = SmallInvoiceClient()
            await client.update_contact(777, address={"city": "Musterhausen"})

            assert update_route.called
            assert not create_route.called
            await client.close()

    async def test_rejects_empty_update(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="Nothing to update"):
            await client.update_contact(777)
        await client.close()

    async def test_rejects_unknown_type(self, mock_env):
        client = SmallInvoiceClient()
        with pytest.raises(ValueError, match="C \\(company\\) or P \\(person\\)"):
            await client.update_contact(777, contact_type="X")
        await client.close()

    async def test_returns_fresh_contact(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.put(f"{BASE}/contacts/777").mock(
                return_value=Response(200, json={"item": {"id": 777}})
            )
            reread = mock.get(f"{BASE}/contacts/777").mock(
                return_value=Response(200, json=CONTACT)
            )
            mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json=ADDRESSES)
            )
            client = SmallInvoiceClient()
            result = await client.update_contact(777, name="Neu AG")

            assert reread.called
            assert result["item"]["main_address_id"] == 888
            await client.close()


class TestDeleteContact:
    async def test_deletes_and_tolerates_empty_body(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.delete(f"{BASE}/contacts/777").mock(return_value=Response(204))
            client = SmallInvoiceClient()
            result = await client.delete_contact(777)

            assert route.called
            assert result == {}
            await client.close()

    async def test_surfaces_refusal(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.delete(f"{BASE}/contacts/777").mock(
                return_value=Response(409, json={"message": "contact has documents"})
            )
            client = SmallInvoiceClient()
            with pytest.raises(httpx.HTTPStatusError, match="contact has documents"):
                await client.delete_contact(777)
            await client.close()


class TestAddressEndpoints:
    async def test_list_create_update_delete(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            listed = mock.get(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(200, json=ADDRESSES)
            )
            created = mock.post(f"{BASE}/contacts/777/addresses").mock(
                return_value=Response(201, json={"item": {"id": 889}})
            )
            updated = mock.put(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": {"id": 888}})
            )
            deleted = mock.delete(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(204)
            )
            client = SmallInvoiceClient()
            assert (await client.list_contact_addresses(777))["items"][0]["id"] == 888
            await client.create_contact_address(777, {"street": "Weg 2"})
            await client.update_contact_address(777, 888, {"city": "Wil"})
            await client.delete_contact_address(777, 888)

            assert listed.called and created.called and updated.called and deleted.called
            await client.close()


class TestAddressFromArguments:
    """Flat tool arguments are only treated as an address when they carry one."""

    def test_collects_address_fields(self):
        assert address_from_arguments(
            {"name": "X", "street": "Weg", "city": "Wil", "postcode": "9500"}
        ) == {"street": "Weg", "city": "Wil", "postcode": "9500"}

    def test_includes_street2(self):
        assert address_from_arguments({"street2": "Postfach 12"}) == {"street2": "Postfach 12"}

    def test_none_without_address_fields(self):
        assert address_from_arguments({"name": "X", "email": "a@b.ch"}) is None

    def test_country_alone_is_not_an_address(self):
        assert address_from_arguments({"name": "X", "country": "CH"}) is None

    def test_empty_strings_ignored(self):
        assert address_from_arguments({"street": "", "city": None}) is None


class TestContactToolsRegistered:
    async def test_new_tools_are_listed(self):
        names = {tool.name for tool in await list_tools()}
        assert {"create_contact", "get_contact", "update_contact", "delete_contact"} <= names

    async def test_create_contact_requires_name_and_city(self):
        tool = next(t for t in await list_tools() if t.name == "create_contact")
        assert tool.input_schema["required"] == ["name", "city"]
        assert tool.input_schema["properties"]["type"]["enum"] == ["C", "P"]


class TestServerContactTools:
    """call_tool wiring for the contact tools."""

    async def test_create_contact_reports_ids(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/contacts").mock(
                return_value=Response(201, json=CONTACT)
            )
            _contact_reads(mock)
            result = await call_tool(
                "create_contact",
                {
                    "name": "Muster Montagen GmbH",
                    "email": "info@example.ch",
                    "street": "Musterstrasse",
                    "street_no": "1",
                    "postcode": "8000",
                    "city": "Musterhausen",
                },
            )

        payload = json.loads(route.calls.last.request.content)
        assert payload["main_address"]["postcode"] == "8000"
        text = result[0].text
        assert "Contact created successfully!" in text
        assert "ID: 777" in text
        assert "Main address ID: 888" in text
        assert "Muster Montagen GmbH" in text
        server_module._client = None

    async def test_create_contact_without_address_reports_error(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.post(f"{BASE}/contacts").mock(
                return_value=Response(201, json=CONTACT)
            )
            result = await call_tool("create_contact", {"name": "Solo AG", "type": "P"})

        assert not route.called
        assert result[0].text.startswith("Error:")
        assert "main address" in result[0].text
        server_module._client = None

    async def test_get_contact_returns_json(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            _contact_reads(mock)
            result = await call_tool("get_contact", {"contact_id": 777})

        data = json.loads(result[0].text)
        assert data["id"] == 777
        assert data["addresses"][0]["id"] == 888
        server_module._client = None

    async def test_update_contact_passes_address(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            contact_route = mock.put(f"{BASE}/contacts/777").mock(
                return_value=Response(200, json=CONTACT)
            )
            address_route = mock.put(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": {"id": 888}})
            )
            _contact_reads(mock)
            result = await call_tool(
                "update_contact",
                {
                    "contact_id": 777,
                    "email": "neu@example.ch",
                    "city": "Musterhausen",
                    "address_id": 888,
                },
            )

        assert json.loads(contact_route.calls.last.request.content) == {
            "email": "neu@example.ch"
        }
        assert address_route.called
        assert "Contact updated successfully!" in result[0].text
        server_module._client = None

    async def test_delete_contact_confirms(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.delete(f"{BASE}/contacts/777").mock(return_value=Response(204))
            result = await call_tool("delete_contact", {"contact_id": 777})

        assert route.called
        assert result[0].text == "Contact 777 deleted."
        server_module._client = None

    async def test_errors_are_reported_not_raised(self, mock_env):
        server_module._client = None
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            mock.post(f"{BASE}/contacts").mock(
                return_value=Response(422, json={"message": "Invalid data"})
            )
            result = await call_tool(
                "create_contact", {"name": "Dup AG", "city": "Wil"}
            )

        assert result[0].text.startswith("Error:")
        assert "Invalid data" in result[0].text
        server_module._client = None


class TestGetContactAddress:
    async def test_reads_single_address(self, mock_env):
        with respx.mock(assert_all_called=False) as mock:
            _token(mock)
            route = mock.get(f"{BASE}/contacts/777/addresses/888").mock(
                return_value=Response(200, json={"item": ADDRESSES["items"][0]})
            )
            client = SmallInvoiceClient()
            result = await client.get_contact_address(777, 888)

            assert route.called
            assert result["item"]["city"] == "Musterhausen"
            await client.close()
