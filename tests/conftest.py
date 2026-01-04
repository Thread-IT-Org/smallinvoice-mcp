"""Pytest configuration and fixtures."""

import pytest
import respx
from httpx import Response

from smallinvoice_mcp.api_client import SmallInvoiceClient


@pytest.fixture
def mock_env(monkeypatch):
    """Set up mock environment variables."""
    monkeypatch.setenv("SMALLINVOICE_CLIENT_ID", "test_client_id")
    monkeypatch.setenv("SMALLINVOICE_CLIENT_SECRET", "test_client_secret")
    monkeypatch.setenv("SMALLINVOICE_DEFAULT_CONTACT_ID", "12345")
    monkeypatch.setenv("SMALLINVOICE_DEFAULT_ADDRESS_ID", "67890")


@pytest.fixture
def api_client(mock_env):
    """Create an API client with mocked environment."""
    return SmallInvoiceClient()


@pytest.fixture
def mock_token_response():
    """Mock OAuth2 token response."""
    return {
        "token_type": "Bearer",
        "expires_in": 43200,
        "access_token": "test_access_token",
    }


@pytest.fixture
def mock_offers_list():
    """Mock offers list response."""
    return {
        "items": [
            {
                "id": 1,
                "number": "OFF-001",
                "contact_id": 12345,
                "contact_name": "Test Contact",
                "date": "2024-01-15",
                "valid_until": "2024-02-14",
                "currency": "CHF",
                "total": 1500.00,
                "status": "DR",
                "positions": [
                    {
                        "type": "N",
                        "catalog_type": "S",
                        "name": "Service",
                        "description": "Test service",
                        "price": 1500.00,
                        "amount": 1.0,
                        "vat": 8.1,
                        "unit_id": 1,
                    }
                ],
            }
        ],
        "pagination": {"offset": 0, "limit": 20, "total": 1},
    }


@pytest.fixture
def mock_offer_detail():
    """Mock single offer response."""
    return {
        "item": {
            "id": 1,
            "number": "OFF-001",
            "contact_id": 12345,
            "contact_name": "Test Contact",
            "contact_address_id": 67890,
            "date": "2024-01-15",
            "valid_until": "2024-02-14",
            "currency": "CHF",
            "total": 1500.00,
            "vat_included": False,
            "language": "de",
            "status": "DR",
            "created": "2024-01-15 10:00:00",
            "positions": [
                {
                    "type": "N",
                    "catalog_type": "S",
                    "name": "Service",
                    "description": "Test service",
                    "price": 1500.00,
                    "amount": 1.0,
                    "vat": 8.1,
                    "unit_id": 1,
                    "total": 1500.00,
                }
            ],
            "texts": [
                {
                    "status": "D",
                    "title": "Test Offer",
                    "introduction": "Welcome",
                    "conditions": "Terms apply",
                }
            ],
        }
    }


@pytest.fixture
def mock_api(mock_token_response, mock_offers_list, mock_offer_detail):
    """Set up respx mock for all API endpoints."""
    with respx.mock(assert_all_called=False) as mock:
        # Token endpoint
        mock.post("https://api.smallinvoice.com/v2/auth/access-tokens").mock(
            return_value=Response(200, json=mock_token_response)
        )

        # List offers
        mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
            return_value=Response(200, json=mock_offers_list)
        )

        # Get offer
        mock.get("https://api.smallinvoice.com/v2/receivables/offers/1").mock(
            return_value=Response(200, json=mock_offer_detail)
        )

        # Create offer
        mock.post("https://api.smallinvoice.com/v2/receivables/offers").mock(
            return_value=Response(201, json=mock_offer_detail)
        )

        # Update offer
        mock.put("https://api.smallinvoice.com/v2/receivables/offers/1").mock(
            return_value=Response(200, json=mock_offer_detail)
        )

        yield mock
