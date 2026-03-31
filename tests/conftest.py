"""Pytest configuration and fixtures."""

import json
import tempfile
from pathlib import Path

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
def mock_invoices_list():
    """Mock invoices list response."""
    return {
        "items": [
            {
                "id": 10,
                "number": "INV-001",
                "contact_id": 12345,
                "contact_name": "Test Contact",
                "date": "2024-01-15",
                "due": "2024-02-14",
                "currency": "CHF",
                "total": 2500.00,
                "total_paid": 0.00,
                "status": "DR",
                "positions": [
                    {
                        "type": "N",
                        "catalog_type": "S",
                        "name": "Consulting",
                        "description": "IT consulting",
                        "price": 2500.00,
                        "amount": 1.0,
                        "vat": 0,
                        "unit_id": 1,
                    }
                ],
            }
        ],
        "pagination": {"offset": 0, "limit": 20, "total": 1},
    }


@pytest.fixture
def mock_invoice_detail():
    """Mock single invoice response."""
    return {
        "item": {
            "id": 10,
            "number": "INV-001",
            "contact_id": 12345,
            "contact_name": "Test Contact",
            "contact_address_id": 67890,
            "date": "2024-01-15",
            "due": "2024-02-14",
            "currency": "CHF",
            "total": 2500.00,
            "total_paid": 0.00,
            "vat_included": False,
            "language": "de",
            "status": "DR",
            "created": "2024-01-15 10:00:00",
            "period_from": "2024-01-01",
            "period_to": "2024-01-31",
            "positions": [
                {
                    "type": "N",
                    "catalog_type": "S",
                    "name": "Consulting",
                    "description": "IT consulting",
                    "price": 2500.00,
                    "amount": 1.0,
                    "vat": 0,
                    "unit_id": 1,
                    "total": 2500.00,
                }
            ],
            "texts": [
                {
                    "status": "D",
                    "title": "Invoice",
                    "introduction": "Thank you for your order",
                    "conditions": "Payment within 30 days",
                }
            ],
        }
    }


@pytest.fixture
def mock_api(mock_token_response, mock_offers_list, mock_offer_detail, mock_invoices_list, mock_invoice_detail):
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

        # List invoices
        mock.get("https://api.smallinvoice.com/v2/receivables/invoices").mock(
            return_value=Response(200, json=mock_invoices_list)
        )

        # Get invoice
        mock.get("https://api.smallinvoice.com/v2/receivables/invoices/10").mock(
            return_value=Response(200, json=mock_invoice_detail)
        )

        # Create invoice
        mock.post("https://api.smallinvoice.com/v2/receivables/invoices").mock(
            return_value=Response(201, json=mock_invoice_detail)
        )

        # Update invoice
        mock.put("https://api.smallinvoice.com/v2/receivables/invoices/10").mock(
            return_value=Response(200, json=mock_invoice_detail)
        )

        yield mock


@pytest.fixture
def mock_product_position():
    """Mock position with is_product=True."""
    return {
        "name": "Test Product",
        "description": "A hardware product",
        "price": 499.00,
        "amount": 2,
        "vat": 0,
        "is_product": True,
    }


@pytest.fixture
def mock_service_position():
    """Mock position with is_product=False."""
    return {
        "name": "Test Service",
        "description": "A consulting service",
        "price": 149.00,
        "amount": 3,
        "vat": 0,
        "is_product": False,
    }


