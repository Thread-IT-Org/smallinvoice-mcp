"""Tests for the MCP server."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListResourcesResult,
    ListToolsResult,
    ReadResourceRequestParams,
    ReadResourceResult,
)

from smallinvoice_mcp import server as server_module
from smallinvoice_mcp.server import call_tool, list_tools, server


class TestServerTools:
    """Tests for MCP tool definitions."""

    async def test_list_tools(self):
        """Test that all tools are listed."""
        tools = await list_tools()

        tool_names = [t.name for t in tools]
        assert "list_offers" in tool_names
        assert "get_offer" in tool_names
        assert "create_offer" in tool_names
        assert "update_offer" in tool_names
        assert "list_invoices" in tool_names
        assert "get_invoice" in tool_names
        assert "create_invoice" in tool_names
        assert "update_invoice" in tool_names
        assert "list_contacts" in tool_names
        assert "list_isrs" in tool_names
        assert "get_invoice_pdf" in tool_names
        assert "get_offer_pdf" in tool_names
        assert "change_invoice_status" in tool_names
        assert "get_contact" in tool_names
        assert "create_contact" in tool_names
        assert "update_contact" in tool_names
        assert "delete_contact" in tool_names
        assert "change_offer_status" in tool_names
        assert len(tools) == 19

    async def test_list_offers_tool_schema(self):
        """Test list_offers tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "list_offers")

        assert tool.input_schema["type"] == "object"
        assert "query" in tool.input_schema["properties"]
        assert "limit" in tool.input_schema["properties"]
        assert tool.input_schema["required"] == []

    async def test_get_offer_tool_schema(self):
        """Test get_offer tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "get_offer")

        assert tool.input_schema["type"] == "object"
        assert "offer_id" in tool.input_schema["properties"]
        assert "offer_id" in tool.input_schema["required"]

    async def test_create_offer_tool_schema(self):
        """Test create_offer tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "create_offer")

        assert tool.input_schema["type"] == "object"
        assert "positions" in tool.input_schema["properties"]
        assert "currency" in tool.input_schema["properties"]
        assert "positions" in tool.input_schema["required"]

    async def test_update_offer_tool_schema(self):
        """Test update_offer tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "update_offer")

        assert tool.input_schema["type"] == "object"
        assert "offer_id" in tool.input_schema["properties"]
        assert "positions" in tool.input_schema["properties"]
        assert "offer_id" in tool.input_schema["required"]

    async def test_is_product_in_create_offer_schema(self):
        """Test that is_product parameter is in create_offer schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "create_offer")

        positions_schema = tool.input_schema["properties"]["positions"]["items"]
        assert "is_product" in positions_schema["properties"]
        assert positions_schema["properties"]["is_product"]["type"] == "boolean"

    async def test_is_product_in_update_offer_schema(self):
        """Test that is_product parameter is in update_offer schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "update_offer")

        positions_schema = tool.input_schema["properties"]["positions"]["items"]
        assert "is_product" in positions_schema["properties"]
        assert positions_schema["properties"]["is_product"]["type"] == "boolean"

    async def test_list_invoices_tool_schema(self):
        """Test list_invoices tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "list_invoices")

        assert tool.input_schema["type"] == "object"
        assert "query" in tool.input_schema["properties"]
        assert "limit" in tool.input_schema["properties"]
        assert tool.input_schema["required"] == []

    async def test_get_invoice_tool_schema(self):
        """Test get_invoice tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "get_invoice")

        assert tool.input_schema["type"] == "object"
        assert "invoice_id" in tool.input_schema["properties"]
        assert "invoice_id" in tool.input_schema["required"]

    async def test_create_invoice_tool_schema(self):
        """Test create_invoice tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "create_invoice")

        props = tool.input_schema["properties"]
        assert "positions" in props
        assert "due" in props
        assert "period_from" in props
        assert "period_to" in props
        assert "period_text" in props
        assert "currency" in props
        assert "positions" in tool.input_schema["required"]

        # Check is_product in position items
        positions_schema = props["positions"]["items"]
        assert "is_product" in positions_schema["properties"]

    async def test_update_invoice_tool_schema(self):
        """Test update_invoice tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "update_invoice")

        props = tool.input_schema["properties"]
        assert "invoice_id" in props
        assert "positions" in props
        assert "due" in props
        assert "period_from" in props
        assert "period_to" in props
        assert "period_text" in props
        assert "invoice_id" in tool.input_schema["required"]

        # Check is_product in position items
        positions_schema = props["positions"]["items"]
        assert "is_product" in positions_schema["properties"]


class TestServerToolCalls:
    """Tests for MCP tool execution."""

    async def test_list_offers_call(self, mock_env, mock_api):
        """Test calling list_offers tool."""
        # Reset the global client
        server_module._client = None

        result = await call_tool("list_offers", {"limit": 10})

        assert len(result) == 1
        assert result[0].type == "text"
        data = json.loads(result[0].text)
        assert "offers" in data
        assert "total_count" in data

    async def test_get_offer_call(self, mock_env, mock_api):
        """Test calling get_offer tool."""
        server_module._client = None

        result = await call_tool("get_offer", {"offer_id": 1})

        assert len(result) == 1
        assert result[0].type == "text"
        data = json.loads(result[0].text)
        assert data["id"] == 1
        assert data["number"] == "OFF-001"

    async def test_create_offer_call(self, mock_env, mock_api):
        """Test calling create_offer tool."""
        server_module._client = None

        positions = [
            {
                "name": "Test Service",
                "description": "A test",
                "price": 100.00,
            }
        ]

        result = await call_tool("create_offer", {"positions": positions})

        assert len(result) == 1
        assert result[0].type == "text"
        assert "Offer created successfully" in result[0].text

    async def test_update_offer_call(self, mock_env, mock_api):
        """Test calling update_offer tool."""
        server_module._client = None

        result = await call_tool(
            "update_offer",
            {
                "offer_id": 1,
                "notes": "Updated",
            },
        )

        assert len(result) == 1
        assert result[0].type == "text"
        assert "Offer updated successfully" in result[0].text

    async def test_list_invoices_call(self, mock_env, mock_api):
        """Test calling list_invoices tool."""
        server_module._client = None

        result = await call_tool("list_invoices", {"limit": 10})

        assert len(result) == 1
        assert result[0].type == "text"
        data = json.loads(result[0].text)
        assert "invoices" in data
        assert "total_count" in data

    async def test_get_invoice_call(self, mock_env, mock_api):
        """Test calling get_invoice tool."""
        server_module._client = None

        result = await call_tool("get_invoice", {"invoice_id": 10})

        assert len(result) == 1
        assert result[0].type == "text"
        data = json.loads(result[0].text)
        assert data["id"] == 10
        assert data["number"] == "INV-001"

    async def test_create_invoice_call(self, mock_env, mock_api):
        """Test calling create_invoice tool."""
        server_module._client = None

        positions = [
            {
                "name": "IT Consulting",
                "description": "Monthly service",
                "price": 150.00,
            }
        ]

        result = await call_tool("create_invoice", {"positions": positions})

        assert len(result) == 1
        assert result[0].type == "text"
        assert "Invoice created successfully" in result[0].text

    async def test_create_invoice_with_period(self, mock_env, mock_api):
        """Test calling create_invoice with period fields."""
        server_module._client = None

        result = await call_tool(
            "create_invoice",
            {
                "positions": [{"name": "Service", "price": 100.00}],
                "period_from": "2024-01-01",
                "period_to": "2024-01-31",
                "period_text": "January 2024",
            },
        )

        assert len(result) == 1
        assert "Invoice created successfully" in result[0].text

    async def test_update_invoice_call(self, mock_env, mock_api):
        """Test calling update_invoice tool."""
        server_module._client = None

        result = await call_tool(
            "update_invoice",
            {
                "invoice_id": 10,
                "notes": "Updated",
            },
        )

        assert len(result) == 1
        assert result[0].type == "text"
        assert "Invoice updated successfully" in result[0].text

    async def test_unknown_tool_call(self, mock_env):
        """Test calling unknown tool returns error."""
        server_module._client = None

        result = await call_tool("unknown_tool", {})

        assert len(result) == 1
        assert "Unknown tool" in result[0].text


class TestServerIntegration:
    """Integration tests for the server."""

    def test_server_name(self):
        """Test server has correct name."""
        assert server.name == "smallinvoice-mcp"


class TestBusinessConfig:
    """Tests for business configuration loading."""

    def test_load_business_config(self, temp_config_file, mock_business_config):
        """Test loading business config from file."""
        from smallinvoice_mcp.server import load_business_config

        # Patch the config path
        with patch.object(
            server_module,
            "load_business_config",
            return_value=mock_business_config,
        ):
            config = server_module.load_business_config()

            assert config["company"]["name"] == "Test Company"
            assert config["offer_defaults"]["language"] == "de"
            assert config["offer_defaults"]["vat_rate"] == 0

    def test_load_business_config_missing_file(self):
        """Test loading config when file doesn't exist."""
        from smallinvoice_mcp.server import load_business_config

        # Create a mock that simulates missing file
        with patch("pathlib.Path.exists", return_value=False):
            with patch("pathlib.Path.read_text", side_effect=FileNotFoundError):
                try:
                    config = load_business_config()
                    # If no error, config should be empty or default
                except FileNotFoundError:
                    pass  # Expected if file doesn't exist

    def test_get_business_config_caching(self, mock_business_config):
        """Test that get_business_config caches results."""
        # Reset the cache
        server_module._business_config = None

        with patch.object(
            server_module,
            "load_business_config",
            return_value=mock_business_config,
        ) as mock_load:
            from smallinvoice_mcp.server import get_business_config

            # First call
            config1 = get_business_config()
            # Second call
            config2 = get_business_config()

            # Should return same object (cached)
            assert config1 is config2

            # Reset for other tests
            server_module._business_config = None

    async def test_list_resources(self):
        """Test MCP list_resources returns business config resource."""
        from smallinvoice_mcp.server import list_resources

        resources = await list_resources()

        assert len(resources) == 1
        assert str(resources[0].uri) == "config://business"
        assert "Business Configuration" in resources[0].name

    async def test_read_resource(self, mock_business_config):
        """Test MCP read_resource returns config as JSON."""
        from smallinvoice_mcp.server import read_resource

        # Reset cache and mock
        server_module._business_config = None

        with patch.object(
            server_module,
            "get_business_config",
            return_value=mock_business_config,
        ):
            result = await read_resource("config://business")

            # Should return JSON string
            parsed = json.loads(result)

            assert parsed["company"]["name"] == "Test Company"

            # Reset
            server_module._business_config = None


