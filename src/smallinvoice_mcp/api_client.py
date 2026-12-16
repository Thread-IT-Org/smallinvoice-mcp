"""Smallinvoice API client with OAuth2 authentication."""

import os
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote

import httpx


def _env_int(name: str) -> int:
    """Read an optional integer id from the environment.

    Unset or blank means "not configured" (0), so an .env file can keep the
    variable with an empty value. Anything else must be a whole number.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return 0
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{name} must be a whole number, got {raw!r}") from None


@dataclass
class TokenInfo:
    """OAuth2 access token information."""

    access_token: str
    expires_at: float


@dataclass
class BinaryDocument:
    """A rendered document fetched from the API (e.g. an invoice PDF).

    ``filename`` is the name the API suggested via Content-Disposition,
    already stripped of any directory components; it is None when the
    header is missing or carries no usable name.
    """

    content: bytes
    content_type: str
    filename: str | None


class SmallInvoiceClient:
    """Client for the Smallinvoice API with OAuth2 authentication."""

    BASE_URL = "https://api.smallinvoice.com/v2"
    TOKEN_ENDPOINT = f"{BASE_URL}/auth/access-tokens"
    # Full set of scopes we'd like; the token request drops any the credential
    # is not authorized for (see _refresh_token). `contact` powers contact
    # lookup/assignment, `configuration` powers list_isrs.
    SCOPE = "configuration contact offer invoice"
    # Minimum scopes required for core invoicing to keep working.
    MIN_SCOPE = "offer invoice"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        default_contact_id: int | None = None,
        default_address_id: int | None = None,
        default_isr_id: int | None = None,
        default_isr_position: str | None = None,
    ):
        self.client_id = client_id or os.environ.get("SMALLINVOICE_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("SMALLINVOICE_CLIENT_SECRET")
        self.default_contact_id = default_contact_id or _env_int(
            "SMALLINVOICE_DEFAULT_CONTACT_ID"
        )
        self.default_address_id = default_address_id or _env_int(
            "SMALLINVOICE_DEFAULT_ADDRESS_ID"
        )
        # Default QR/ISR payment slip applied to new invoices (a QR-bill configured in smallinvoice).
        self.default_isr_id = default_isr_id or _env_int("SMALLINVOICE_DEFAULT_ISR_ID")
        self.default_isr_position = default_isr_position or os.environ.get(
            "SMALLINVOICE_DEFAULT_ISR_POSITION", "L"
        )

        if not self.client_id or not self.client_secret:
            raise ValueError(
                "SMALLINVOICE_CLIENT_ID and SMALLINVOICE_CLIENT_SECRET must be set"
            )

        self._token: TokenInfo | None = None
        self._http_client: httpx.AsyncClient | None = None
        # Scopes actually granted on the most recent token (set on refresh).
        self.granted_scope: str = ""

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

    @staticmethod
    def _invalid_scopes(response: httpx.Response) -> set[str]:
        """Extract scope names smallinvoice flagged as invalid/unknown.

        The token endpoint reports them in a hint like
        ``Invalid scopes: [`contact`]``; we pull the backtick-wrapped names.
        """
        try:
            meta = response.json().get("meta", {})
        except Exception:
            return set()
        if meta.get("error_type") != "invalid_scopes":
            return set()
        return set(re.findall(r"`([^`]+)`", meta.get("hint", "")))

    async def _refresh_token(self) -> None:
        """Get a new access token using client credentials.

        Requests the full scope set and, if smallinvoice rejects some scopes as
        invalid/unknown (e.g. the credential is not authorized for ``contact``),
        drops just those and retries. This keeps core invoicing working even
        when only a subset of scopes is enabled on the API credential.
        """
        client = await self._get_http_client()

        requested = self.SCOPE.split()
        last_error: Exception | None = None
        while requested:
            response = await client.post(
                self.TOKEN_ENDPOINT,
                json={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "scope": " ".join(requested),
                },
                headers={"Content-Type": "application/json"},
            )
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                last_error = exc
                invalid = self._invalid_scopes(response)
                remaining = [s for s in requested if s not in invalid]
                if invalid and remaining and remaining != requested:
                    requested = remaining
                    continue
                break

            data = response.json()
            self._token = TokenInfo(
                access_token=data["access_token"],
                expires_at=time.time() + data["expires_in"],
            )
            self.granted_scope = " ".join(requested)
            return

        # No scope combination produced a token - surface the last error.
        raise last_error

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
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Surface the API's explanation (smallinvoice returns details in the
            # body) instead of a bare status line, which is otherwise opaque.
            body = response.text
            raise httpx.HTTPStatusError(
                f"{exc} - {body}", request=exc.request, response=exc.response
            ) from exc
        # DELETE endpoints answer 204 with no body; nothing to decode there.
        if not response.content:
            return {}
        return response.json()

    @staticmethod
    def _filename_from_disposition(header: str | None) -> str | None:
        """Extract a safe filename from a Content-Disposition header.

        Handles both ``filename="doc.pdf"`` and the RFC 5987 form
        ``filename*=UTF-8''doc.pdf``; the latter wins when both are present as
        it carries the encoded original. Directory components the server sends
        are dropped, so a response can never steer the write outside the
        caller's target directory.
        """
        if not header:
            return None

        name: str | None = None
        extended = re.search(r"filename\*\s*=\s*([^;]+)", header, re.IGNORECASE)
        if extended:
            value = extended.group(1).strip().strip('"')
            # Form: charset'language'percent-encoded-name
            parts = value.split("'", 2)
            if len(parts) == 3:
                charset = parts[0] or "utf-8"
                encoded = parts[2]
            else:
                charset = "utf-8"
                encoded = value
            try:
                name = unquote(encoded, encoding=charset, errors="replace")
            except LookupError:
                # Unknown charset - fall back to the default decoding.
                name = unquote(encoded, errors="replace")

        if not name:
            plain = re.search(
                r"filename\s*=\s*(\"[^\"]*\"|[^;]+)", header, re.IGNORECASE
            )
            if plain:
                name = plain.group(1).strip().strip('"').strip()

        if not name:
            return None

        # Keep only the final path component, guarding against both separators.
        name = name.replace("\\", "/").split("/")[-1].strip()
        return name or None

    async def _request_binary(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> BinaryDocument:
        """Make an authenticated request for a binary document.

        Mirrors :meth:`_request` but keeps the raw bytes instead of decoding
        JSON, which is what the PDF endpoints return.
        """
        token = await self._ensure_token()
        client = await self._get_http_client()

        response = await client.request(
            method,
            f"{self.BASE_URL}{path}",
            params=params,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/pdf",
            },
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Errors come back as JSON even on the PDF endpoints; truncate in
            # case the body is binary or unexpectedly large. Some errors (e.g.
            # a 403 on someone else's invoice) carry no body at all.
            body = response.text[:500].strip()
            raise httpx.HTTPStatusError(
                f"{exc} - {body}" if body else str(exc),
                request=exc.request,
                response=exc.response,
            ) from exc

        return BinaryDocument(
            content=response.content,
            content_type=response.headers.get("content-type", ""),
            filename=self._filename_from_disposition(
                response.headers.get("content-disposition")
            ),
        )

    def _build_positions(self, positions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Build API position objects from simplified position dicts.

        Works for both offers and invoices as they share the same position schema.
        """
        built = []
        for pos in positions:
            is_product = pos.get("is_product", False)
            line = {
                "type": pos.get("type", "N"),
                "catalog_type": "P" if is_product else "S",
                "name": pos.get("name", ""),
                "description": pos.get("description", ""),
                "price": pos.get("price", 0.0),
                "amount": pos.get("amount", 1.0),
                "vat": pos.get("vat", 0),
                # An explicit unit wins; otherwise services are billed per hour
                # and products per item. Smallinvoice renders the built-in units
                # in the document language, so 3 prints "Monat" and 6 "Jahr" on
                # a German document.
                "unit_id": pos.get("unit_id") or (7 if is_product else 1),
            }
            # A discount is only sent when asked for: smallinvoice prints the
            # line price, the reduction and the resulting total, which is how a
            # concession stays visible on the document. "P" takes a percentage
            # (100 makes the line free), "A" an absolute amount off the line.
            if pos.get("discount_rate") is not None:
                line["discount_rate"] = pos["discount_rate"]
                line["discount_type"] = pos.get("discount_type", "P")
            built.append(line)
        return built

    async def list_contacts(
        self,
        query: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List contacts with optional search query.

        Args:
            query: Full text search query (e.g. customer name)
            limit: Number of results (1-200)
            offset: Pagination offset

        Returns:
            API response with items list. Each contact carries a
            ``main_address_id``; full address details are fetched on demand
            via the dedicated /contacts/{id}/addresses endpoint.
        """
        params: dict[str, Any] = {
            "limit": min(limit, 200),
            "offset": offset,
        }
        if query:
            params["q"] = query

        return await self._request("GET", "/contacts", params=params)

    # ------------------------------------------------------------------
    # Contact CRUD
    # ------------------------------------------------------------------

    #: Address keys the API stores on a contact address. Callers may pass any
    #: subset; unknown keys are dropped so nothing unexpected reaches the API.
    ADDRESS_KEYS = (
        "street",
        "street_no",
        "street2",
        "postcode",
        "city",
        "country",
        "default",
        "hide_on_documents",
    )

    #: Relation codes smallinvoice accepts; CL is a customer (Kunde).
    DEFAULT_RELATION = ["CL"]

    @classmethod
    def _build_address(cls, address: dict[str, Any]) -> dict[str, Any]:
        """Normalise a caller-supplied address into the API's address object.

        Only known keys are forwarded and empty values are dropped, so a
        partial address (e.g. street plus city) does not blank out fields the
        API would otherwise keep. Country defaults to CH.
        """
        built: dict[str, Any] = {}
        for key in cls.ADDRESS_KEYS:
            if key in address and address[key] not in (None, ""):
                built[key] = address[key]
        built.setdefault("country", "CH")
        return built

    async def get_contact(
        self, contact_id: int, with_addresses: bool = True
    ) -> dict[str, Any]:
        """Get a single contact, by default with its addresses attached.

        The contact endpoint carries only ``main_address_id``; the addresses
        themselves live on a sub-resource and are merged into the returned
        item as ``addresses`` for convenience.

        Args:
            contact_id: The contact ID
            with_addresses: Also fetch /contacts/{id}/addresses

        Returns:
            API response with the contact
        """
        response = await self._request("GET", f"/contacts/{contact_id}")

        item = response.get("item")
        if with_addresses and isinstance(item, dict):
            try:
                addresses = await self.list_contact_addresses(contact_id)
                items = addresses.get("items", [])
                # The list lags for a few seconds after a contact is created,
                # while the address is already readable by its own id.
                main_id = item.get("main_address_id")
                if not items and main_id:
                    single = await self.get_contact_address(contact_id, main_id)
                    if single.get("item"):
                        items = [single["item"]]
            except Exception:
                # The contact itself is still worth returning.
                pass
            else:
                item["addresses"] = items

        return response

    async def create_contact(
        self,
        name: str,
        address: dict[str, Any],
        contact_type: str = "C",
        email: str | None = None,
        phone: str | None = None,
        website: str | None = None,
        language: str = "de",
        currency: str = "CHF",
        vat_identification: str | None = None,
        name_addition: str | None = None,
        notes: str | None = None,
        relation: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a contact with its main address.

        Args:
            name: Company or person name (required)
            address: Main address; smallinvoice requires one. Keys: street,
                street_no, street2, postcode, city, country (defaults to CH)
            contact_type: "C" for a company, "P" for a private person
            email: Email address, also used when sending documents by mail
            phone: Phone number
            website: Website URL
            language: Correspondence language (de, en, es, fr, it)
            currency: Default currency for the contact
            vat_identification: VAT / UID number
            name_addition: Second name line, e.g. a department
            notes: Internal note stored on the contact
            relation: Relation codes, defaults to ["CL"] (customer)

        Returns:
            API response with the created contact, addresses attached

        Raises:
            ValueError: name, address or contact_type is missing/invalid
        """
        if not (name or "").strip():
            raise ValueError("A contact name is required")

        normalized_type = (contact_type or "C").strip().upper()
        if normalized_type not in ("C", "P"):
            raise ValueError("contact_type must be C (company) or P (person)")

        built_address = self._build_address(address or {})
        # Country alone is the default we filled in, not an address.
        if set(built_address) <= {"country"}:
            raise ValueError(
                "smallinvoice requires a main address: pass at least street, "
                "postcode and city"
            )

        payload: dict[str, Any] = {
            "type": normalized_type,
            "name": name.strip(),
            "relation": relation or list(self.DEFAULT_RELATION),
            "communication_language": language,
            "currency": currency,
            "main_address": built_address,
        }
        optional = {
            "email": email,
            "phone": phone,
            "website": website,
            "vat_identification": vat_identification,
            "name_addition": name_addition,
            "notes": notes,
        }
        payload.update({k: v for k, v in optional.items() if v not in (None, "")})

        response = await self._request("POST", "/contacts", json=payload)

        # The create response carries no addresses; re-read so callers get the
        # contact_address_id they need for invoices right away.
        item = response.get("item", response)
        contact_id = item.get("id")
        if contact_id:
            return await self.get_contact(contact_id)
        return response

    async def update_contact(
        self,
        contact_id: int,
        name: str | None = None,
        contact_type: str | None = None,
        email: str | None = None,
        phone: str | None = None,
        website: str | None = None,
        language: str | None = None,
        currency: str | None = None,
        vat_identification: str | None = None,
        name_addition: str | None = None,
        notes: str | None = None,
        relation: list[str] | None = None,
        address: dict[str, Any] | None = None,
        address_id: int | None = None,
    ) -> dict[str, Any]:
        """Update a contact. Only the fields given are sent.

        When ``address`` is given the contact's main address is updated in
        place; ``address_id`` picks a different one. A contact without any
        address gets one created.

        Args:
            contact_id: The contact to update
            address_id: Which address to update (default: the main one)
            (remaining args as in :meth:`create_contact`)

        Returns:
            API response with the contact as stored after the update

        Raises:
            ValueError: nothing was passed to change, or contact_type is invalid
        """
        payload: dict[str, Any] = {}

        if contact_type is not None:
            normalized_type = contact_type.strip().upper()
            if normalized_type not in ("C", "P"):
                raise ValueError("contact_type must be C (company) or P (person)")
            payload["type"] = normalized_type

        fields = {
            "name": name,
            "email": email,
            "phone": phone,
            "website": website,
            "communication_language": language,
            "currency": currency,
            "vat_identification": vat_identification,
            "name_addition": name_addition,
            "notes": notes,
            "relation": relation,
        }
        payload.update({k: v for k, v in fields.items() if v is not None})

        if not payload and not address:
            raise ValueError("Nothing to update: pass at least one field or an address")

        if payload:
            await self._request("PUT", f"/contacts/{contact_id}", json=payload)

        if address:
            target_id = address_id or await self._resolve_main_address_id(contact_id)
            if target_id:
                await self.update_contact_address(contact_id, target_id, address)
            else:
                await self.create_contact_address(contact_id, address)

        return await self.get_contact(contact_id)

    async def delete_contact(self, contact_id: int) -> dict[str, Any]:
        """Delete a contact.

        Smallinvoice refuses to delete contacts that still carry documents;
        the API's explanation is surfaced in the raised error.

        Args:
            contact_id: The contact ID

        Returns:
            API response (empty body on success)
        """
        return await self._request("DELETE", f"/contacts/{contact_id}")

    async def list_contact_addresses(self, contact_id: int) -> dict[str, Any]:
        """List the addresses stored on a contact."""
        return await self._request("GET", f"/contacts/{contact_id}/addresses")

    async def get_contact_address(
        self, contact_id: int, address_id: int
    ) -> dict[str, Any]:
        """Get one address of a contact by its id."""
        return await self._request(
            "GET", f"/contacts/{contact_id}/addresses/{address_id}"
        )

    async def create_contact_address(
        self, contact_id: int, address: dict[str, Any]
    ) -> dict[str, Any]:
        """Add an address to a contact."""
        return await self._request(
            "POST",
            f"/contacts/{contact_id}/addresses",
            json=self._build_address(address),
        )

    async def update_contact_address(
        self, contact_id: int, address_id: int, address: dict[str, Any]
    ) -> dict[str, Any]:
        """Update one address of a contact.

        Partial updates are fine here: fields left out keep their stored
        value. Creating an address is stricter and needs at least a street.
        """
        return await self._request(
            "PUT",
            f"/contacts/{contact_id}/addresses/{address_id}",
            json=self._build_address(address),
        )

    async def delete_contact_address(
        self, contact_id: int, address_id: int
    ) -> dict[str, Any]:
        """Delete one address of a contact."""
        return await self._request(
            "DELETE", f"/contacts/{contact_id}/addresses/{address_id}"
        )

    async def list_units(self) -> dict[str, Any]:
        """List the units positions can be billed in.

        Returns:
            API response with the unit ids and names. Built-in units carry
            ``custom: false`` and are rendered in the document language.
        """
        return await self._request(
            "GET", "/catalog/configuration/units", params={"limit": 100}
        )

    async def list_isrs(self) -> dict[str, Any]:
        """List configured ISR / QR payment slips (Einzahlungsscheine).

        Returns:
            API response with the available payment slips and their ids
        """
        return await self._request("GET", "/receivables/configuration/isrs")

    async def _resolve_main_address_id(self, contact_id: int) -> int | None:
        """Return the main address id for a contact, or the first one found.

        Used so callers only need to pass a contact_id; the matching invoice
        address is looked up automatically. The address list is eventually
        consistent and comes back empty for a few seconds after a contact is
        created, so an empty list falls back to the ``main_address_id`` the
        contact itself carries. Returns None if it cannot be determined
        (caller then falls back to the configured default).
        """
        try:
            res = await self._request(
                "GET", f"/contacts/{contact_id}/addresses"
            )
        except Exception:
            res = {}

        items = res.get("items", [])
        for address in items:
            if address.get("main") or address.get("is_main") or address.get("default"):
                return address.get("id")
        if items:
            return items[0].get("id")

        try:
            contact = await self._request("GET", f"/contacts/{contact_id}")
        except Exception:
            return None
        return contact.get("item", {}).get("main_address_id")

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
            # contact_name comes back only when asked for; without it the list
            # carries a bare contact_id and the caller cannot tell whose
            # document is whose. "contact" would work too but returns the whole
            # contact object per row.
            "with": "positions,contact_name",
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

    async def get_offer_pdf(self, offer_id: int) -> BinaryDocument:
        """Fetch the rendered PDF of an offer.

        Args:
            offer_id: The offer ID

        Returns:
            The PDF bytes plus the filename the API suggested

        Raises:
            httpx.HTTPStatusError: the API rejected the request
            ValueError: the response was not a PDF (e.g. an HTML error page)
        """
        document = await self._request_binary(
            "GET", f"/receivables/offers/{offer_id}/pdf"
        )
        if not document.content.startswith(b"%PDF"):
            raise ValueError(
                f"Expected a PDF for offer {offer_id} but got "
                f"{document.content_type or 'no content type'} "
                f"({len(document.content)} bytes)"
            )
        return document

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

        # Resolve the offer address: prefer an explicit one, else the main
        # address of the chosen contact, else the configured default. Without
        # this a contact_id would be paired with the default contact's address.
        resolved_address_id = contact_address_id
        if not resolved_address_id and contact_id:
            resolved_address_id = await self._resolve_main_address_id(contact_id)
        if not resolved_address_id:
            resolved_address_id = self.default_address_id

        payload: dict[str, Any] = {
            "contact_id": contact_id or self.default_contact_id,
            "contact_address_id": resolved_address_id,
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
        contact_id: int | None = None,
        contact_address_id: int | None = None,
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
            contact_id: Reassign the offer to this contact. When given
                without contact_address_id, the main address is resolved.
            contact_address_id: Reassign the offer address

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

        if contact_id is not None:
            payload["contact_id"] = contact_id
            if contact_address_id is None:
                contact_address_id = await self._resolve_main_address_id(contact_id)
        if contact_address_id is not None:
            payload["contact_address_id"] = contact_address_id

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
            # contact_name comes back only when asked for; without it the list
            # carries a bare contact_id and the caller cannot tell whose
            # document is whose. "contact" would work too but returns the whole
            # contact object per row.
            "with": "positions,contact_name",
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

    async def get_invoice_pdf(self, invoice_id: int) -> BinaryDocument:
        """Fetch the rendered PDF of an invoice.

        Args:
            invoice_id: The invoice ID

        Returns:
            The PDF bytes plus the filename the API suggested

        Raises:
            httpx.HTTPStatusError: the API rejected the request
            ValueError: the response was not a PDF (e.g. an HTML error page)
        """
        document = await self._request_binary(
            "GET", f"/receivables/invoices/{invoice_id}/pdf"
        )
        if not document.content.startswith(b"%PDF"):
            raise ValueError(
                f"Expected a PDF for invoice {invoice_id} but got "
                f"{document.content_type or 'no content type'} "
                f"({len(document.content)} bytes)"
            )
        return document

    async def change_invoice_status(self, invoice_id: int, status: str) -> dict[str, Any]:
        """Change the status of an invoice, e.g. from draft to sent.

        Args:
            invoice_id: The invoice ID
            status: Target status code. Known codes: ``DR`` draft,
                ``S`` sent (issued), ``P`` paid, ``D`` deleted. The API is the
                authority and rejects anything it does not accept.

        Returns:
            API response with the updated invoice

        Raises:
            ValueError: No status was given
            httpx.HTTPStatusError: The API rejected the transition
        """
        normalized = (status or "").strip().upper()
        if not normalized:
            raise ValueError("A status code is required, e.g. S for sent")

        return await self._request(
            "PATCH",
            f"/receivables/invoices/{invoice_id}/change-status",
            json={"status": normalized},
        )

    async def change_offer_status(self, offer_id: int, status: str) -> dict[str, Any]:
        """Change the status of an offer, e.g. from draft to sent.

        Args:
            offer_id: The offer ID
            status: Target status code. Observed codes: ``DR`` draft,
                ``S`` sent, ``DE`` declined, ``D`` deleted. The API is the
                authority and rejects anything it does not accept.

        Returns:
            API response with the updated offer

        Raises:
            ValueError: No status was given
            httpx.HTTPStatusError: The API rejected the transition
        """
        normalized = (status or "").strip().upper()
        if not normalized:
            raise ValueError("A status code is required, e.g. S for sent")

        return await self._request(
            "PATCH",
            f"/receivables/offers/{offer_id}/change-status",
            json={"status": normalized},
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
        isr_id: int | None = None,
        isr_position: str | None = None,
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
            contact_id: Contact ID (uses default if not provided). When given
                without contact_address_id, the contact's main address is
                resolved automatically.
            contact_address_id: Contact address ID (auto-resolved from
                contact_id, else the configured default)
            isr_id: QR/ISR payment slip id (defaults to the configured
                SMALLINVOICE_DEFAULT_ISR_ID so new invoices carry the QR slip)
            isr_position: Where to render the payment slip (default "L")

        Returns:
            API response with created invoice
        """
        from datetime import datetime, timedelta

        if date is None:
            date = datetime.now().strftime("%Y-%m-%d")
        if due is None:
            due = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

        # Resolve the invoice address: prefer an explicit one, else the main
        # address of the chosen contact, else the configured default.
        resolved_address_id = contact_address_id
        if not resolved_address_id and contact_id:
            resolved_address_id = await self._resolve_main_address_id(contact_id)
        if not resolved_address_id:
            resolved_address_id = self.default_address_id

        payload: dict[str, Any] = {
            "contact_id": contact_id or self.default_contact_id,
            "contact_address_id": resolved_address_id,
            "date": date,
            "due": due,
            "currency": currency,
            "language": language,
            "positions": self._build_positions(positions),
        }

        # Attach the QR/ISR payment slip (defaults to the configured one).
        resolved_isr_id = isr_id if isr_id is not None else self.default_isr_id
        if resolved_isr_id:
            payload["isr_id"] = resolved_isr_id
            payload["isr_position"] = isr_position or self.default_isr_position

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
        contact_id: int | None = None,
        contact_address_id: int | None = None,
        isr_id: int | None = None,
        isr_position: str | None = None,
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
            contact_id: Reassign the invoice to this contact. When given
                without contact_address_id, the main address is resolved.
            contact_address_id: Reassign the invoice address
            isr_id: Attach this QR/ISR payment slip
            isr_position: Where to render the payment slip (default "L")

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

        if contact_id is not None:
            payload["contact_id"] = contact_id
            if contact_address_id is None:
                contact_address_id = await self._resolve_main_address_id(contact_id)
        if contact_address_id is not None:
            payload["contact_address_id"] = contact_address_id

        # Attach a QR/ISR payment slip only when explicitly requested on update.
        if isr_id is not None:
            payload["isr_id"] = isr_id
            payload["isr_position"] = isr_position or self.default_isr_position
        elif isr_position is not None:
            payload["isr_position"] = isr_position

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
