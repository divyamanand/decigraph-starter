"""Entry point of ``decigraph-mcp``: one clear line when the optional MCP extra is not installed."""
from __future__ import annotations

import sys

INSTALL_HELP = ('decigraph-mcp needs the optional package fastmcp. Install it with: '
                'pipx install "decigraph-core[mcp] @ git+https://github.com/Hemlata009/decigraph-starter" '
                '(or: pip install "decigraph-core[mcp]")')


def main(argv: list[str] | None = None) -> int:
    try:
        from decigraph import mcp_server
    except ImportError as error:
        if (error.name or "").split(".")[0] not in ("fastmcp", "pydantic", "mcp"):
            raise
        print(INSTALL_HELP, file=sys.stderr)
        return 1
    mcp_server.main(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
