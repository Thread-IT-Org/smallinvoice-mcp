"""Tests for the Smallinvoice API client."""

import pytest

from smallinvoice_mcp.api_client import SmallInvoiceClient


class TestSmallInvoiceClientInit:
    """Tests for client initialization."""

    def test_init_with_env_vars(self, mock_env):
        """Test client initializes with environment variables."""
        client = SmallInvoiceClient()
        assert client.client_id == "test_client_id"
        assert client.client_secret == "test_client_secret"
        assert client.default_contact_id == 12345
        assert client.default_address_id == 67890

    def test_init_with_params(self, mock_env):
        """Test client initializes with explicit parameters."""
        client = SmallInvoiceClient(
            client_id="custom_id",
            client_secret="custom_secret",
            default_contact_id=99999,
            default_address_id=88888,
        )
        assert client.client_id == "custom_id"
        assert client.client_secret == "custom_secret"
        assert client.default_contact_id == 99999
        assert client.default_address_id == 88888

    def test_init_missing_credentials(self, monkeypatch):
        """Test client raises error when credentials are missing."""
        monkeypatch.delenv("SMALLINVOICE_CLIENT_ID", raising=False)
        monkeypatch.delenv("SMALLINVOICE_CLIENT_SECRET", raising=False)
        with pytest.raises(ValueError, match="must be set"):
            SmallInvoiceClient()


class TestSmallInvoiceClientAuth:
    """Tests for authentication."""

    async def test_token_refresh(self, api_client, mock_api):
        """Test that tokens are fetched and cached."""
        # First call should fetch token
        token1 = await api_client._ensure_token()
        assert token1 == "test_access_token"

        # Token should be cached
        assert api_client._token is not None
        assert api_client._token.access_token == "test_access_token"

        await api_client.close()

    async def test_token_not_refreshed_when_valid(self, api_client, mock_api):
        """Test that valid token is reused without refresh."""
        import time
        from smallinvoice_mcp.api_client import TokenInfo

        # Set a valid token manually
        api_client._token = TokenInfo(
            access_token="existing_token",
            expires_at=time.time() + 3600,  # Expires in 1 hour
        )

        # Should return existing token without API call
        token = await api_client._ensure_token()
        assert token == "existing_token"

        await api_client.close()

    async def test_token_refreshed_when_expired(self, api_client, mock_api):
        """Test that expired token triggers refresh."""
        import time
        from smallinvoice_mcp.api_client import TokenInfo

        # Set an expired token
        api_client._token = TokenInfo(
            access_token="old_token",
            expires_at=time.time() - 100,  # Already expired
        )

        # Should fetch new token
        token = await api_client._ensure_token()
        assert token == "test_access_token"  # From mock

        await api_client.close()

    async def test_token_refreshed_within_buffer(self, api_client, mock_api):
        """Test that token is refreshed when within 60-second buffer."""
        import time
        from smallinvoice_mcp.api_client import TokenInfo

        # Set a token expiring in 30 seconds (within 60s buffer)
        api_client._token = TokenInfo(
            access_token="almost_expired_token",
            expires_at=time.time() + 30,
        )

        # Should fetch new token because within buffer
        token = await api_client._ensure_token()
        assert token == "test_access_token"  # From mock

        await api_client.close()


class TestSmallInvoiceClientOffers:
    """Tests for offer operations."""

    async def test_list_offers(self, api_client, mock_api, mock_offers_list):
        """Test listing offers."""
        result = await api_client.list_offers()

        assert "items" in result
        assert len(result["items"]) == 1
        assert result["items"][0]["number"] == "OFF-001"

        await api_client.close()

    async def test_list_offers_with_query(self, api_client, mock_api):
        """Test listing offers with search query."""
        result = await api_client.list_offers(query="test", limit=10)

        assert "items" in result

        await api_client.close()

    async def test_get_offer(self, api_client, mock_api, mock_offer_detail):
        """Test getting a single offer."""
        result = await api_client.get_offer(1)

        assert "item" in result
        assert result["item"]["id"] == 1
        assert result["item"]["number"] == "OFF-001"

        await api_client.close()

    async def test_create_offer(self, api_client, mock_api):
        """Test creating an offer."""
        positions = [
            {
                "name": "Test Service",
                "description": "A test service",
                "price": 100.00,
                "amount": 1,
                "vat": 8.1,
            }
        ]

        result = await api_client.create_offer(
            positions=positions,
            currency="CHF",
            language="de",
            title="Test Offer",
        )

        assert "item" in result
        assert result["item"]["id"] == 1

        await api_client.close()

    async def test_create_offer_defaults(self, api_client, mock_api):
        """Test creating an offer uses default contact."""
        positions = [{"name": "Service", "price": 50.00}]

        result = await api_client.create_offer(positions=positions)

        assert "item" in result

        await api_client.close()

    async def test_update_offer(self, api_client, mock_api):
        """Test updating an offer."""
        result = await api_client.update_offer(
            offer_id=1,
            notes="Updated notes",
        )

        assert "item" in result
        assert result["item"]["id"] == 1

        await api_client.close()

    async def test_update_offer_positions(self, api_client, mock_api):
        """Test updating offer positions."""
        positions = [
            {
                "name": "Updated Service",
                "description": "Updated description",
                "price": 200.00,
                "amount": 2,
            }
        ]

        result = await api_client.update_offer(
            offer_id=1,
            positions=positions,
        )

        assert "item" in result

        await api_client.close()


