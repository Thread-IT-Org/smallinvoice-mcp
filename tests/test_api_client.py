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
