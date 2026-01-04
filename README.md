# Smallinvoice MCP Server

An MCP (Model Context Protocol) server that enables Claude Code to create and manage offers in [Smallinvoice](https://www.smallinvoice.ch/).

## Features

- **list_offers** - List and search existing offers
- **get_offer** - Get details of a specific offer
- **create_offer** - Create new offers with positions
- **update_offer** - Update existing offers

All offers are created with a default contact ID for data protection. You manually reassign them to the actual customer in the Smallinvoice UI.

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
| `SMALLINVOICE_DEFAULT_CONTACT_ID` | Default contact ID for new offers |
| `SMALLINVOICE_DEFAULT_ADDRESS_ID` | Default address ID for new offers |

### Using 1Password CLI

If you use 1Password, you can reference secrets directly:

```
SMALLINVOICE_CLIENT_ID="op://<vault>/smallinvoice/client_id"
SMALLINVOICE_CLIENT_SECRET="op://<vault>/smallinvoice/client_secret"
```

### Getting API Credentials

1. Log in to your Smallinvoice account
2. Go to **Home** > **Users** > **API V2**
3. Create a new client with the `offer` scope
4. Copy the Client ID and Client Secret

## Usage with Claude Code

### Option 1: HTTP/SSE (Recommended)

Start the server manually with 1Password credentials, then connect Claude Code via SSE:

1. Start the server:
   ```bash
   op run --env-file=.env -- python -m smallinvoice_mcp.server --http
   ```

2. Add to your `.mcp.json`:
   ```json
   {
     "mcpServers": {
       "smallinvoice": {
         "type": "sse",
         "url": "http://localhost:8000/sse"
       }
     }
   }
   ```

This approach keeps credentials in your terminal/IDE and doesn't pass them through Claude Code.

### Option 2: stdio with Environment Variables

Add the server directly to your Claude Code configuration:

```json
{
  "mcpServers": {
    "smallinvoice": {
      "type": "stdio",
      "command": "python",
      "args": ["-m", "smallinvoice_mcp.server"],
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

### Option 3: Claude CLI

```bash
claude mcp add smallinvoice --transport stdio -- python -m smallinvoice_mcp.server
```

## Example Usage

Once configured, you can ask Claude to create offers using natural language:

```
Create an offer for M365 Business Premium setup including:
- Tenant configuration (2 hours at 180 CHF/hour)
- Mail migration for 10 users (4 hours at 180 CHF/hour)
- Conditional Access setup (1.5 hours at 180 CHF/hour)
```

Claude will use the `create_offer` tool to generate the offer with appropriate positions.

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

**stdio mode (default):**
```bash
python -m smallinvoice_mcp.server
```

**HTTP/SSE mode (standalone server):**
```bash
# Start server with 1Password CLI to inject credentials
op run --env-file=.env -- python -m smallinvoice_mcp.server --http

# Or with explicit environment variables
python -m smallinvoice_mcp.server --http --host 127.0.0.1 --port 8000
```

The HTTP server exposes:
- SSE endpoint: `http://localhost:8000/sse`
- Messages endpoint: `http://localhost:8000/messages/`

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
  - `vat` (number, optional): VAT rate (default: 0)
  - `is_product` (boolean, optional): Set to true for products/hardware, false for services (default: false)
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

## Products vs Services

Positions can be marked as products or services using the `is_product` parameter:

```json
// Product (hardware)
{"name": "QNAP NAS", "price": 723, "amount": 1, "is_product": true}

// Service (default)
{"name": "Setup & Configuration", "price": 149, "amount": 2}
```

Products and services are displayed separately in Smallinvoice offers.

## License

MIT
