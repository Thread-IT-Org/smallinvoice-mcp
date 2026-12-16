# smallinvoice MCP server

[![Tests](https://github.com/Thread-IT-Org/smallinvoice-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/Thread-IT-Org/smallinvoice-mcp/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

An [MCP (Model Context Protocol)](https://modelcontextprotocol.io/) server that lets Claude
and other MCP clients work with offers, invoices and contacts in
[smallinvoice](https://www.smallinvoice.ch/), the Swiss invoicing service, through its
[API v2](https://api.smallinvoice.com/v2/doc/).

> **Unofficial.** This is a community project maintained by Thread IT. It is not
> affiliated with, endorsed by or supported by smallinvoice. smallinvoice is a trademark
> of its owner. The server creates, changes and deletes real invoices, offers and
> contacts in your account: review what your assistant does.

> **Important: smallinvoice API access since December 2026.** On 15 December 2026
> smallinvoice disclosed a data breach through its API v1. Since then:
>
> - All API credentials were regenerated. Client ids and secrets issued before the
>   incident no longer work: get the new ones from your smallinvoice account.
> - API v1 and v2 only accept requests from **whitelisted IPv4 addresses**. Ask
>   smallinvoice support (support@smallinvoice.com) to whitelist the public IPv4 address
>   of the machine that runs this server.
>
> Requests from any other address fail, so this server cannot work until both steps are
> done. See [Troubleshooting](#troubleshooting).

## Contents

- [How it works](#how-it-works)
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Client setup](#client-setup)
- [Tool reference](#tool-reference)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Security](#security)
- [License](#license)

## How it works

The server runs on your machine. Your MCP client (Claude Code, Claude Desktop or any other
client) starts it as a child process and talks to it over stdio. There is nothing to host,
no port to open and no service to keep running. Your API credentials are read from the
environment and are only sent to the smallinvoice API.

Because the server runs locally, **your machine's public IPv4 address** is the one that
has to be whitelisted by smallinvoice.

## Features

- **Offers**: list, search, read, create, update, change status, download as PDF.
- **Invoices**: list, search, read, create (with service period), update, change status,
  download as PDF. A configured QR-bill payment slip is attached to new invoices
  automatically.
- **Contacts**: search, read, create with address, update, delete.
- **Positions**: services or products, units (hour, day, month, year, item, flat rate
  and more), percent or absolute discounts, VAT per line.
- **Configuration**: list units and QR/ISR payment slips with their ids.
- **Business profile**: an optional JSON file with company info, defaults and writing
  rules, exposed to the model as the `config://business` resource.

Example prompts:

```
Create an invoice for Muster AG for October IT support:
8 hours remote support at CHF 150 per hour and 2 hours on site at CHF 180.
Service period 1 to 31 October 2026.
```

```
Create an offer for a website relaunch: design 12 hours at CHF 140,
development as a flat rate of CHF 4'800 with a CHF 300 discount,
and hosting at CHF 25 per month for 12 months.
```

```
Download the PDF of invoice 10001 to ~/Documents/Invoices and mark it as sent.
```

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/) (recommended) or pip
- A smallinvoice account with an API v2 client (client id and secret, see below)
- A static public IPv4 address that smallinvoice has whitelisted for your account

## Installation

```bash
git clone https://github.com/Thread-IT-Org/smallinvoice-mcp.git
cd smallinvoice-mcp
uv sync
```

Without uv: `python -m venv .venv`, activate it, then `pip install -e .`.

To run without cloning, uv can start the server straight from GitHub:

```bash
uvx --from git+https://github.com/Thread-IT-Org/smallinvoice-mcp smallinvoice-mcp
```

## Configuration

### Getting API credentials

1. Log in to smallinvoice.
2. Go to **Home > Users > API V2** and create a new client.
3. Grant the scopes `offer`, `invoice`, `contact` and `configuration`.
4. Copy the client id and client secret.
5. Ask support@smallinvoice.com to whitelist the public IPv4 address of the machine that
   runs the server (see the notice at the top).

The server requests all four scopes. If the client lacks some of them, the server drops
those and continues with what it was granted, as long as `offer invoice` remains:

| Scope | Needed for |
|-------|------------|
| `offer` | All offer tools |
| `invoice` | All invoice tools |
| `contact` | `list_contacts`, `get_contact`, `create_contact`, `update_contact`, `delete_contact`, and resolving a contact's main address |
| `configuration` | `list_isrs`, `list_units` |

### Environment variables

The server reads these variables from its process environment only; it does not load a
`.env` file by itself. Put them in the `env` block of your MCP client configuration (see
[Client setup](#client-setup)), or keep them in a `.env` file (gitignored, start from
`.env.example`) and have the client start the server through a command that loads it:

- `uv --directory /absolute/path/to/smallinvoice-mcp run --env-file /absolute/path/to/smallinvoice-mcp/.env smallinvoice-mcp`
  for plain values
- `op run --env-file=/absolute/path/to/smallinvoice-mcp/.env -- uv --directory /absolute/path/to/smallinvoice-mcp run smallinvoice-mcp`
  for `op://` references (see [Optional: secrets from 1Password](#optional-secrets-from-1password))

A `.env` file that is not passed this way is ignored, and every tool call then fails for
missing credentials.

Required:

| Variable | Description |
|----------|-------------|
| `SMALLINVOICE_CLIENT_ID` | API v2 client id |
| `SMALLINVOICE_CLIENT_SECRET` | API v2 client secret |

Optional:

| Variable | Default | Description |
|----------|---------|-------------|
| `SMALLINVOICE_DEFAULT_CONTACT_ID` | unset | Contact used when `create_offer` or `create_invoice` gets no `contact_id` |
| `SMALLINVOICE_DEFAULT_ADDRESS_ID` | unset | Address used together with the default contact |
| `SMALLINVOICE_DEFAULT_ISR_ID` | unset | QR/ISR payment slip attached to new invoices (find ids with `list_isrs`) |
| `SMALLINVOICE_DEFAULT_ISR_POSITION` | `L` | Position of the payment slip on the invoice |
| `SMALLINVOICE_PDF_DIR` | `<temp dir>/smallinvoice-pdfs` | Where PDFs are saved when no `output_path` is given |
| `SMALLINVOICE_BUSINESS_CONFIG` | see below | Path to a business config JSON file |

Passing `contact_id` on every create call is the normal way to address a customer. The
default contact is a convenience for accounts that mostly invoice one customer. Blank
values count as unset.

### Business config (optional)

The `config://business` resource gives the model context about your company: profile,
the defaults for offers and invoices, and writing rules for document texts. The server
looks for the file in this order:

1. The path in `SMALLINVOICE_BUSINESS_CONFIG` (an error if that file does not exist)
2. `business_config.json` in the repository root (source checkouts only)
3. `~/.config/smallinvoice-mcp/business_config.json`

Without a file the resource serves built-in defaults. Start from
[`business_config.example.json`](business_config.example.json):

```bash
cp business_config.example.json business_config.json
```

The file is context for the model; the tools themselves do not read it.

> **VAT:** positions default to 0% VAT, which only suits businesses that are not VAT
> registered. If you charge VAT, tell the assistant the rate (for example 8.1) or put it
> into your business config and writing rules so it is passed on every position.

## Client setup

Replace `/absolute/path/to/smallinvoice-mcp` with the folder you cloned into.

### Claude Code

```bash
claude mcp add smallinvoice \
  -e SMALLINVOICE_CLIENT_ID=your_client_id \
  -e SMALLINVOICE_CLIENT_SECRET=your_client_secret \
  -- uv --directory /absolute/path/to/smallinvoice-mcp run smallinvoice-mcp
```

Or, inside this repository, copy [`.mcp.json.example`](.mcp.json.example) to `.mcp.json`
(gitignored). It reads the credentials from your shell environment.

### Claude Desktop

Edit `claude_desktop_config.json`:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "smallinvoice": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/smallinvoice-mcp", "run", "smallinvoice-mcp"],
      "env": {
        "SMALLINVOICE_CLIENT_ID": "your_client_id",
        "SMALLINVOICE_CLIENT_SECRET": "your_client_secret",
        "SMALLINVOICE_DEFAULT_ISR_ID": "123456789"
      }
    }
  }
}
```

Claude Desktop does not use your shell's `PATH`, so you may need the absolute path to `uv`
(`which uv` on macOS, `where uv` on Windows) as `command`. Restart Claude Desktop after
editing the file.

### Other MCP clients

Any client that can start a stdio server works. The command is
`uv --directory /absolute/path/to/smallinvoice-mcp run smallinvoice-mcp`, or
`smallinvoice-mcp` / `python -m smallinvoice_mcp.server` inside an environment where the
package is installed. The server takes no arguments.

### Optional: secrets from 1Password

Instead of plain values, keep `op://` references in `.env` (see `.env.example`) and let
the [1Password CLI](https://developer.1password.com/docs/cli/) inject them when the
server starts:

```json
{
  "mcpServers": {
    "smallinvoice": {
      "command": "op",
      "args": [
        "run", "--env-file=/absolute/path/to/smallinvoice-mcp/.env", "--",
        "uv", "--directory", "/absolute/path/to/smallinvoice-mcp", "run", "smallinvoice-mcp"
      ]
    }
  }
}
```

`op run` asks you to unlock 1Password when the client starts the server, so be at your
machine when the client launches.

## Tool reference

### Offers

| Tool | Parameters | Notes |
|------|------------|-------|
| `list_offers` | `query`, `limit` (20, max 200) | Search and list offers |
| `get_offer` | **`offer_id`** | Full offer with positions |
| `get_offer_pdf` | **`offer_id`**, `output_path` | Saves the PDF, returns path, filename and size |
| `create_offer` | **`positions`**, `date` (today), `valid_until` (+30 days), `currency` (CHF), `language` (de), `title`, `introduction`, `conditions`, `notes`, `contact_id`, `contact_address_id` | Falls back to the default contact without `contact_id` |
| `update_offer` | **`offer_id`**, plus any `create_offer` field | Only the fields given change |
| `change_offer_status` | **`offer_id`**, **`status`** | `DR` draft, `S` sent, `DE` declined, `D` deleted |

### Invoices

| Tool | Parameters | Notes |
|------|------------|-------|
| `list_invoices` | `query`, `limit` (20, max 200) | Search and list invoices |
| `get_invoice` | **`invoice_id`** | Full invoice with positions |
| `get_invoice_pdf` | **`invoice_id`**, `output_path` | Saves the PDF, returns path, filename and size |
| `create_invoice` | **`positions`**, `date` (today), `due` (+30 days), `currency` (CHF), `language` (de), `period_from`, `period_to`, `period_text`, `title`, `introduction`, `conditions`, `notes`, `contact_id`, `contact_address_id`, `isr_id`, `isr_position` (L) | Attaches the default payment slip unless `isr_id` is given |
| `update_invoice` | **`invoice_id`**, plus any `create_invoice` field | Only the fields given change |
| `change_invoice_status` | **`invoice_id`**, **`status`** | `DR` draft, `S` sent, `P` paid, `D` deleted |

### Contacts

| Tool | Parameters | Notes |
|------|------------|-------|
| `list_contacts` | `query`, `limit` (20) | Find a `contact_id`, email and address by name |
| `get_contact` | **`contact_id`** | Contact with its addresses |
| `create_contact` | **`name`**, **`city`**, `type` (`C` company or `P` person, default `C`), `email`, `phone`, `website`, `language` (de), `currency` (CHF), `vat_identification`, `name_addition`, `notes`, `street`, `street_no`, `street2`, `postcode`, `country` (CH) | Returns `contact_id` and `main_address_id` |
| `update_contact` | **`contact_id`**, any `create_contact` field, `address_id` | Address fields update the main address unless `address_id` is given |
| `delete_contact` | **`contact_id`** | Rejected while documents reference the contact |

### Configuration

| Tool | Parameters | Notes |
|------|------------|-------|
| `list_units` | none | Units with ids and scopes, for `unit_id` on positions |
| `list_isrs` | none | QR/ISR payment slips with ids, for `isr_id` |

Required parameters are in bold; defaults are in brackets. Dates use `YYYY-MM-DD`.

### Position object

| Field | Default | Description |
|-------|---------|-------------|
| **`name`** | | Position title |
| **`price`** | | Price per unit in the document currency |
| `description` | | Longer description |
| `amount` | 1 | Quantity |
| `vat` | 0 | VAT rate in percent |
| `is_product` | false | `true` for products (unit item), `false` for services (unit hour) |
| `unit_id` | from `is_product` | 1 hour, 2 day, 3 month, 4 quarter, 6 year, 7 item, 13 flat rate (see `list_units`) |
| `discount_rate` | | Discount on the line |
| `discount_type` | `P` | `P` percent, `A` absolute amount |

### Resource

| URI | Type | Content |
|-----|------|---------|
| `config://business` | `application/json` | The business config, see [Business config](#business-config-optional) |

### Behaviour worth knowing

- **Address resolution:** pass `contact_id` and the contact's main address is used
  automatically. Pass `contact_address_id` to pick another address.
- **New contacts:** smallinvoice indexes new contacts with a delay of a few seconds, so
  `list_contacts` may not find a contact right after `create_contact`. Reading it by id
  works immediately, so creating a contact and invoicing it in one go is safe.
- **Units are scoped:** service units (hour, day, month, quarter, year) only stick on
  positions with `is_product` false; smallinvoice silently changes them to item
  otherwise. Flat rate fits both. Documents group services and products into separate
  blocks.
- **Discounts:** a 100% discount keeps an included service visible on the document at
  zero cost.
- **PDF paths:** `output_path` may be a folder or a file path ending in `.pdf`. Anything
  else is treated as a folder; missing folders are created.

## Troubleshooting

**Every call fails with a 4xx error from `/auth/access-tokens`.** Check, in this order:

1. The client id and secret were created or regenerated after 15 December 2026.
2. The public IPv4 address of the machine running the server is whitelisted by
   smallinvoice. Compare it with what support whitelisted (for example
   `curl -4 https://ifconfig.me`). Home connections often change address; a VPN or office
   connection with a fixed IPv4 address helps. IPv6-only connections do not work.
3. The variables actually reach the server process (Claude Desktop does not read your
   shell profile).

**`list_contacts` or `list_isrs` is unavailable.** The API client lacks the `contact` or
`configuration` scope. Add it in smallinvoice and restart the server.

**Creating an offer or invoice fails without `contact_id`.** No default contact is set.
Pass `contact_id` (look it up with `list_contacts`) or set
`SMALLINVOICE_DEFAULT_CONTACT_ID`.

**`SMALLINVOICE_..._ID must be a whole number`.** One of the optional id variables holds
something other than digits. Leave it empty or remove it.

**The server does not start in Claude Desktop.** Use the absolute path to `uv` and an
absolute `--directory`.

## Development

```bash
uv sync --extra dev
uv run --extra dev pytest tests/ -q
```

The tests mock the smallinvoice API with [respx](https://lundberg.github.io/respx/) and
never touch the network. CI runs them on Python 3.12, 3.13 and 3.14 against the locked
dependencies. As a smoke test, `uv run smallinvoice-mcp` starts the server, waits for
JSON-RPC on stdin and exits on Ctrl+C.

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines and the
[official API v2 documentation](https://api.smallinvoice.com/v2/doc/) for the endpoints.

## Security

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md). Never commit
`.env`, `.mcp.json` or other files with credentials; all of them are gitignored.

## License

[MIT](LICENSE), Copyright (c) 2026 Thread IT. Provided as is, without warranty: you are
responsible for the documents the server creates in your smallinvoice account.
