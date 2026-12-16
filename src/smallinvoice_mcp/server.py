"""MCP server for Smallinvoice offer and invoice management."""

import argparse
import asyncio
import copy
import json
import os
import re
import tempfile
from typing import Any

from mcp.server import Server, ServerRequestContext
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListResourcesResult,
    ListToolsResult,
    PaginatedRequestParams,
    ReadResourceRequestParams,
    ReadResourceResult,
    Resource,
    TextContent,
    TextResourceContents,
    Tool,
)
from pathlib import Path

from .api_client import SmallInvoiceClient

# Global API client instance
_client: SmallInvoiceClient | None = None


def get_client() -> SmallInvoiceClient:
    """Get or create the API client."""
    global _client
    if _client is None:
        _client = SmallInvoiceClient()
    return _client


#: Environment variable that points at a business config JSON file.
BUSINESS_CONFIG_ENV = "SMALLINVOICE_BUSINESS_CONFIG"

#: Filename looked up next to the source checkout and in the user config dir.
BUSINESS_CONFIG_FILENAME = "business_config.json"

#: Served when no config file is found. It mirrors the defaults the tools
#: really apply, so the resource never misleads the model.
DEFAULT_BUSINESS_CONFIG: dict[str, Any] = {
    "company": {},
    "offer_defaults": {
        "language": "de",
        "currency": "CHF",
        "vat_rate": 0,
        "valid_days": 30,
    },
    "invoice_defaults": {
        "language": "de",
        "currency": "CHF",
        "vat_rate": 0,
        "due_days": 30,
    },
    "writing_style": {"rules": []},
}


def business_config_candidates() -> list[Path]:
    """Places a business config file is looked up, in priority order.

    1. ``SMALLINVOICE_BUSINESS_CONFIG`` when set (an explicit choice, so a
       missing file there is an error rather than a silent fallback).
    2. ``business_config.json`` in the source checkout root.
    3. ``~/.config/smallinvoice-mcp/business_config.json``.
    """
    configured = os.environ.get(BUSINESS_CONFIG_ENV, "").strip()
    if configured:
        return [Path(configured).expanduser()]
    return [
        Path(__file__).parent.parent.parent / BUSINESS_CONFIG_FILENAME,
        Path.home() / ".config" / "smallinvoice-mcp" / BUSINESS_CONFIG_FILENAME,
    ]


def load_business_config() -> dict:
    """Load the business configuration, falling back to built-in defaults.

    See :func:`business_config_candidates` for the lookup order. Without any
    file a copy of :data:`DEFAULT_BUSINESS_CONFIG` is returned.
    """
    candidates = business_config_candidates()
    for config_path in candidates:
        if config_path.is_file():
            with open(config_path, "r", encoding="utf-8") as f:
                return json.load(f)
    if os.environ.get(BUSINESS_CONFIG_ENV, "").strip():
        raise FileNotFoundError(
            f"{BUSINESS_CONFIG_ENV} points to {candidates[0]}, "
            "but no such file exists"
        )
    return copy.deepcopy(DEFAULT_BUSINESS_CONFIG)


# Cache the business config
_business_config: dict | None = None


def get_business_config() -> dict:
    """Get cached business configuration."""
    global _business_config
    if _business_config is None:
        _business_config = load_business_config()
    return _business_config


#: Address fields the contact tools accept as flat arguments.
ADDRESS_ARGUMENT_KEYS = (
    "street",
    "street_no",
    "street2",
    "postcode",
    "city",
    "country",
)


