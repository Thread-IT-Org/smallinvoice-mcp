"""Tests for the MCP server."""

import json

import pytest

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
        assert len(tools) == 4

    async def test_list_offers_tool_schema(self):
        """Test list_offers tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "list_offers")

        assert tool.inputSchema["type"] == "object"
        assert "query" in tool.inputSchema["properties"]
        assert "limit" in tool.inputSchema["properties"]
        assert tool.inputSchema["required"] == []

    async def test_get_offer_tool_schema(self):
        """Test get_offer tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "get_offer")

        assert tool.inputSchema["type"] == "object"
        assert "offer_id" in tool.inputSchema["properties"]
        assert "offer_id" in tool.inputSchema["required"]

    async def test_create_offer_tool_schema(self):
        """Test create_offer tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "create_offer")

        assert tool.inputSchema["type"] == "object"
        assert "positions" in tool.inputSchema["properties"]
        assert "currency" in tool.inputSchema["properties"]
        assert "positions" in tool.inputSchema["required"]

    async def test_update_offer_tool_schema(self):
        """Test update_offer tool has correct schema."""
        tools = await list_tools()
        tool = next(t for t in tools if t.name == "update_offer")

        assert tool.inputSchema["type"] == "object"
        assert "offer_id" in tool.inputSchema["properties"]
        assert "positions" in tool.inputSchema["properties"]
        assert "offer_id" in tool.inputSchema["required"]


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
