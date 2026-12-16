# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0]

First public release.

### Added

- Offers: list, get, create, update, change status, download PDF.
- Invoices: list, get, create, update, change status, download PDF, with
  service periods and an automatic QR-bill payment slip.
- Contacts: list, get, create, update, delete, with flat address arguments.
- Configuration: list units and QR/ISR payment slips.
- Positions with units, product or service type and percent or amount
  discounts.
- `config://business` resource with company profile and defaults, loaded
  from `SMALLINVOICE_BUSINESS_CONFIG`, the checkout root or
  `~/.config/smallinvoice-mcp/`.
