# Smallinvoice MCP Server

An MCP (Model Context Protocol) server that enables Claude Code to create and manage offers and invoices in [Smallinvoice](https://www.smallinvoice.ch/).

It runs locally: the MCP client (Claude Code, PyCharm, ...) starts it as a child process and talks to it over stdio. There is nothing to host, no port to bind and no service to keep running, and the API credentials never leave your machine.

## Features

### Offers
- **list_offers** - List and search existing offers
- **get_offer** - Get details of a specific offer
- **create_offer** - Create new offers with positions
- **update_offer** - Update existing offers

### Invoices
- **list_invoices** - List and search existing invoices
- **get_invoice** - Get details of a specific invoice
- **create_invoice** - Create new invoices with positions and service periods
- **update_invoice** - Update existing invoices
- **get_invoice_pdf** - Download the rendered invoice PDF and save it locally (e.g. to attach it to an email)
- **change_invoice_status** - Move an invoice between draft, sent, paid and deleted

### Contacts & payment slips
- **list_contacts** - Search contacts (customers) by name to find a `contact_id`, email and address
- **get_contact** - Get one contact including its addresses
- **create_contact** - Create a customer with its address, ready to be invoiced
- **update_contact** - Change contact fields and the main address
- **delete_contact** - Remove a contact (rejected while documents reference it)
- **list_isrs** - List configured QR/ISR payment slips (e.g. QR-bill) with their ids

`create_contact` takes the address as flat arguments (`street`, `street_no`, `street2`,
`postcode`, `city`, `country`, default `CH`) and returns the new `contact_id` plus
`main_address_id`, which is exactly what `create_invoice`/`create_offer` need. Smallinvoice
requires a main address, so `name` and `city` are mandatory and a street is expected.
On `update_contact` any address argument updates the contact's main address in place
(partial updates keep the other fields); pass `address_id` to target a different one.

> Smallinvoice indexes new contacts with a few seconds of delay: right after `create_contact`
> the contact is readable by id, while `list_contacts` and the address list can still come
> back empty. `get_contact` and the invoice address resolution work around this by reading
> the address by its id, so creating a contact and invoicing it in one go is safe.

Pass `contact_id` to `create_invoice`/`update_invoice` to assign the customer directly
(the main address is resolved automatically). The configured QR/ISR payment slip
(`SMALLINVOICE_DEFAULT_ISR_ID`) is attached to new invoices automatically, so no manual
reassignment or QR setup is needed in the Smallinvoice UI. Omit `contact_id` to fall back
to the default contact.

> Looking up contacts requires the API credential to include the `contact` OAuth scope.
> If it is not granted, the client falls back to the `offer invoice` scope and invoicing
> still works, but `list_contacts` will be unavailable.

## Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/smallinvoice-mcp.git
cd smallinvoice-mcp

# Install dependencies
pip install -e .

# For development (includes test dependencies)
pip install -e ".[dev]"
```

## Configuration

### Environment Variables

The server requires the following environment variables:

| Variable | Description |
|----------|-------------|
| `SMALLINVOICE_CLIENT_ID` | Your Smallinvoice API client ID |
| `SMALLINVOICE_CLIENT_SECRET` | Your Smallinvoice API client secret |
| `SMALLINVOICE_DEFAULT_CONTACT_ID` | Default contact ID for new offers/invoices |
| `SMALLINVOICE_DEFAULT_ADDRESS_ID` | Default address ID for new offers/invoices |
| `SMALLINVOICE_DEFAULT_ISR_ID` | (Optional) QR/ISR payment slip id attached to new invoices automatically |
| `SMALLINVOICE_DEFAULT_ISR_POSITION` | (Optional) Payment slip position, default `L` |
| `SMALLINVOICE_PDF_DIR` | (Optional) Directory `get_invoice_pdf` writes to when no `output_path` is given, default `<temp dir>/smallinvoice-pdfs` |

### Using 1Password CLI

If you use 1Password, you can reference secrets directly:

```
SMALLINVOICE_CLIENT_ID="op://<vault>/smallinvoice/client_id"
SMALLINVOICE_CLIENT_SECRET="op://<vault>/smallinvoice/client_secret"
```

### Getting API Credentials

1. Log in to your Smallinvoice account
2. Go to **Home** > **Users** > **API V2**
3. Create a new client with the `offer invoice` scope
4. Copy the Client ID and Client Secret

## Usage with Claude Code

The server is launched by the MCP client, so all you configure is the command
that starts it.

### Option 1: Project `.mcp.json` with 1Password (recommended)

Credentials stay as `op://` references in `.env` and are injected by `op run`
when the server process starts:

```json
{
  "mcpServers": {
    "smallinvoice": {
      "command": "op",
      "args": ["run", "--env-file=.env", "--", "uv", "run", "smallinvoice-mcp"]
    }
  }
}
```

> `op run` prompts for 1Password unlock when Claude Code starts the server, so
> be at your machine the first time it launches in a session.

### Option 2: Plain environment variables

```json
{
  "mcpServers": {
    "smallinvoice": {
      "command": "uv",
      "args": ["run", "smallinvoice-mcp"],
      "env": {
        "SMALLINVOICE_CLIENT_ID": "your_client_id",
        "SMALLINVOICE_CLIENT_SECRET": "your_client_secret",
        "SMALLINVOICE_DEFAULT_CONTACT_ID": "your_contact_id",
        "SMALLINVOICE_DEFAULT_ADDRESS_ID": "your_address_id"
      }
    }
  }
}
```

Without `uv`, use the installed console script (`"command": "smallinvoice-mcp"`)
or the module (`"command": "python", "args": ["-m", "smallinvoice_mcp.server"]`).

### Option 3: Claude CLI

```bash
claude mcp add smallinvoice -- uv run smallinvoice-mcp
```

## Example Usage

Once configured, you can ask Claude to create offers and invoices using natural language:

```
Create an offer for M365 Business Premium setup including:
- Tenant configuration (2 hours at 180 CHF/hour)
- Mail migration for 10 users (4 hours at 180 CHF/hour)
- Conditional Access setup (1.5 hours at 180 CHF/hour)
```

```
Create an invoice for January IT support:
- Remote support (8 hours at 150 CHF/hour)
- On-site visit (3 hours at 180 CHF/hour)
Service period: 2024-01-01 to 2024-01-31, due in 30 days
```

Claude will use the appropriate tool to generate the offer or invoice with positions.

## Development

### Running Tests

```bash
# Run all tests
pytest

# Run with verbose output
pytest -v

# Run specific test file
pytest tests/test_api_client.py
```

### Running the Server Manually

The server speaks stdio and expects an MCP client on the other end, so running
it by hand is only useful as a smoke test: it starts, waits for JSON-RPC on
stdin and exits on Ctrl+C.

```bash
op run --env-file=.env -- uv run smallinvoice-mcp
```

It takes no arguments; there is no host, port or HTTP mode.

### PyCharm Configuration

1. **Run MCP Server:**
   - Run > Edit Configurations > Add New > Python
   - Module name: `smallinvoice_mcp.server`
   - Set environment variables as needed

2. **Run Tests:**
   - Run > Edit Configurations > Add New > pytest
   - Target: `tests/`

## API Reference

### list_offers

List offers with optional search.

**Parameters:**
- `query` (string, optional): Search query
- `limit` (integer, optional): Max results (default: 20, max: 200)

### get_offer

Get details of a specific offer.

**Parameters:**
- `offer_id` (integer, required): The offer ID

### create_offer

Create a new offer.

**Parameters:**
- `positions` (array, required): List of position objects
  - `name` (string, required): Position name
  - `price` (number, required): Price per unit
  - `description` (string, optional): Description
  - `amount` (number, optional): Quantity (default: 1)
  - `vat` (number, optional): VAT rate (default: 8.1)
- `date` (string, optional): Offer date (YYYY-MM-DD)
- `valid_until` (string, optional): Valid until date
- `currency` (string, optional): Currency code (default: CHF)
- `language` (string, optional): Language code (default: de)
- `title` (string, optional): Document title
- `introduction` (string, optional): Introduction text
- `conditions` (string, optional): Terms and conditions
- `notes` (string, optional): Internal notes

### update_offer

Update an existing offer.

**Parameters:**
- `offer_id` (integer, required): The offer ID to update
- All other parameters from `create_offer` are optional

### list_invoices

List invoices with optional search.

**Parameters:**
- `query` (string, optional): Search query
- `limit` (integer, optional): Max results (default: 20, max: 200)

### get_invoice

Get details of a specific invoice.

**Parameters:**
- `invoice_id` (integer, required): The invoice ID

### get_invoice_pdf

Download the rendered PDF of an invoice and save it to disk. Returns the absolute path,
filename and size as JSON.

**Parameters:**
- `invoice_id` (integer, required): The invoice ID
- `output_path` (string, optional): A directory, or a full file path ending in `.pdf`.
  Anything without a `.pdf` suffix is treated as a directory, and missing directories are
  created. Defaults to `SMALLINVOICE_PDF_DIR`, or `<temp dir>/smallinvoice-pdfs`.

### change_invoice_status

Change an invoice's status, for example from draft to sent so it counts as an open
receivable.

**Parameters:**
- `invoice_id` (integer, required): The invoice ID
- `status` (string, required): Target status code. `DR` draft, `S` sent (issued),
  `P` paid, `D` deleted. Lower case is accepted and normalised.

### create_invoice

Create a new invoice.

**Parameters:**
- `positions` (array, required): List of position objects
  - `name` (string, required): Position name
  - `price` (number, required): Price per unit
  - `description` (string, optional): Description
  - `amount` (number, optional): Quantity (default: 1)
  - `vat` (number, optional): VAT rate (default: 0)
  - `is_product` (boolean, optional): True for products (piece unit), false for services (hour unit)
- `date` (string, optional): Invoice date (YYYY-MM-DD, default: today)
- `due` (string, optional): Due date (YYYY-MM-DD, default: 30 days from now)
- `currency` (string, optional): Currency code (default: CHF)
- `language` (string, optional): Language code (default: de)
- `period_from` (string, optional): Service period start date (YYYY-MM-DD)
- `period_to` (string, optional): Service period end date (YYYY-MM-DD)
- `period_text` (string, optional): Service/delivery period description
- `title` (string, optional): Document title
- `introduction` (string, optional): Introduction text
- `conditions` (string, optional): Terms and conditions
- `notes` (string, optional): Internal notes

### update_invoice

Update an existing invoice.

**Parameters:**
- `invoice_id` (integer, required): The invoice ID to update
- All other parameters from `create_invoice` are optional

## License

MIT