class TestPositionBuilding:
    """Tests for position building with is_product parameter."""

    async def test_create_offer_with_product_position(
        self, api_client, mock_api_with_request_capture, mock_product_position
    ):
        """Test that is_product=True sets catalog_type=P and unit_id=7."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(positions=[mock_product_position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        position = payload["positions"][0]

        assert position["catalog_type"] == "P"
        assert position["unit_id"] == 7
        assert position["name"] == "Test Product"

        await api_client.close()

    async def test_create_offer_with_service_position(
        self, api_client, mock_api_with_request_capture, mock_service_position
    ):
        """Test that is_product=False sets catalog_type=S and unit_id=1."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(positions=[mock_service_position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        position = payload["positions"][0]

        assert position["catalog_type"] == "S"
        assert position["unit_id"] == 1
        assert position["name"] == "Test Service"

        await api_client.close()

    async def test_explicit_unit_id_wins_over_is_product(
        self, api_client, mock_api_with_request_capture
    ):
        """Recurring lines are billed per month or year, not per piece."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[
                {"name": "Lizenz", "price": 100, "is_product": True, "unit_id": 6},
                {"name": "Abo", "price": 10, "amount": 12, "is_product": True, "unit_id": 3},
                {"name": "Beratung", "price": 110, "unit_id": 2},
            ]
        )

        positions = captured[0]["content"]["positions"]
        assert [p["unit_id"] for p in positions] == [6, 3, 2]
        # catalog_type still follows is_product, it is a separate concern
        assert [p["catalog_type"] for p in positions] == ["P", "P", "S"]

        await api_client.close()

    async def test_unit_id_falls_back_to_the_is_product_default(
        self, api_client, mock_api_with_request_capture
    ):
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[
                {"name": "Service", "price": 1, "unit_id": None},
                {"name": "Ware", "price": 1, "is_product": True},
            ]
        )

        positions = captured[0]["content"]["positions"]
        assert [p["unit_id"] for p in positions] == [1, 7]

        await api_client.close()

    async def test_discount_is_forwarded_with_percent_by_default(
        self, api_client, mock_api_with_request_capture
    ):
        """A 100% line keeps an included service visible on the document."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[
                {"name": "Maintenance included", "price": 100, "discount_rate": 100},
                {"name": "Web app", "price": 1000, "discount_rate": 50,
                 "discount_type": "A"},
            ]
        )

        positions = captured[0]["content"]["positions"]
        assert positions[0]["discount_rate"] == 100
        assert positions[0]["discount_type"] == "P"
        assert positions[1]["discount_rate"] == 50
        assert positions[1]["discount_type"] == "A"

        await api_client.close()

    async def test_no_discount_keys_without_a_discount(
        self, api_client, mock_api_with_request_capture
    ):
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(positions=[{"name": "S", "price": 1}])

        position = captured[0]["content"]["positions"][0]
        assert "discount_rate" not in position
        assert "discount_type" not in position

        await api_client.close()

    async def test_create_offer_mixed_positions(
        self,
        api_client,
        mock_api_with_request_capture,
        mock_product_position,
        mock_service_position,
    ):
        """Test offer with both products and services."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[mock_product_position, mock_service_position]
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        positions = payload["positions"]

        # First position is product
        assert positions[0]["catalog_type"] == "P"
        assert positions[0]["unit_id"] == 7

        # Second position is service
        assert positions[1]["catalog_type"] == "S"
        assert positions[1]["unit_id"] == 1

        await api_client.close()

    async def test_update_offer_with_product_position(
        self, api_client, mock_api_with_request_capture, mock_product_position
    ):
        """Test that update_offer also handles is_product correctly."""
        mock, captured = mock_api_with_request_capture

        await api_client.update_offer(offer_id=1, positions=[mock_product_position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        position = payload["positions"][0]

        assert position["catalog_type"] == "P"
        assert position["unit_id"] == 7

        await api_client.close()

    async def test_position_defaults_without_is_product(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that missing is_product defaults to service."""
        mock, captured = mock_api_with_request_capture

        # Position without is_product field
        position = {"name": "Default Position", "price": 100.00}
        await api_client.create_offer(positions=[position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        pos = payload["positions"][0]

        # Should default to service
        assert pos["catalog_type"] == "S"
        assert pos["unit_id"] == 1

        await api_client.close()


class TestPayloadStructure:
    """Tests for verifying request payload structure."""

    async def test_create_offer_full_payload(
        self, api_client, mock_api_with_request_capture
    ):
        """Test complete payload structure."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[{"name": "Service", "price": 100.00}],
            currency="CHF",
            language="de",
            title="Test Title",
            introduction="Test Intro",
            conditions="Test Conditions",
            notes="Internal note",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        # Check required fields
        assert "contact_id" in payload
        assert "contact_address_id" in payload
        assert "date" in payload
        assert "valid_until" in payload
        assert "currency" in payload
        assert "language" in payload
        assert "positions" in payload

        # Check texts
        assert "texts" in payload
        assert payload["texts"][0]["title"] == "Test Title"
        assert payload["texts"][0]["introduction"] == "Test Intro"
        assert payload["texts"][0]["conditions"] == "Test Conditions"

        # Check notes
        assert payload["notes"] == "Internal note"

        await api_client.close()

    async def test_create_offer_texts_excluded_when_empty(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that texts array is excluded when no text fields provided."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[{"name": "Service", "price": 100.00}],
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        # Texts should not be in payload
        assert "texts" not in payload
        assert "notes" not in payload

        await api_client.close()

    async def test_create_offer_date_defaults(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that date and valid_until have sensible defaults."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_offer(
            positions=[{"name": "Service", "price": 100.00}],
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        # Date should be set
        assert "date" in payload
        assert payload["date"] is not None

        # Valid until should be set
        assert "valid_until" in payload
        assert payload["valid_until"] is not None

        # Date format check (YYYY-MM-DD)
        import re

        date_pattern = r"^\d{4}-\d{2}-\d{2}$"
        assert re.match(date_pattern, payload["date"])
        assert re.match(date_pattern, payload["valid_until"])

        await api_client.close()


class TestSmallInvoiceClientInvoices:
    """Tests for invoice operations."""

    async def test_list_invoices(self, api_client, mock_api, mock_invoices_list):
        """Test listing invoices."""
        result = await api_client.list_invoices()

        assert "items" in result
        assert len(result["items"]) == 1
        assert result["items"][0]["number"] == "INV-001"

        await api_client.close()

    async def test_list_invoices_with_query(self, api_client, mock_api):
        """Test listing invoices with search query."""
        result = await api_client.list_invoices(query="consulting", limit=10)

        assert "items" in result

        await api_client.close()

    async def test_get_invoice(self, api_client, mock_api, mock_invoice_detail):
        """Test getting a single invoice."""
        result = await api_client.get_invoice(10)

        assert "item" in result
        assert result["item"]["id"] == 10
        assert result["item"]["number"] == "INV-001"

        await api_client.close()

    async def test_create_invoice(self, api_client, mock_api):
        """Test creating an invoice."""
        positions = [
            {
                "name": "IT Consulting",
                "description": "Monthly consulting",
                "price": 150.00,
                "amount": 10,
                "vat": 0,
            }
        ]

        result = await api_client.create_invoice(
            positions=positions,
            currency="CHF",
            language="de",
            title="January Invoice",
        )

        assert "item" in result
        assert result["item"]["id"] == 10

        await api_client.close()

    async def test_create_invoice_defaults(self, api_client, mock_api):
        """Test creating an invoice uses default contact."""
        positions = [{"name": "Service", "price": 50.00}]

        result = await api_client.create_invoice(positions=positions)

        assert "item" in result

        await api_client.close()

    async def test_create_invoice_with_period(self, api_client, mock_api_with_request_capture):
        """Test creating an invoice with service period fields."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
            period_from="2024-01-01",
            period_to="2024-01-31",
            period_text="January 2024 services",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload["period_from"] == "2024-01-01"
        assert payload["period_to"] == "2024-01-31"
        assert payload["period_text"] == "January 2024 services"

        await api_client.close()

    async def test_update_invoice(self, api_client, mock_api):
        """Test updating an invoice."""
        result = await api_client.update_invoice(
            invoice_id=10,
            notes="Updated notes",
        )

        assert "item" in result
        assert result["item"]["id"] == 10

        await api_client.close()

    async def test_update_invoice_positions(self, api_client, mock_api):
        """Test updating invoice positions."""
        positions = [
            {
                "name": "Updated Service",
                "description": "Updated description",
                "price": 200.00,
                "amount": 2,
            }
        ]

        result = await api_client.update_invoice(
            invoice_id=10,
            positions=positions,
        )

        assert "item" in result

        await api_client.close()


class TestInvoicePositionBuilding:
    """Tests for invoice position building with is_product parameter."""

    async def test_create_invoice_with_product_position(
        self, api_client, mock_api_with_request_capture, mock_product_position
    ):
        """Test that is_product=True sets catalog_type=P and unit_id=7 for invoices."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(positions=[mock_product_position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        position = payload["positions"][0]

        assert position["catalog_type"] == "P"
        assert position["unit_id"] == 7
        assert position["name"] == "Test Product"

        await api_client.close()

    async def test_create_invoice_with_service_position(
        self, api_client, mock_api_with_request_capture, mock_service_position
    ):
        """Test that is_product=False sets catalog_type=S and unit_id=1 for invoices."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(positions=[mock_service_position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        position = payload["positions"][0]

        assert position["catalog_type"] == "S"
        assert position["unit_id"] == 1
        assert position["name"] == "Test Service"

        await api_client.close()

    async def test_create_invoice_mixed_positions(
        self,
        api_client,
        mock_api_with_request_capture,
        mock_product_position,
        mock_service_position,
    ):
        """Test invoice with both products and services."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[mock_product_position, mock_service_position]
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        positions = payload["positions"]

        assert positions[0]["catalog_type"] == "P"
        assert positions[0]["unit_id"] == 7
        assert positions[1]["catalog_type"] == "S"
        assert positions[1]["unit_id"] == 1

        await api_client.close()

    async def test_update_invoice_with_product_position(
        self, api_client, mock_api_with_request_capture, mock_product_position
    ):
        """Test that update_invoice also handles is_product correctly."""
        mock, captured = mock_api_with_request_capture

        await api_client.update_invoice(invoice_id=10, positions=[mock_product_position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        position = payload["positions"][0]

        assert position["catalog_type"] == "P"
        assert position["unit_id"] == 7

        await api_client.close()

    async def test_invoice_position_defaults_without_is_product(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that missing is_product defaults to service for invoices."""
        mock, captured = mock_api_with_request_capture

        position = {"name": "Default Position", "price": 100.00}
        await api_client.create_invoice(positions=[position])

        assert len(captured) == 1
        payload = captured[0]["content"]
        pos = payload["positions"][0]

        assert pos["catalog_type"] == "S"
        assert pos["unit_id"] == 1

        await api_client.close()


class TestInvoicePayloadStructure:
    """Tests for verifying invoice request payload structure."""

    async def test_create_invoice_full_payload(
        self, api_client, mock_api_with_request_capture
    ):
        """Test complete invoice payload structure."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
            currency="CHF",
            language="de",
            title="Test Title",
            introduction="Test Intro",
            conditions="Test Conditions",
            notes="Internal note",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        assert "contact_id" in payload
        assert "contact_address_id" in payload
        assert "date" in payload
        assert "due" in payload
        assert "currency" in payload
        assert "language" in payload
        assert "positions" in payload

        assert "texts" in payload
        assert payload["texts"][0]["title"] == "Test Title"
        assert payload["texts"][0]["introduction"] == "Test Intro"
        assert payload["texts"][0]["conditions"] == "Test Conditions"

        assert payload["notes"] == "Internal note"

        await api_client.close()

    async def test_create_invoice_texts_excluded_when_empty(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that texts array is excluded when no text fields provided."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        assert "texts" not in payload
        assert "notes" not in payload

        await api_client.close()

    async def test_create_invoice_date_defaults(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that date and due have sensible defaults."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        assert "date" in payload
        assert payload["date"] is not None
        assert "due" in payload
        assert payload["due"] is not None

        import re

        date_pattern = r"^\d{4}-\d{2}-\d{2}$"
        assert re.match(date_pattern, payload["date"])
        assert re.match(date_pattern, payload["due"])

        await api_client.close()

    async def test_create_invoice_due_default_30_days(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that due date is approximately 30 days after date when using defaults."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        from datetime import datetime

        date = datetime.strptime(payload["date"], "%Y-%m-%d")
        due = datetime.strptime(payload["due"], "%Y-%m-%d")
        delta = (due - date).days

        assert delta == 30

        await api_client.close()

    async def test_create_invoice_with_period_fields(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that period fields are included in payload when provided."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
            period_from="2024-01-01",
            period_to="2024-01-31",
            period_text="January services",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        assert payload["period_from"] == "2024-01-01"
        assert payload["period_to"] == "2024-01-31"
        assert payload["period_text"] == "January services"

        await api_client.close()

    async def test_create_invoice_period_excluded_when_not_provided(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that period fields are absent when not provided."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        assert "period_from" not in payload
        assert "period_to" not in payload
        assert "period_text" not in payload

        await api_client.close()

    async def test_invoice_text_has_status_d(
        self, api_client, mock_api_with_request_capture
    ):
        """Test that invoice texts have status 'D' for default."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Service", "price": 100.00}],
            title="Invoice Title",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]

        assert payload["texts"][0]["status"] == "D"

        await api_client.close()


