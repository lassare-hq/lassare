"""CLI entry point for Lassare MCP Server.

lassare-mcp serve entry point.

Usage:
    lassare-mcp serve [--host HOST] [--port PORT]
    lassare-mcp --version
    lassare-mcp --help
"""

import argparse
import sys

from . import __version__


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="lassare-mcp",
        description="Lassare MCP Server - Self-hosted MCP server for ask and pause_for_human tools",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"lassare-mcp {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # serve command
    serve_parser = subparsers.add_parser("serve", help="Start the MCP server")
    serve_parser.add_argument(
        "--host",
        default=None,
        help="Host to bind to (default: 0.0.0.0, or MCP_HOST env var)",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to bind to (default: 8080, or MCP_PORT env var)",
    )
    serve_parser.add_argument(
        "--api-key",
        default=None,
        help="Lassare API key (default: LASSARE_API_KEY env var)",
    )
    serve_parser.add_argument(
        "--ws-url",
        default=None,
        help="Gateway WebSocket URL (default: wss://ws.lassare.com)",
    )
    serve_parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default=None,
        help="Log level (default: INFO, or LOG_LEVEL env var)",
    )
    serve_parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload for development",
    )

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    if args.command == "serve":
        serve(args)


def serve(args):
    """Start the MCP server."""
    import uvicorn

    from .config import load_config

    # Build config overrides from CLI args
    overrides = {}
    if args.host:
        overrides["host"] = args.host
    if args.port:
        overrides["port"] = args.port
    if args.api_key:
        overrides["api_key"] = args.api_key
    if args.ws_url:
        overrides["ws_url"] = args.ws_url
    if args.log_level:
        overrides["log_level"] = args.log_level

    try:
        config = load_config(**overrides)
    except ValueError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(1)

    # Import here to allow config validation before app creation
    from .server import create_app

    app = create_app(config)

    uvicorn.run(
        app,
        host=config.host,
        port=config.port,
        reload=args.reload,
        log_level=config.log_level.lower(),
    )


if __name__ == "__main__":
    main()
