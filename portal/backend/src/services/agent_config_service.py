"""
Agent Configuration Service

Provides agent type enum and metadata for the MCP setup page.
Supported agents: Claude Code, Cursor, Gemini CLI, Other MCP clients.
"""

import os
from enum import Enum


class AgentType(str, Enum):
    """Supported AI coding agents."""

    CLAUDE_CODE = "claude-code"
    CURSOR = "cursor"
    COPILOT = "copilot"
    GEMINI = "gemini"
    OTHER = "other"


# Agent display names and icons (for frontend)
AGENT_INFO = {
    AgentType.CLAUDE_CODE: {"name": "Claude Code", "icon": "code"},
    AgentType.CURSOR: {"name": "Cursor", "icon": "cursor"},
    AgentType.COPILOT: {"name": "Copilot", "icon": "copilot"},
    AgentType.GEMINI: {"name": "Gemini CLI", "icon": "google"},
    AgentType.OTHER: {"name": "Other MCP Client", "icon": "settings"},
}


def get_mcp_url(uses_cloudflare: bool = True) -> str:
    """Get MCP URL based on plan."""
    # Cloudflare MCP deprecated - all plans use Lambda MCP at mcp.lassare.com
    return os.getenv("MCP_URL", "https://mcp.lassare.com")


def get_supported_agents() -> list[dict]:
    """Get list of supported agents with display info."""
    return [
        {
            "id": agent.value,
            "name": AGENT_INFO[agent]["name"],
            "icon": AGENT_INFO[agent]["icon"],
        }
        for agent in AgentType
    ]