class TestBuildPositionsHelper:
    """Tests for the _build_positions helper method."""

    def test_build_positions_empty_list(self, api_client):
        """Test building positions from empty list."""
        result = api_client._build_positions([])
        assert result == []

    def test_build_positions_service_default(self, api_client):
        """Test that missing is_product defaults to service."""
        result = api_client._build_positions([{"name": "Item", "price": 10}])
        assert result[0]["catalog_type"] == "S"
        assert result[0]["unit_id"] == 1

    def test_build_positions_product(self, api_client):
        """Test is_product=True sets catalog_type=P and unit_id=7."""
        result = api_client._build_positions([{"name": "Item", "price": 10, "is_product": True}])
        assert result[0]["catalog_type"] == "P"
        assert result[0]["unit_id"] == 7

    def test_build_positions_preserves_all_fields(self, api_client):
        """Test all input fields are mapped correctly."""
        result = api_client._build_positions([{
            "name": "Test",
            "description": "Desc",
            "price": 99.99,
            "amount": 5.0,
            "vat": 7.7,
            "is_product": False,
        }])
        pos = result[0]
        assert pos["type"] == "N"
        assert pos["name"] == "Test"
        assert pos["description"] == "Desc"
        assert pos["price"] == 99.99
        assert pos["amount"] == 5.0
        assert pos["vat"] == 7.7
        assert pos["catalog_type"] == "S"
        assert pos["unit_id"] == 1


