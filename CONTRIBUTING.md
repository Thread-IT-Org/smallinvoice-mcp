# Contributing

Thanks for helping. Issues and pull requests are welcome.

## Setup

```bash
uv sync --extra dev
uv run --extra dev pytest tests/ -q
```

## Guidelines

- Tests must not hit the network. Mock the smallinvoice API with `respx`, as
  the existing tests do.
- Use fictional data in fixtures and examples (Muster AG, example.ch, ids
  like 111 or 12345). Never copy real customers, addresses, document numbers
  or ids from a smallinvoice account.
- When you add or change a tool, update its schema in
  `src/smallinvoice_mcp/server.py` and the tool table in `README.md`
  together.
- Keep `uv.lock` in sync (`uv lock`); CI runs with `--locked`.
- Pull requests target `master`. Keep them small and describe the change
  and how you tested it.

Security issues: see [SECURITY.md](SECURITY.md).