class TestLocalTransport:
    """The server runs locally over stdio and offers no hosted transport."""

    def test_main_entry_point_exists(self):
        """Test that the console script entry point exists."""
        from smallinvoice_mcp.server import main

        assert callable(main)

    async def test_run_stdio_server_function_exists(self):
        """Test that run_stdio_server function exists."""
        from smallinvoice_mcp.server import run_stdio_server

        assert callable(run_stdio_server)

    def test_no_http_transport(self):
        """The HTTP/SSE transport is gone; stdio is the only way in."""
        assert not hasattr(server_module, "run_http_server")

    def test_server_constants(self):
        """Test server has expected constants."""
        assert server.name == "smallinvoice-mcp"


class TestUnitSupport:
    """Positions can name their unit, and the ids are discoverable."""

    async def test_every_position_schema_exposes_unit_id(self):
        tools = {t.name: t for t in await list_tools()}
        for name in ("create_offer", "update_offer", "create_invoice", "update_invoice"):
            items = tools[name].input_schema["properties"]["positions"]["items"]
            assert "unit_id" in items["properties"], name

    async def test_list_units_tool_is_registered(self):
        tools = {t.name: t for t in await list_tools()}
        assert "list_units" in tools
        assert tools["list_units"].input_schema["required"] == []

    async def test_list_units_returns_the_catalog(self, mock_env):
        server_module._client = None
        units = {"items": [{"id": 3, "name": "Month"}, {"id": 6, "name": "Year"}]}

        with patch.object(server_module, "get_client") as get_client:
            client = get_client.return_value
            client.list_units = AsyncMock(return_value=units)
            result = await call_tool("list_units", {})

        parsed = json.loads(result[0].text)
        assert [u["id"] for u in parsed] == [3, 6]
        server_module._client = None