class TestErrorHandling:
    """Tests for API error handling."""

    async def test_api_error_422(self, api_client, mock_api_error_422):
        """Test handling of 422 Unprocessable Entity error."""
        import httpx

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await api_client.create_offer(
                positions=[{"name": "Service", "price": 100.00}],
            )

        assert exc_info.value.response.status_code == 422

        await api_client.close()

    async def test_api_error_401(self, api_client, mock_api_error_401):
        """Test handling of 401 Unauthorized error."""
        import httpx

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await api_client._ensure_token()

        assert exc_info.value.response.status_code == 401

        await api_client.close()

    async def test_api_error_500(self, api_client, mock_api_error_500):
        """Test handling of 500 Internal Server Error."""
        import httpx

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await api_client.list_offers()

        assert exc_info.value.response.status_code == 500

        await api_client.close()

    async def test_invoice_api_error_422(self, api_client, mock_api_invoice_error_422):
        """Test handling of 422 error for invoice creation."""
        import httpx

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await api_client.create_invoice(
                positions=[{"name": "Service", "price": 100.00}],
            )

        assert exc_info.value.response.status_code == 422

        await api_client.close()

    async def test_invoice_api_error_500(self, api_client, mock_api_error_500):
        """Test handling of 500 error for invoice list."""
        import httpx

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            await api_client.list_invoices()

        assert exc_info.value.response.status_code == 500

        await api_client.close()