def address_from_arguments(arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Collect the flat address arguments into an address dict.

    Returns None when the caller passed no address field at all, so updates
    without address data leave the stored address untouched. ``country`` alone
    does not count as an address: it has a default and would otherwise create
    an empty address on every update.
    """
    address = {
        key: arguments[key]
        for key in ADDRESS_ARGUMENT_KEYS
        if arguments.get(key) not in (None, "")
    }
    if not address or set(address) == {"country"}:
        return None
    return address


def default_pdf_dir() -> Path:
    """Directory PDFs are saved to when the caller does not pass a path."""
    configured = os.environ.get("SMALLINVOICE_PDF_DIR")
    if configured and configured.strip():
        return Path(configured.strip()).expanduser()
    return Path(tempfile.gettempdir()) / "smallinvoice-pdfs"


def sanitize_pdf_filename(
    name: str | None, document_id: int, kind: str = "invoice"
) -> str:
    """Turn an API-suggested filename into a safe local one.

    The API sends names like ``Invoice_10001.pdf``, but nothing guarantees
    that, so directory components and characters that are awkward in a
    filename are stripped and a ``.pdf`` suffix is enforced.
    """
    candidate = (name or "").replace("\\", "/").split("/")[-1].strip()
    candidate = re.sub(r'[\x00-\x1f<>:"|?*]', "_", candidate).strip(" .")
    if not candidate:
        candidate = f"{kind}_{document_id}"
    if not candidate.lower().endswith(".pdf"):
        candidate = f"{candidate}.pdf"
    return candidate


def resolve_pdf_path(output_path: str | None, filename: str) -> Path:
    """Work out where to write the PDF, creating the directory if needed.

    ``output_path`` may be a directory or a full file path; anything without
    a ``.pdf`` suffix is treated as a directory so callers cannot accidentally
    drop a PDF onto a path that was meant to be a folder.
    """
    raw = (output_path or "").strip()
    if not raw:
        target = default_pdf_dir() / filename
    else:
        candidate = Path(raw).expanduser()
        treat_as_dir = (
            raw.endswith(("/", os.sep))
            or candidate.is_dir()
            or candidate.suffix.lower() != ".pdf"
        )
        target = candidate / filename if treat_as_dir else candidate

    if target.parent.exists() and not target.parent.is_dir():
        raise ValueError(
            f"Cannot save the PDF: {target.parent} exists but is not a directory"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    return target


async def list_resources() -> list[Resource]:
    """List available resources."""
    return [
        Resource(
            uri="config://business",
            name="Business Configuration",
            description="Company info, offer/invoice defaults and writing style rules",
            mime_type="application/json",
        )
    ]


async def read_resource(uri: str) -> str:
    """Read a resource by URI."""
    if uri == "config://business":
        config = get_business_config()
        return json.dumps(config, indent=2, ensure_ascii=False)
    raise ValueError(f"Unknown resource: {uri}")


async def list_tools() -> list[Tool]:
    """List available tools."""
    return [
        Tool(
            name="list_offers",
            description="List offers from Smallinvoice with optional search query",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Optional search query to filter offers",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of offers to return (default: 20, max: 200)",
                        "default": 20,
                    },
                },
                "required": [],
            },
        ),
        Tool(
            name="get_offer",
            description="Get details of a specific offer by ID",
            input_schema={
                "type": "object",
                "properties": {
                    "offer_id": {
                        "type": "integer",
                        "description": "The ID of the offer to retrieve",
                    },
                },
                "required": ["offer_id"],
            },
        ),
        Tool(
            name="get_offer_pdf",
            description=(
                "Download the rendered PDF of an offer and save it locally, e.g. to "
                "attach it to an email. Returns the absolute file path. Without "
                "output_path the file is written to SMALLINVOICE_PDF_DIR, or a "
                "temp folder when that is not configured."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "offer_id": {
                        "type": "integer",
                        "description": "The ID of the offer to download",
                    },
                    "output_path": {
                        "type": "string",
                        "description": (
                            "Where to save the PDF: a directory, or a full file path "
                            "ending in .pdf. Anything without a .pdf suffix is treated "
                            "as a directory. Missing directories are created."
                        ),
                    },
                },
                "required": ["offer_id"],
            },
        ),
        Tool(
            name="create_offer",
            description=(
                "Create a new offer with positions. Pass contact_id to assign the "
                "customer directly; the main address is resolved automatically "
                "unless contact_address_id is given. Use list_contacts to look up "
                "a contact_id by name."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "positions": {
                        "type": "array",
                        "description": "List of position items for the offer",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Position name/title",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Detailed description of the position",
                                },
                                "price": {
                                    "type": "number",
                                    "description": "Price per unit in the offer currency",
                                },
                                "amount": {
                                    "type": "number",
                                    "description": "Quantity/amount (default: 1)",
                                    "default": 1,
                                },
                                "discount_rate": {
                                    "type": "number",
                                    "description": "Discount on this line, omitted when not given. With discount_type P it is a percentage (100 makes the line free, e.g. an included service you still want to show); with A it is an absolute amount off the line. Smallinvoice prints price, discount and resulting total, so the concession stays visible on the document.",
                                },
                                "discount_type": {
                                    "type": "string",
                                    "description": "How discount_rate is read: P percent (default), A absolute amount in the document currency.",
                                    "enum": ["P", "A"],
                                    "default": "P",
                                },
                                "vat": {
                                    "type": "number",
                                    "description": "VAT rate in percent (default: 0 - company not VAT registered)",
                                    "default": 0,
                                },
                                "is_product": {
                                    "type": "boolean",
                                    "description": "Set to true for products/hardware (uses piece unit), false for services (uses hour unit)",
                                },
                                "unit_id": {
                                    "type": "integer",
                                    "description": "Unit for this line: 1 hour, 2 day, 3 month, 4 quarter, 6 year, 7 item, 13 flat rate. Overrides the is_product default and renders in the document language, so 3 prints Monat, 6 Jahr and 13 Pauschale on a German document. Units are scoped: 1/2/3/4/6 are service units and only stick with is_product false (smallinvoice silently falls back to 7 otherwise), 7 is a product unit, 13 fits both. The rendered document groups services and products into separate blocks, so mixing is_product across positions reorders them. Use list_units for the full list with scopes.",
                                },
                            },
                            "required": ["name", "price"],
                        },
                    },
                    "date": {
                        "type": "string",
                        "description": "Offer date in YYYY-MM-DD format (default: today)",
                    },
                    "valid_until": {
                        "type": "string",
                        "description": "Valid until date in YYYY-MM-DD format (default: 30 days from now)",
                    },
                    "currency": {
                        "type": "string",
                        "description": "Currency code (default: CHF)",
                        "default": "CHF",
                    },
                    "language": {
                        "type": "string",
                        "description": "Language code: de, en, es, fr, it (default: de)",
                        "default": "de",
                    },
                    "title": {
                        "type": "string",
                        "description": "Document title",
                    },
                    "introduction": {
                        "type": "string",
                        "description": "Introduction text shown at the beginning of the offer",
                    },
                    "conditions": {
                        "type": "string",
                        "description": "Terms and conditions text",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Internal notes (not shown to customer)",
                    },
                    "contact_id": {
                        "type": "integer",
                        "description": "Customer contact ID to assign the offer to (look up via list_contacts). Defaults to the configured default contact.",
                    },
                    "contact_address_id": {
                        "type": "integer",
                        "description": "Specific contact address ID. Optional - auto-resolved from contact_id when omitted.",
                    },
                },
                "required": ["positions"],
            },
        ),
        Tool(
            name="update_offer",
            description="Update an existing offer. Only provided fields will be updated.",
            input_schema={
                "type": "object",
                "properties": {
                    "offer_id": {
                        "type": "integer",
                        "description": "The ID of the offer to update",
                    },
                    "positions": {
                        "type": "array",
                        "description": "Updated list of positions (replaces all existing positions)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Position name/title",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Detailed description",
                                },
                                "price": {
                                    "type": "number",
                                    "description": "Price per unit",
                                },
                                "amount": {
                                    "type": "number",
                                    "description": "Quantity/amount",
                                    "default": 1,
                                },
                                "discount_rate": {
                                    "type": "number",
                                    "description": "Discount on this line, omitted when not given. With discount_type P it is a percentage (100 makes the line free, e.g. an included service you still want to show); with A it is an absolute amount off the line. Smallinvoice prints price, discount and resulting total, so the concession stays visible on the document.",
                                },
                                "discount_type": {
                                    "type": "string",
                                    "description": "How discount_rate is read: P percent (default), A absolute amount in the document currency.",
                                    "enum": ["P", "A"],
                                    "default": "P",
                                },
                                "vat": {
                                    "type": "number",
                                    "description": "VAT rate in percent (default: 0)",
                                    "default": 0,
                                },
                                "is_product": {
                                    "type": "boolean",
                                    "description": "Set to true for products/hardware (uses piece unit), false for services (uses hour unit)",
                                },
                                "unit_id": {
                                    "type": "integer",
                                    "description": "Unit for this line: 1 hour, 2 day, 3 month, 4 quarter, 6 year, 7 item, 13 flat rate. Overrides the is_product default and renders in the document language, so 3 prints Monat, 6 Jahr and 13 Pauschale on a German document. Units are scoped: 1/2/3/4/6 are service units and only stick with is_product false (smallinvoice silently falls back to 7 otherwise), 7 is a product unit, 13 fits both. The rendered document groups services and products into separate blocks, so mixing is_product across positions reorders them. Use list_units for the full list with scopes.",
                                },
                            },
                            "required": ["name", "price"],
                        },
                    },
                    "date": {
                        "type": "string",
                        "description": "Offer date in YYYY-MM-DD format",
                    },
                    "valid_until": {
                        "type": "string",
                        "description": "Valid until date in YYYY-MM-DD format",
                    },
                    "currency": {
                        "type": "string",
                        "description": "Currency code",
                    },
                    "language": {
                        "type": "string",
                        "description": "Language code: de, en, es, fr, it",
                    },
                    "title": {
                        "type": "string",
                        "description": "Document title",
                    },
                    "introduction": {
                        "type": "string",
                        "description": "Introduction text",
                    },
                    "conditions": {
                        "type": "string",
                        "description": "Terms and conditions text",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Internal notes",
                    },
                    "contact_id": {
                        "type": "integer",
                        "description": "Customer contact ID to reassign the offer to (look up via list_contacts). Defaults to the configured default contact.",
                    },
                    "contact_address_id": {
                        "type": "integer",
                        "description": "Specific contact address ID. Optional - auto-resolved from contact_id when omitted.",
                    },
                },
                "required": ["offer_id"],
            },
        ),
        Tool(
            name="list_invoices",
            description="List invoices from Smallinvoice with optional search query",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Optional search query to filter invoices",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of invoices to return (default: 20, max: 200)",
                        "default": 20,
                    },
                },
                "required": [],
            },
        ),
        Tool(
            name="get_invoice",
            description="Get details of a specific invoice by ID",
            input_schema={
                "type": "object",
                "properties": {
                    "invoice_id": {
                        "type": "integer",
                        "description": "The ID of the invoice to retrieve",
                    },
                },
                "required": ["invoice_id"],
            },
        ),
        Tool(
            name="get_invoice_pdf",
            description=(
                "Download the rendered PDF of an invoice and save it locally, e.g. to "
                "attach it to an email. Returns the absolute file path. Without "
                "output_path the file is written to SMALLINVOICE_PDF_DIR, or a "
                "temp folder when that is not configured."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "invoice_id": {
                        "type": "integer",
                        "description": "The ID of the invoice to download",
                    },
                    "output_path": {
                        "type": "string",
                        "description": (
                            "Where to save the PDF: a directory, or a full file path "
                            "ending in .pdf. Anything without a .pdf suffix is treated "
                            "as a directory. Missing directories are created."
                        ),
                    },
                },
                "required": ["invoice_id"],
            },
        ),
        Tool(
            name="change_offer_status",
            description=(
                "Change an offer's status, e.g. from draft to sent after mailing "
                "it to the customer. Status codes seen in this account: DR draft, "
                "S sent, DE declined, D deleted. The API rejects anything it does "
                "not accept."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "offer_id": {
                        "type": "integer",
                        "description": "The ID of the offer to update",
                    },
                    "status": {
                        "type": "string",
                        "description": (
                            "Target status code: DR (draft), S (sent), "
                            "DE (declined), D (deleted)"
                        ),
                    },
                },
                "required": ["offer_id", "status"],
            },
        ),
        Tool(
            name="change_invoice_status",
            description=(
                "Change an invoice's status, e.g. from draft to sent so it counts "
                "as an open receivable. Status codes: DR draft, S sent (issued), "
                "P paid, D deleted."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "invoice_id": {
                        "type": "integer",
                        "description": "The ID of the invoice to update",
                    },
                    "status": {
                        "type": "string",
                        "description": (
                            "Target status code: DR (draft), S (sent), P (paid), "
                            "D (deleted)"
                        ),
                    },
                },
                "required": ["invoice_id", "status"],
            },
        ),
        Tool(
            name="list_contacts",
            description=(
                "Search contacts (customers) by name to find the contact_id, email "
                "and address needed to assign an invoice or offer, or to send it by "
                "mail. Note: newly created contacts appear in this search only after "
                "a few seconds; use get_contact with the id right after create_contact."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query, e.g. the customer name",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of contacts to return (default: 20, max: 200)",
                        "default": 20,
                    },
                },
                "required": [],
            },
        ),
        Tool(
            name="get_contact",
            description="Get one contact including its addresses, e.g. to check the stored address before invoicing.",
            input_schema={
                "type": "object",
                "properties": {
                    "contact_id": {
                        "type": "integer",
                        "description": "The ID of the contact to retrieve",
                    },
                },
                "required": ["contact_id"],
            },
        ),
        Tool(
            name="create_contact",
            description=(
                "Create a new contact (customer) with its address, so invoices and "
                "offers can be assigned to it. Smallinvoice requires a main "
                "address, so pass at least street, postcode and city. Returns the "
                "new contact_id and main_address_id for use on "
                "create_invoice/create_offer."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Company or person name, e.g. 'Muster Montagen GmbH'",
                    },
                    "type": {
                        "type": "string",
                        "description": "C for a company, P for a private person (default: C)",
                        "enum": ["C", "P"],
                        "default": "C",
                    },
                    "email": {
                        "type": "string",
                        "description": "Email address, also used when sending documents by mail",
                    },
                    "phone": {"type": "string", "description": "Phone number"},
                    "website": {"type": "string", "description": "Website URL"},
                    "language": {
                        "type": "string",
                        "description": "Document language: de, en, es, fr, it (default: de)",
                        "default": "de",
                    },
                    "currency": {
                        "type": "string",
                        "description": "Default currency (default: CHF)",
                        "default": "CHF",
                    },
                    "vat_identification": {
                        "type": "string",
                        "description": "VAT / UID number, e.g. CHE-123.456.789",
                    },
                    "name_addition": {
                        "type": "string",
                        "description": "Second name line, e.g. a department",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Internal note stored on the contact",
                    },
                    "street": {"type": "string", "description": "Street name"},
                    "street_no": {"type": "string", "description": "House number"},
                    "street2": {"type": "string", "description": "Additional address line"},
                    "postcode": {"type": "string", "description": "Postal code, e.g. 8000"},
                    "city": {"type": "string", "description": "City, e.g. Musterhausen"},
                    "country": {
                        "type": "string",
                        "description": "Country code (default: CH)",
                        "default": "CH",
                    },
                },
                "required": ["name", "city"],
            },
        ),
        Tool(
            name="update_contact",
            description=(
                "Update an existing contact. Only the fields given are changed; "
                "address fields update the contact's main address."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "contact_id": {
                        "type": "integer",
                        "description": "The ID of the contact to update",
                    },
                    "name": {"type": "string", "description": "Company or person name"},
                    "type": {
                        "type": "string",
                        "description": "C for a company, P for a private person",
                        "enum": ["C", "P"],
                    },
                    "email": {"type": "string", "description": "Email address"},
                    "phone": {"type": "string", "description": "Phone number"},
                    "website": {"type": "string", "description": "Website URL"},
                    "language": {
                        "type": "string",
                        "description": "Document language: de, en, es, fr, it",
                    },
                    "currency": {"type": "string", "description": "Default currency"},
                    "vat_identification": {
                        "type": "string",
                        "description": "VAT / UID number",
                    },
                    "name_addition": {"type": "string", "description": "Second name line"},
                    "notes": {"type": "string", "description": "Internal note"},
                    "street": {"type": "string", "description": "Street name"},
                    "street_no": {"type": "string", "description": "House number"},
                    "street2": {"type": "string", "description": "Additional address line"},
                    "postcode": {"type": "string", "description": "Postal code"},
                    "city": {"type": "string", "description": "City"},
                    "country": {"type": "string", "description": "Country code"},
                    "address_id": {
                        "type": "integer",
                        "description": "Which address to update (default: the main address)",
                    },
                },
                "required": ["contact_id"],
            },
        ),
        Tool(
            name="delete_contact",
            description=(
                "Delete a contact. Smallinvoice rejects this while documents "
                "(invoices, offers) still reference the contact."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "contact_id": {
                        "type": "integer",
                        "description": "The ID of the contact to delete",
                    },
                },
                "required": ["contact_id"],
            },
        ),
        Tool(
            name="list_units",
            description="List the units a position can be billed in (hour, month, year, item, ...) with their ids, for use as unit_id on positions.",
            input_schema={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
        Tool(
            name="list_isrs",
            description="List configured QR/ISR payment slips (e.g. QR-bill) with their ids, for use as isr_id on invoices.",
            input_schema={
                "type": "object",
                "properties": {},
                "required": [],
            },
        ),
        Tool(
            name="create_invoice",
            description=(
                "Create a new invoice with positions. Pass contact_id to assign the "
                "customer directly (the main address is resolved automatically); omit "
                "it to fall back to the default contact. The configured QR/ISR payment "
                "slip (e.g. QR-bill) is attached automatically unless isr_id is "
                "overridden. Use list_contacts to look up a contact_id by name."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "positions": {
                        "type": "array",
                        "description": "List of position items for the invoice",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Position name/title",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Detailed description of the position",
                                },
                                "price": {
                                    "type": "number",
                                    "description": "Price per unit in the invoice currency",
                                },
                                "amount": {
                                    "type": "number",
                                    "description": "Quantity/amount (default: 1)",
                                    "default": 1,
                                },
                                "discount_rate": {
                                    "type": "number",
                                    "description": "Discount on this line, omitted when not given. With discount_type P it is a percentage (100 makes the line free, e.g. an included service you still want to show); with A it is an absolute amount off the line. Smallinvoice prints price, discount and resulting total, so the concession stays visible on the document.",
                                },
                                "discount_type": {
                                    "type": "string",
                                    "description": "How discount_rate is read: P percent (default), A absolute amount in the document currency.",
                                    "enum": ["P", "A"],
                                    "default": "P",
                                },
                                "vat": {
                                    "type": "number",
                                    "description": "VAT rate in percent (default: 0 - company not VAT registered)",
                                    "default": 0,
                                },
                                "is_product": {
                                    "type": "boolean",
                                    "description": "Set to true for products/hardware (uses piece unit), false for services (uses hour unit)",
                                },
                                "unit_id": {
                                    "type": "integer",
                                    "description": "Unit for this line: 1 hour, 2 day, 3 month, 4 quarter, 6 year, 7 item, 13 flat rate. Overrides the is_product default and renders in the document language, so 3 prints Monat, 6 Jahr and 13 Pauschale on a German document. Units are scoped: 1/2/3/4/6 are service units and only stick with is_product false (smallinvoice silently falls back to 7 otherwise), 7 is a product unit, 13 fits both. The rendered document groups services and products into separate blocks, so mixing is_product across positions reorders them. Use list_units for the full list with scopes.",
                                },
                            },
                            "required": ["name", "price"],
                        },
                    },
                    "date": {
                        "type": "string",
                        "description": "Invoice date in YYYY-MM-DD format (default: today)",
                    },
                    "due": {
                        "type": "string",
                        "description": "Due date in YYYY-MM-DD format (default: 30 days from now)",
                    },
                    "currency": {
                        "type": "string",
                        "description": "Currency code (default: CHF)",
                        "default": "CHF",
                    },
                    "language": {
                        "type": "string",
                        "description": "Language code: de, en, es, fr, it (default: de)",
                        "default": "de",
                    },
                    "period_from": {
                        "type": "string",
                        "description": "Service period start date in YYYY-MM-DD format",
                    },
                    "period_to": {
                        "type": "string",
                        "description": "Service period end date in YYYY-MM-DD format",
                    },
                    "period_text": {
                        "type": "string",
                        "description": "Service/delivery period description text",
                    },
                    "title": {
                        "type": "string",
                        "description": "Document title",
                    },
                    "introduction": {
                        "type": "string",
                        "description": "Introduction text shown at the beginning of the invoice",
                    },
                    "conditions": {
                        "type": "string",
                        "description": "Terms and conditions text",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Internal notes (not shown to customer)",
                    },
                    "contact_id": {
                        "type": "integer",
                        "description": "Customer contact ID to assign the invoice to (look up via list_contacts). Defaults to the configured default contact.",
                    },
                    "contact_address_id": {
                        "type": "integer",
                        "description": "Specific contact address ID. Optional - auto-resolved from contact_id when omitted.",
                    },
                    "isr_id": {
                        "type": "integer",
                        "description": "QR/ISR payment slip ID. Defaults to the configured QR-bill; pass to override. Use list_isrs to see options.",
                    },
                    "isr_position": {
                        "type": "string",
                        "description": "Payment slip position (default: L)",
                    },
                },
                "required": ["positions"],
            },
        ),
        Tool(
            name="update_invoice",
            description="Update an existing invoice. Only provided fields will be updated.",
            input_schema={
                "type": "object",
                "properties": {
                    "invoice_id": {
                        "type": "integer",
                        "description": "The ID of the invoice to update",
                    },
                    "positions": {
                        "type": "array",
                        "description": "Updated list of positions (replaces all existing positions)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": "Position name/title",
                                },
                                "description": {
                                    "type": "string",
                                    "description": "Detailed description",
                                },
                                "price": {
                                    "type": "number",
                                    "description": "Price per unit",
                                },
                                "amount": {
                                    "type": "number",
                                    "description": "Quantity/amount",
                                    "default": 1,
                                },
                                "discount_rate": {
                                    "type": "number",
                                    "description": "Discount on this line, omitted when not given. With discount_type P it is a percentage (100 makes the line free, e.g. an included service you still want to show); with A it is an absolute amount off the line. Smallinvoice prints price, discount and resulting total, so the concession stays visible on the document.",
                                },
                                "discount_type": {
                                    "type": "string",
                                    "description": "How discount_rate is read: P percent (default), A absolute amount in the document currency.",
                                    "enum": ["P", "A"],
                                    "default": "P",
                                },
                                "vat": {
                                    "type": "number",
                                    "description": "VAT rate in percent (default: 0)",
                                    "default": 0,
                                },
                                "is_product": {
                                    "type": "boolean",
                                    "description": "Set to true for products/hardware (uses piece unit), false for services (uses hour unit)",
                                },
                                "unit_id": {
                                    "type": "integer",
                                    "description": "Unit for this line: 1 hour, 2 day, 3 month, 4 quarter, 6 year, 7 item, 13 flat rate. Overrides the is_product default and renders in the document language, so 3 prints Monat, 6 Jahr and 13 Pauschale on a German document. Units are scoped: 1/2/3/4/6 are service units and only stick with is_product false (smallinvoice silently falls back to 7 otherwise), 7 is a product unit, 13 fits both. The rendered document groups services and products into separate blocks, so mixing is_product across positions reorders them. Use list_units for the full list with scopes.",
                                },
                            },
                            "required": ["name", "price"],
                        },
                    },
                    "date": {
                        "type": "string",
                        "description": "Invoice date in YYYY-MM-DD format",
                    },
                    "due": {
                        "type": "string",
                        "description": "Due date in YYYY-MM-DD format",
                    },
                    "currency": {
                        "type": "string",
                        "description": "Currency code",
                    },
                    "language": {
                        "type": "string",
                        "description": "Language code: de, en, es, fr, it",
                    },
                    "period_from": {
                        "type": "string",
                        "description": "Service period start date in YYYY-MM-DD format",
                    },
                    "period_to": {
                        "type": "string",
                        "description": "Service period end date in YYYY-MM-DD format",
                    },
                    "period_text": {
                        "type": "string",
                        "description": "Service/delivery period description text",
                    },
                    "title": {
                        "type": "string",
                        "description": "Document title",
                    },
                    "introduction": {
                        "type": "string",
                        "description": "Introduction text",
                    },
                    "conditions": {
                        "type": "string",
                        "description": "Terms and conditions text",
                    },
                    "notes": {
                        "type": "string",
                        "description": "Internal notes",
                    },
                    "contact_id": {
                        "type": "integer",
                        "description": "Reassign the invoice to this customer contact ID (look up via list_contacts). The main address is resolved automatically.",
                    },
                    "contact_address_id": {
                        "type": "integer",
                        "description": "Specific contact address ID. Optional - auto-resolved from contact_id when omitted.",
                    },
                    "isr_id": {
                        "type": "integer",
                        "description": "Attach this QR/ISR payment slip ID (use list_isrs to see options).",
                    },
                    "isr_position": {
                        "type": "string",
                        "description": "Payment slip position (default: L)",
                    },
                },
                "required": ["invoice_id"],
            },
        ),
    ]


async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """Handle tool calls."""
    client = get_client()

    try:
        if name == "list_offers":
            result = await client.list_offers(
                query=arguments.get("query"),
                limit=arguments.get("limit", 20),
            )
            # Format the response for readability
            offers = result.get("items", [])
            formatted = []
            for offer in offers:
                formatted.append(
                    {
                        "id": offer.get("id"),
                        "number": offer.get("number"),
                        "contact_name": offer.get("contact_name"),
                        "date": offer.get("date"),
                        "valid_until": offer.get("valid_until"),
                        "total": offer.get("total"),
                        "currency": offer.get("currency"),
                        "status": offer.get("status"),
                    }
                )
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {"offers": formatted, "total_count": len(formatted)}, indent=2
                    ),
                )
            ]

        elif name == "get_offer":
            offer_id = arguments["offer_id"]
            result = await client.get_offer(offer_id)
            offer = result.get("item", {})
            return [TextContent(type="text", text=json.dumps(offer, indent=2))]

        elif name == "get_offer_pdf":
            offer_id = arguments["offer_id"]
            document = await client.get_offer_pdf(offer_id)
            filename = sanitize_pdf_filename(document.filename, offer_id, kind="offer")
            target = resolve_pdf_path(arguments.get("output_path"), filename)
            target.write_bytes(document.content)
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {
                            "offer_id": offer_id,
                            "path": str(target),
                            "filename": target.name,
                            "size_bytes": len(document.content),
                            "content_type": document.content_type,
                        },
                        indent=2,
                        ensure_ascii=False,
                    ),
                )
            ]

        elif name == "create_offer":
            result = await client.create_offer(
                positions=arguments["positions"],
                date=arguments.get("date"),
                valid_until=arguments.get("valid_until"),
                currency=arguments.get("currency", "CHF"),
                language=arguments.get("language", "de"),
                title=arguments.get("title"),
                introduction=arguments.get("introduction"),
                conditions=arguments.get("conditions"),
                notes=arguments.get("notes"),
                contact_id=arguments.get("contact_id"),
                contact_address_id=arguments.get("contact_address_id"),
            )
            offer = result.get("item", {})
            return [
                TextContent(
                    type="text",
                    text=f"Offer created successfully!\n\n"
                    f"ID: {offer.get('id')}\n"
                    f"Number: {offer.get('number')}\n"
                    f"Total: {offer.get('currency')} {offer.get('total')}\n"
                    f"Status: {offer.get('status')}\n\n"
                    f"Full details:\n{json.dumps(offer, indent=2)}",
                )
            ]

        elif name == "update_offer":
            offer_id = arguments.pop("offer_id")
            result = await client.update_offer(
                offer_id=offer_id,
                positions=arguments.get("positions"),
                date=arguments.get("date"),
                valid_until=arguments.get("valid_until"),
                currency=arguments.get("currency"),
                language=arguments.get("language"),
                title=arguments.get("title"),
                introduction=arguments.get("introduction"),
                conditions=arguments.get("conditions"),
                notes=arguments.get("notes"),
                contact_id=arguments.get("contact_id"),
                contact_address_id=arguments.get("contact_address_id"),
            )
            offer = result.get("item", {})
            return [
                TextContent(
                    type="text",
                    text=f"Offer updated successfully!\n\n"
                    f"ID: {offer.get('id')}\n"
                    f"Number: {offer.get('number')}\n"
                    f"Total: {offer.get('currency')} {offer.get('total')}\n\n"
                    f"Full details:\n{json.dumps(offer, indent=2)}",
                )
            ]

        elif name == "list_invoices":
            result = await client.list_invoices(
                query=arguments.get("query"),
                limit=arguments.get("limit", 20),
            )
            invoices = result.get("items", [])
            formatted = []
            for invoice in invoices:
                formatted.append(
                    {
                        "id": invoice.get("id"),
                        "number": invoice.get("number"),
                        "contact_name": invoice.get("contact_name"),
                        "date": invoice.get("date"),
                        "due": invoice.get("due"),
                        "total": invoice.get("total"),
                        "total_paid": invoice.get("total_paid"),
                        "currency": invoice.get("currency"),
                        "status": invoice.get("status"),
                    }
                )
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {"invoices": formatted, "total_count": len(formatted)}, indent=2
                    ),
                )
            ]

        elif name == "get_invoice":
            invoice_id = arguments["invoice_id"]
            result = await client.get_invoice(invoice_id)
            invoice = result.get("item", {})
            return [TextContent(type="text", text=json.dumps(invoice, indent=2))]

        elif name == "get_invoice_pdf":
            invoice_id = arguments["invoice_id"]
            document = await client.get_invoice_pdf(invoice_id)
            filename = sanitize_pdf_filename(document.filename, invoice_id)
            target = resolve_pdf_path(arguments.get("output_path"), filename)
            target.write_bytes(document.content)
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {
                            "invoice_id": invoice_id,
                            "path": str(target),
                            "filename": target.name,
                            "size_bytes": len(document.content),
                            "content_type": document.content_type,
                        },
                        indent=2,
                        ensure_ascii=False,
                    ),
                )
            ]

        elif name == "change_offer_status":
            result = await client.change_offer_status(
                offer_id=arguments["offer_id"],
                status=arguments["status"],
            )
            offer = result.get("item", {})
            return [
                TextContent(
                    type="text",
                    text=f"Offer status changed!\n\n"
                    f"ID: {offer.get('id')}\n"
                    f"Number: {offer.get('number')}\n"
                    f"Status: {offer.get('status')}\n"
                    f"Total: {offer.get('currency')} {offer.get('total')}",
                )
            ]

        elif name == "change_invoice_status":
            result = await client.change_invoice_status(
                invoice_id=arguments["invoice_id"],
                status=arguments["status"],
            )
            invoice = result.get("item", {})
            return [
                TextContent(
                    type="text",
                    text=f"Invoice status changed!\n\n"
                    f"ID: {invoice.get('id')}\n"
                    f"Number: {invoice.get('number')}\n"
                    f"Status: {invoice.get('status')}\n"
                    f"Total: {invoice.get('currency')} {invoice.get('total')}",
                )
            ]

        elif name == "list_contacts":
            result = await client.list_contacts(
                query=arguments.get("query"),
                limit=arguments.get("limit", 20),
            )
            contacts = result.get("items", [])
            formatted = []
            for contact in contacts:
                addresses = [
                    {
                        "id": addr.get("id"),
                        "street": addr.get("street"),
                        "city": addr.get("city"),
                        "postcode": addr.get("postcode"),
                    }
                    for addr in contact.get("addresses", [])
                ]
                formatted.append(
                    {
                        "id": contact.get("id"),
                        "name": contact.get("name"),
                        "type": contact.get("type"),
                        # Needed to send documents by mail; null when no email
                        # is stored on the customer in smallinvoice.
                        "email": contact.get("email"),
                        "phone": contact.get("phone"),
                        "main_address_id": contact.get("main_address_id"),
                        "addresses": addresses,
                    }
                )
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {"contacts": formatted, "total_count": len(formatted)},
                        indent=2,
                        ensure_ascii=False,
                    ),
                )
            ]

        elif name == "get_contact":
            result = await client.get_contact(arguments["contact_id"])
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        result.get("item", result), indent=2, ensure_ascii=False
                    ),
                )
            ]

        elif name == "create_contact":
            result = await client.create_contact(
                name=arguments["name"],
                contact_type=arguments.get("type", "C"),
                email=arguments.get("email"),
                phone=arguments.get("phone"),
                website=arguments.get("website"),
                language=arguments.get("language", "de"),
                currency=arguments.get("currency", "CHF"),
                vat_identification=arguments.get("vat_identification"),
                name_addition=arguments.get("name_addition"),
                notes=arguments.get("notes"),
                address=address_from_arguments(arguments) or {},
            )
            contact = result.get("item", result)
            return [
                TextContent(
                    type="text",
                    text=f"Contact created successfully!\n\n"
                    f"ID: {contact.get('id')}\n"
                    f"Name: {contact.get('name')}\n"
                    f"Main address ID: {contact.get('main_address_id')}\n\n"
                    f"Full details:\n"
                    f"{json.dumps(contact, indent=2, ensure_ascii=False)}",
                )
            ]

        elif name == "update_contact":
            result = await client.update_contact(
                contact_id=arguments["contact_id"],
                name=arguments.get("name"),
                contact_type=arguments.get("type"),
                email=arguments.get("email"),
                phone=arguments.get("phone"),
                website=arguments.get("website"),
                language=arguments.get("language"),
                currency=arguments.get("currency"),
                vat_identification=arguments.get("vat_identification"),
                name_addition=arguments.get("name_addition"),
                notes=arguments.get("notes"),
                address=address_from_arguments(arguments),
                address_id=arguments.get("address_id"),
            )
            contact = result.get("item", result)
            return [
                TextContent(
                    type="text",
                    text=f"Contact updated successfully!\n\n"
                    f"ID: {contact.get('id')}\n"
                    f"Name: {contact.get('name')}\n\n"
                    f"Full details:\n"
                    f"{json.dumps(contact, indent=2, ensure_ascii=False)}",
                )
            ]

        elif name == "delete_contact":
            contact_id = arguments["contact_id"]
            await client.delete_contact(contact_id)
            return [
                TextContent(type="text", text=f"Contact {contact_id} deleted.")
            ]

        elif name == "list_units":
            result = await client.list_units()
            return [
                TextContent(
                    type="text",
                    text=json.dumps(result.get("items", result), indent=2, ensure_ascii=False),
                )
            ]

        elif name == "list_isrs":
            result = await client.list_isrs()
            return [
                TextContent(
                    type="text",
                    text=json.dumps(result.get("items", result), indent=2, ensure_ascii=False),
                )
            ]

        elif name == "create_invoice":
            result = await client.create_invoice(
                positions=arguments["positions"],
                date=arguments.get("date"),
                due=arguments.get("due"),
                currency=arguments.get("currency", "CHF"),
                language=arguments.get("language", "de"),
                period_from=arguments.get("period_from"),
                period_to=arguments.get("period_to"),
                period_text=arguments.get("period_text"),
                title=arguments.get("title"),
                introduction=arguments.get("introduction"),
                conditions=arguments.get("conditions"),
                notes=arguments.get("notes"),
                contact_id=arguments.get("contact_id"),
                contact_address_id=arguments.get("contact_address_id"),
                isr_id=arguments.get("isr_id"),
                isr_position=arguments.get("isr_position"),
            )
            invoice = result.get("item", {})
            return [
                TextContent(
                    type="text",
                    text=f"Invoice created successfully!\n\n"
                    f"ID: {invoice.get('id')}\n"
                    f"Number: {invoice.get('number')}\n"
                    f"Total: {invoice.get('currency')} {invoice.get('total')}\n"
                    f"Status: {invoice.get('status')}\n\n"
                    f"Full details:\n{json.dumps(invoice, indent=2)}",
                )
            ]

        elif name == "update_invoice":
            invoice_id = arguments.pop("invoice_id")
            result = await client.update_invoice(
                invoice_id=invoice_id,
                positions=arguments.get("positions"),
                date=arguments.get("date"),
                due=arguments.get("due"),
                currency=arguments.get("currency"),
                language=arguments.get("language"),
                period_from=arguments.get("period_from"),
                period_to=arguments.get("period_to"),
                period_text=arguments.get("period_text"),
                title=arguments.get("title"),
                introduction=arguments.get("introduction"),
                conditions=arguments.get("conditions"),
                notes=arguments.get("notes"),
                contact_id=arguments.get("contact_id"),
                contact_address_id=arguments.get("contact_address_id"),
                isr_id=arguments.get("isr_id"),
                isr_position=arguments.get("isr_position"),
            )
            invoice = result.get("item", {})
            return [
                TextContent(
                    type="text",
                    text=f"Invoice updated successfully!\n\n"
                    f"ID: {invoice.get('id')}\n"
                    f"Number: {invoice.get('number')}\n"
                    f"Total: {invoice.get('currency')} {invoice.get('total')}\n\n"
                    f"Full details:\n{json.dumps(invoice, indent=2)}",
                )
            ]

        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except Exception as e:
        return [TextContent(type="text", text=f"Error: {str(e)}")]


# --- MCP protocol layer ----------------------------------------------------
#
# mcp 2.x takes the handlers as constructor arguments and speaks in request
# params and result objects, where 1.x used decorators and bare return values.
# These adapters hold that protocol shape at the edge so the handlers above
# stay plain functions over the smallinvoice API.


async def _on_list_resources(
    ctx: ServerRequestContext, params: PaginatedRequestParams | None
) -> ListResourcesResult:
    """Protocol handler for resources/list."""
    return ListResourcesResult(resources=await list_resources())


async def _on_read_resource(
    ctx: ServerRequestContext, params: ReadResourceRequestParams
) -> ReadResourceResult:
    """Protocol handler for resources/read."""
    uri = str(params.uri)
    return ReadResourceResult(
        contents=[
            TextResourceContents(
                uri=uri,
                mime_type="application/json",
                text=await read_resource(uri),
            )
        ]
    )


async def _on_list_tools(
    ctx: ServerRequestContext, params: PaginatedRequestParams | None
) -> ListToolsResult:
    """Protocol handler for tools/list."""
    return ListToolsResult(tools=await list_tools())


async def _on_call_tool(
    ctx: ServerRequestContext, params: CallToolRequestParams
) -> CallToolResult:
    """Protocol handler for tools/call.

    call_tool reports failures as text content, the way it did under 1.x, so
    there is no is_error to set here.
    """
    return CallToolResult(content=await call_tool(params.name, params.arguments or {}))


server = Server(
    "smallinvoice-mcp",
    on_list_resources=_on_list_resources,
    on_read_resource=_on_read_resource,
    on_list_tools=_on_list_tools,
    on_call_tool=_on_call_tool,
)


async def run_stdio_server() -> None:
    """Run the MCP server over stdio, the transport Claude Code launches locally."""
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    """Entry point for the local MCP server.

    The server speaks stdio only: the MCP client starts it as a child process
    and talks to it over stdin/stdout. There is nothing to host and no port to
    bind. ``parse_args`` takes no options, so a stray flag fails loudly instead
    of being ignored.
    """
    argparse.ArgumentParser(
        description="Smallinvoice MCP server (local stdio transport)",
    ).parse_args()

    try:
        asyncio.run(run_stdio_server())
    except KeyboardInterrupt:
        pass  # Clean exit on Ctrl+C


if __name__ == "__main__":
    main()