@pytest.fixture
def mock_api_with_request_capture(mock_token_response, mock_offer_detail, mock_invoice_detail):
    """Set up respx mock that captures request payloads."""
    captured_requests = []

    def capture_request(request):
        captured_requests.append({
            "method": request.method,
            "url": str(request.url),
            "content": json.loads(request.content) if request.content else None,
        })
        return Response(201, json=mock_offer_detail)

    def capture_invoice_request(request):
        captured_requests.append({
            "method": request.method,
            "url": str(request.url),
            "content": json.loads(request.content) if request.content else None,
        })
        return Response(201, json=mock_invoice_detail)

    with respx.mock(assert_all_called=False) as mock:
        # Token endpoint
        mock.post("https://api.smallinvoice.com/v2/auth/access-tokens").mock(
            return_value=Response(200, json=mock_token_response)
        )

        # Create offer - capture the request
        mock.post("https://api.smallinvoice.com/v2/receivables/offers").mock(
            side_effect=capture_request
        )

        # Update offer - capture the request
        def capture_update(request):
            captured_requests.append({
                "method": request.method,
                "url": str(request.url),
                "content": json.loads(request.content) if request.content else None,
            })
            return Response(200, json=mock_offer_detail)

        mock.put("https://api.smallinvoice.com/v2/receivables/offers/1").mock(
            side_effect=capture_update
        )

        # Create invoice - capture the request
        mock.post("https://api.smallinvoice.com/v2/receivables/invoices").mock(
            side_effect=capture_invoice_request
        )

        # Update invoice - capture the request
        def capture_invoice_update(request):
            captured_requests.append({
                "method": request.method,
                "url": str(request.url),
                "content": json.loads(request.content) if request.content else None,
            })
            return Response(200, json=mock_invoice_detail)

        mock.put("https://api.smallinvoice.com/v2/receivables/invoices/10").mock(
            side_effect=capture_invoice_update
        )

        yield mock, captured_requests


@pytest.fixture
def mock_api_error_422(mock_token_response):
    """Set up respx mock that returns 422 error."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://api.smallinvoice.com/v2/auth/access-tokens").mock(
            return_value=Response(200, json=mock_token_response)
        )
        mock.post("https://api.smallinvoice.com/v2/receivables/offers").mock(
            return_value=Response(422, json={"error": "Unprocessable Entity"})
        )
        yield mock


@pytest.fixture
def mock_api_error_401():
    """Set up respx mock that returns 401 error."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://api.smallinvoice.com/v2/auth/access-tokens").mock(
            return_value=Response(401, json={"error": "Unauthorized"})
        )
        yield mock


@pytest.fixture
def mock_api_invoice_error_422(mock_token_response):
    """Set up respx mock that returns 422 error for invoice creation."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://api.smallinvoice.com/v2/auth/access-tokens").mock(
            return_value=Response(200, json=mock_token_response)
        )
        mock.post("https://api.smallinvoice.com/v2/receivables/invoices").mock(
            return_value=Response(422, json={"error": "Unprocessable Entity"})
        )
        yield mock


@pytest.fixture
def mock_api_error_500(mock_token_response):
    """Set up respx mock that returns 500 error."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://api.smallinvoice.com/v2/auth/access-tokens").mock(
            return_value=Response(200, json=mock_token_response)
        )
        mock.get("https://api.smallinvoice.com/v2/receivables/offers").mock(
            return_value=Response(500, json={"error": "Internal Server Error"})
        )
        mock.get("https://api.smallinvoice.com/v2/receivables/invoices").mock(
            return_value=Response(500, json={"error": "Internal Server Error"})
        )
        yield mock


@pytest.fixture
def mock_business_config():
    """Sample business configuration."""
    return {
        "company": {
            "name": "Test Company",
            "type": "IT company",
            "region": "Test Region",
            "vat_registered": False,
        },
        "offer_defaults": {
            "language": "de",
            "currency": "CHF",
            "vat_rate": 0,
        },
        "invoice_defaults": {
            "language": "de",
            "currency": "CHF",
            "vat_rate": 0,
            "due_days": 30,
        },
        "writing_style": {
            "rules": ["No hyphens"],
        },
    }


@pytest.fixture
def temp_config_file(mock_business_config):
    """Create a temporary business config file."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as f:
        json.dump(mock_business_config, f)
        temp_path = f.name

    yield Path(temp_path)

    # Cleanup
    Path(temp_path).unlink(missing_ok=True)