class TestEdgeCases:
    """Tests for edge cases in both offer and invoice operations."""

    async def test_create_invoice_empty_positions(
        self, api_client, mock_api_with_request_capture
    ):
        """Test creating invoice with empty positions list."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(positions=[])

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload["positions"] == []

        await api_client.close()

    async def test_create_invoice_minimal_position(
        self, api_client, mock_api_with_request_capture
    ):
        """Test creating invoice with position having only required fields."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Minimal", "price": 50.00}]
        )

        assert len(captured) == 1
        pos = captured[0]["content"]["positions"][0]
        assert pos["name"] == "Minimal"
        assert pos["price"] == 50.00
        assert pos["amount"] == 1.0
        assert pos["vat"] == 0
        assert pos["description"] == ""
        assert pos["type"] == "N"

        await api_client.close()

    async def test_create_invoice_zero_price_position(
        self, api_client, mock_api_with_request_capture
    ):
        """Test creating invoice with zero-price position."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Free Item", "price": 0}]
        )

        assert len(captured) == 1
        pos = captured[0]["content"]["positions"][0]
        assert pos["price"] == 0

        await api_client.close()

    async def test_create_invoice_negative_amount(
        self, api_client, mock_api_with_request_capture
    ):
        """Test creating invoice with negative amount passes through to API."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Credit", "price": 100.00, "amount": -1}]
        )

        assert len(captured) == 1
        pos = captured[0]["content"]["positions"][0]
        assert pos["amount"] == -1

        await api_client.close()

    async def test_create_invoice_many_positions(
        self, api_client, mock_api_with_request_capture
    ):
        """Test creating invoice with many positions."""
        mock, captured = mock_api_with_request_capture

        positions = [
            {"name": f"Item {i}", "price": float(i * 10), "is_product": i % 2 == 0}
            for i in range(12)
        ]
        await api_client.create_invoice(positions=positions)

        assert len(captured) == 1
        payload_positions = captured[0]["content"]["positions"]
        assert len(payload_positions) == 12

        # Verify alternating product/service
        assert payload_positions[0]["catalog_type"] == "P"  # i=0, even
        assert payload_positions[1]["catalog_type"] == "S"  # i=1, odd

        await api_client.close()

    async def test_create_invoice_unicode_text(
        self, api_client, mock_api_with_request_capture
    ):
        """Test creating invoice with unicode characters."""
        mock, captured = mock_api_with_request_capture

        await api_client.create_invoice(
            positions=[{"name": "Beratung fur Geschaftskunden", "price": 200.00}],
            title="Rechnung Nr. 2024/01",
            introduction="Sehr geehrte Damen und Herren",
            conditions="Zahlbar innert 30 Tagen",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload["positions"][0]["name"] == "Beratung fur Geschaftskunden"
        assert payload["texts"][0]["title"] == "Rechnung Nr. 2024/01"

        await api_client.close()

    async def test_update_invoice_period_fields(
        self, api_client, mock_api_with_request_capture
    ):
        """Test updating invoice with period fields."""
        mock, captured = mock_api_with_request_capture

        await api_client.update_invoice(
            invoice_id=10,
            period_from="2024-02-01",
            period_to="2024-02-28",
            period_text="February services",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload["period_from"] == "2024-02-01"
        assert payload["period_to"] == "2024-02-28"
        assert payload["period_text"] == "February services"

        await api_client.close()

    async def test_update_invoice_due_date(
        self, api_client, mock_api_with_request_capture
    ):
        """Test updating invoice due date."""
        mock, captured = mock_api_with_request_capture

        await api_client.update_invoice(
            invoice_id=10,
            due="2024-03-15",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload["due"] == "2024-03-15"

        await api_client.close()

    async def test_update_invoice_texts(
        self, api_client, mock_api_with_request_capture
    ):
        """Test updating invoice text fields."""
        mock, captured = mock_api_with_request_capture

        await api_client.update_invoice(
            invoice_id=10,
            title="Updated Title",
            introduction="Updated Intro",
        )

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload["texts"][0]["status"] == "D"
        assert payload["texts"][0]["title"] == "Updated Title"
        assert payload["texts"][0]["introduction"] == "Updated Intro"

        await api_client.close()

    async def test_update_invoice_empty_payload(
        self, api_client, mock_api_with_request_capture
    ):
        """Test updating invoice with no fields sends empty payload."""
        mock, captured = mock_api_with_request_capture

        await api_client.update_invoice(invoice_id=10)

        assert len(captured) == 1
        payload = captured[0]["content"]
        assert payload == {}

        await api_client.close()