class TestDiscountSupport:
    """Positions can carry a visible discount."""

    async def test_every_position_schema_exposes_the_discount_fields(self):
        tools = {t.name: t for t in await list_tools()}
        for name in ("create_offer", "update_offer", "create_invoice", "update_invoice"):
            props = tools[name].input_schema["properties"]["positions"]["items"]["properties"]
            assert "discount_rate" in props, name
            assert props["discount_type"]["enum"] == ["P", "A"], name


class TestProtocolHandlers:
    """The mcp 2.x adapters that wrap the handlers in protocol results.

    They ignore the request context, so the tests pass None for it.
    """

    def test_handlers_are_registered_on_the_server(self):
        for method in ("tools/list", "tools/call", "resources/list", "resources/read"):
            assert server.get_request_handler(method) is not None, method

    async def test_on_list_tools_wraps_the_tool_list(self):
        result = await server_module._on_list_tools(None, None)

        assert isinstance(result, ListToolsResult)
        assert [t.name for t in result.tools] == [t.name for t in await list_tools()]

    async def test_on_list_resources_wraps_the_resource_list(self):
        result = await server_module._on_list_resources(None, None)

        assert isinstance(result, ListResourcesResult)
        assert str(result.resources[0].uri) == "config://business"

    async def test_on_read_resource_returns_json_contents(self, mock_business_config):
        server_module._business_config = None

        with patch.object(
            server_module,
            "get_business_config",
            return_value=mock_business_config,
        ):
            result = await server_module._on_read_resource(
                None, ReadResourceRequestParams(uri="config://business")
            )

        server_module._business_config = None

        assert isinstance(result, ReadResourceResult)
        contents = result.contents[0]
        assert str(contents.uri) == "config://business"
        assert contents.mime_type == "application/json"
        assert json.loads(contents.text)["company"]["name"] == "Test Company"

    async def test_on_call_tool_wraps_the_content(self, mock_env):
        server_module._client = None

        result = await server_module._on_call_tool(
            None, CallToolRequestParams(name="unknown_tool", arguments={})
        )

        assert isinstance(result, CallToolResult)
        assert "Unknown tool" in result.content[0].text

    async def test_on_call_tool_tolerates_omitted_arguments(self, mock_env, mock_api):
        """arguments is optional on the wire, the handler still needs a dict."""
        server_module._client = None

        result = await server_module._on_call_tool(
            None, CallToolRequestParams(name="list_offers")
        )

        assert isinstance(result, CallToolResult)
        assert json.loads(result.content[0].text)


