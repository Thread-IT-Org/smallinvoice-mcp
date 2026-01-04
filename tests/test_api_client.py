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
