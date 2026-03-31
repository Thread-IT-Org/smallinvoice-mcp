"""Smallinvoice API client with OAuth2 authentication."""

import os
import time
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class TokenInfo:
    """OAuth2 access token information."""

    access_token: str
    expires_at: float


class SmallInvoiceClient:
    """Client for the Smallinvoice API with OAuth2 authentication."""

    BASE_URL = "https://api.smallinvoice.com/v2"
    TOKEN_ENDPOINT = f"{BASE_URL}/auth/access-tokens"
    SCOPE = "offer invoice"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        default_contact_id: int | None = None,
        default_address_id: int | None = None,
    ):
        self.client_id = client_id or os.environ.get("SMALLINVOICE_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("SMALLINVOICE_CLIENT_SECRET")
        self.default_contact_id = default_contact_id or int(
            os.environ.get("SMALLINVOICE_DEFAULT_CONTACT_ID", "0")
        )
        self.default_address_id = default_address_id or int(
            os.environ.get("SMALLINVOICE_DEFAULT_ADDRESS_ID", "0")
        )

        if not self.client_id or not self.client_secret:
            raise ValueError(
                "SMALLINVOICE_CLIENT_ID and SMALLINVOICE_CLIENT_SECRET must be set"
            )

        self._token: TokenInfo | None = None
        self._http_client: httpx.AsyncClient | None = None

    async def _get_http_client(self) -> httpx.AsyncClient:
        """Get or create the HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=30.0)
        return self._http_client

    async def close(self) -> None:
        """Close the HTTP client."""
        if self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None

    async def _ensure_token(self) -> str:
        """Ensure we have a valid access token, refreshing if needed."""
        if self._token is None or time.time() >= self._token.expires_at - 60:
            await self._refresh_token()
        return self._token.access_token

    async def _refresh_token(self) -> None:
        """Get a new access token using client credentials."""
        client = await self._get_http_client()
        response = await client.post(
            self.TOKEN_ENDPOINT,
            json={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": self.SCOPE,
            },
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        data = response.json()

        self._token = TokenInfo(
            access_token=data["access_token"],
            expires_at=time.time() + data["expires_in"],
        )

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Make an authenticated API request."""
        token = await self._ensure_token()
        client = await self._get_http_client()

        response = await client.request(
            method,
            f"{self.BASE_URL}{path}",
            params=params,
            json=json,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        response.raise_for_status()
        return response.json()

    def _build_positions(self, positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Build API position objects from simplified position dicts.

        Works for both offers and invoices as they share the same position schema.
        """
        built = []
        for pos in positions:
            is_product = pos.get("is_product", False)
            built.append({
                "type": pos.get("type", "N"),
                "catalog_type": "P" if is_product else "S",
                "name": pos.get("name", ""),
                "description": pos.get("description", ""),
                "price": pos.get("price", 0.0),
                "amount": pos.get("amount", 1.0),
                "vat": pos.get("vat", 0),
                "unit_id": 7 if is_product else 1,
            })
        return built

    async def list_offers(
        self,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List offers with optional search query.

        Args:
            query: Full text search query
            limit: Number of results (1-200)
            offset: Pagination offset

        Returns:
            API response with items list and pagination info
        """
        params: dict[str, Any] = {
            "limit": min(limit, 200),
            "offset": offset,
            "with": "positions",
        }
        if query:
            params["q"] = query

        return await self._request("GET", "/receivables/offers", params=params)

    async def get_offer(self, offer_id: int) -> dict[str, Any]:
        """Get a specific offer by ID.

        Args:
            offer_id: The offer ID

        Returns:
            API response with offer details including positions
        """
        return await self._request(
            "GET",
            f"/receivables/offers/{offer_id}",
            params={"with": "positions,texts"},
        )

    async def create_offer(
        self,
        positions: list[dict[str, Any]],
        date: str | None = None,
        valid_until: str | None = None,
        currency: str = "CHF",
        language: str = "de",
        title: str | None = None,
        introduction: str | None = None,
        conditions: str | None = None,
        notes: str | None = None,
        contact_id: int | None = None,
        contact_address_id: int | None = None,
    ) -> dict[str, Any]:
        """Create a new offer.

        Args:
            positions: List of position objects with name, description, price, amount, vat
            date: Offer date (YYYY-MM-DD), defaults to today
            valid_until: Valid until date (YYYY-MM-DD), defaults to +30 days
            currency: Currency code (CHF, EUR, etc.)
            language: Language code (de, en, es, fr, it)
            title: Document title
            introduction: Introduction text
            conditions: Conditions text
            notes: Internal notes
            contact_id: Contact ID (uses default if not provided)
            contact_address_id: Contact address ID (uses default if not provided)

        Returns:
            API response with created offer
        """
        from datetime import datetime, timedelta

        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        if valid_until is None:
            valid_until = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

        payload: dict[str, Any] = {
            "contact_id": contact_id or self.default_contact_id,
            "contact_address_id": contact_address_id or self.default_address_id,
            "date": date,
            "valid_until": valid_until,
            "currency": currency,
            "language": language,
            "positions": self._build_positions(positions),
        }

        # Add optional texts
        if title or introduction or conditions:
            payload["texts"] = [
                {
                    "status": "D",
                    "title": title or "",
                    "introduction": introduction or "",
                    "conditions": conditions or "",
                }
            ]

        if notes:
            payload["notes"] = notes

        return await self._request("POST", "/receivables/offers", json=payload)

    async def update_offer(
        self,
        offer_id: int,
        positions: list[dict[str, Any]] | None = None,
        date: str | None = None,
        valid_until: str | None = None,
        currency: str | None = None,
        language: str | None = None,
        title: str | None = None,
        introduction: str | None = None,
        conditions: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing offer.

        Args:
            offer_id: The offer ID to update
            positions: Updated list of positions (replaces all positions)
            date: Offer date (YYYY-MM-DD)
            valid_until: Valid until date (YYYY-MM-DD)
            currency: Currency code
            language: Language code
            title: Document title
            introduction: Introduction text
            conditions: Conditions text
            notes: Internal notes

        Returns:
            API response with updated offer
        """
        payload: dict[str, Any] = {}

        if positions is not None:
            payload["positions"] = self._build_positions(positions)

        if date is not None:
            payload["date"] = date
        if valid_until is not None:
            payload["valid_until"] = valid_until
        if currency is not None:
            payload["currency"] = currency
        if language is not None:
            payload["language"] = language
        if notes is not None:
            payload["notes"] = notes

        # Add texts if any text field is provided
        if title is not None or introduction is not None or conditions is not None:
            payload["texts"] = [
                {
                    "status": "D",
                    "title": title or "",
                    "introduction": introduction or "",
                    "conditions": conditions or "",
                }
            ]

        return await self._request("PUT", f"/receivables/offers/{offer_id}", json=payload)

    async def list_invoices(
        self,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List invoices with optional search query.

        Args:
            query: Full text search query
            limit: Number of results (1-200)
            offset: Pagination offset

        Returns:
            API response with items list and pagination info
        """
        params: dict[str, Any] = {
            "limit": min(limit, 200),
            "offset": offset,
            "with": "positions",
        }
        if query:
            params["q"] = query

        return await self._request("GET", "/receivables/invoices", params=params)

    async def get_invoice(self, invoice_id: int) -> dict[str, Any]:
        """Get a specific invoice by ID.

        Args:
            invoice_id: The invoice ID

        Returns:
            API response with invoice details including positions and texts
        """
        return await self._request(
            "GET",
            f"/receivables/invoices/{invoice_id}",
            params={"with": "positions,texts"},
        )

    async def create_invoice(
        self,
        positions: list[dict[str, Any]],
        date: str | None = None,
        due: str | None = None,
        currency: str = "CHF",
        language: str = "de",
        period_from: str | None = None,
        period_to: str | None = None,
        period_text: str | None = None,
        title: str | None = None,
        introduction: str | None = None,
        conditions: str | None = None,
        notes: str | None = None,
        contact_id: int | None = None,
        contact_address_id: int | None = None,
    ) -> dict[str, Any]:
        """Create a new invoice.

        Args:
            positions: List of position objects with name, description, price, amount, vat
            date: Invoice date (YYYY-MM-DD), defaults to today
            due: Due date (YYYY-MM-DD), defaults to +30 days
            currency: Currency code (CHF, EUR, etc.)
            language: Language code (de, en, es, fr, it)
            period_from: Service period start date (YYYY-MM-DD)
            period_to: Service period end date (YYYY-MM-DD)
            period_text: Service/delivery period description
            title: Document title
            introduction: Introduction text
            conditions: Conditions text
            notes: Internal notes
            contact_id: Contact ID (uses default if not provided)
            contact_address_id: Contact address ID (uses default if not provided)

        Returns:
            API response with created invoice
        """
        from datetime import datetime, timedelta

        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        if due is None:
            due = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

        payload: dict[str, Any] = {
            "contact_id": contact_id or self.default_contact_id,
            "contact_address_id": contact_address_id or self.default_address_id,
            "date": date,
            "due": due,
            "currency": currency,
            "language": language,
            "positions": self._build_positions(positions),
        }

        if period_from is not None:
            payload["period_from"] = period_from
        if period_to is not None:
            payload["period_to"] = period_to
        if period_text is not None:
            payload["period_text"] = period_text

        # Add optional texts
        if title or introduction or conditions:
            payload["texts"] = [
                {
                    "status": "D",
                    "title": title or "",
                    "introduction": introduction or "",
                    "conditions": conditions or "",
                }
            ]

        if notes:
            payload["notes"] = notes

        return await self._request("POST", "/receivables/invoices", json=payload)

    async def update_invoice(
        self,
        invoice_id: int,
        positions: list[dict[str, Any]] | None = None,
        date: str | None = None,
        due: str | None = None,
        currency: str | None = None,
        language: str | None = None,
        period_from: str | None = None,
        period_to: str | None = None,
        period_text: str | None = None,
        title: str | None = None,
        introduction: str | None = None,
        conditions: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing invoice.

        Args:
            invoice_id: The invoice ID to update
            positions: Updated list of positions (replaces all positions)
            date: Invoice date (YYYY-MM-DD)
            due: Due date (YYYY-MM-DD)
            currency: Currency code
            language: Language code
            period_from: Service period start date (YYYY-MM-DD)
            period_to: Service period end date (YYYY-MM-DD)
            period_text: Service/delivery period description
            title: Document title
            introduction: Introduction text
            conditions: Conditions text
            notes: Internal notes

        Returns:
            API response with updated invoice
        """
        payload: dict[str, Any] = {}

        if positions is not None:
            payload["positions"] = self._build_positions(positions)

        if date is not None:
            payload["date"] = date
        if due is not None:
            payload["due"] = due
        if currency is not None:
            payload["currency"] = currency
        if language is not None:
            payload["language"] = language
        if period_from is not None:
            payload["period_from"] = period_from
        if period_to is not None:
            payload["period_to"] = period_to
        if period_text is not None:
            payload["period_text"] = period_text
        if notes is not None:
            payload["notes"] = notes

        # Add texts if any text field is provided
        if title is not None or introduction is not None or conditions is not None:
            payload["texts"] = [
                {
                    "status": "D",
                    "title": title or "",
                    "introduction": introduction or "",
                    "conditions": conditions or "",
                }
            ]

        return await self._request("PUT", f"/receivables/invoices/{invoice_id}", json=payload)