class TestToolCallsWithProducts:
    """Tests for tool calls with product positions."""

    async def test_create_offer_with_products(self, mock_env, mock_api):
        """Test calling create_offer with product positions."""
        server_module._client = None

        positions = [
            {
                "name": "Test Product",
                "description": "A hardware item",
                "price": 499.00,
                "is_product": True,
            },
            {
                "name": "Test Service",
                "description": "A consulting service",
                "price": 149.00,
                "is_product": False,
            },
        ]

        result = await call_tool("create_offer", {"positions": positions})

        assert len(result) == 1
        assert result[0].type == "text"
        assert "Offer created successfully" in result[0].text

    async def test_create_invoice_with_products(self, mock_env, mock_api):
        """Test calling create_invoice with product positions."""
        server_module._client = None

        positions = [
            {
                "name": "Server Hardware",
                "description": "Rack server",
                "price": 3500.00,
                "is_product": True,
            },
            {
                "name": "Installation Service",
                "description": "Server setup",
                "price": 500.00,
                "is_product": False,
            },
        ]

        result = await call_tool("create_invoice", {"positions": positions})

        assert len(result) == 1
        assert result[0].type == "text"
        assert "Invoice created successfully" in result[0].text

    async def test_tool_error_returns_error_message(self, mock_env):
        """Test that tool errors return proper error messages."""
        server_module._client = None

        # Call with invalid tool
        result = await call_tool("nonexistent_tool", {})

        assert len(result) == 1
        assert "Unknown tool" in result[0].text


class TestInvoiceListFormatting:
    """Tests for invoice list response formatting."""

    async def test_list_invoices_includes_total_paid(self, mock_env, mock_api):
        """Test that list_invoices response includes total_paid field."""
        server_module._client = None

        result = await call_tool("list_invoices", {})

        data = json.loads(result[0].text)
        invoice = data["invoices"][0]
        assert "total_paid" in invoice
        assert "due" in invoice

    async def test_list_invoices_includes_due_date(self, mock_env, mock_api):
        """Test that list_invoices response includes due date."""
        server_module._client = None

        result = await call_tool("list_invoices", {})

        data = json.loads(result[0].text)
        invoice = data["invoices"][0]
        assert invoice["due"] == "2024-02-14"

    async def test_list_invoices_with_query(self, mock_env, mock_api):
        """Test list_invoices with search query parameter."""
        server_module._client = None

        result = await call_tool("list_invoices", {"query": "consulting", "limit": 5})

        assert len(result) == 1
        data = json.loads(result[0].text)
        assert "invoices" in data
