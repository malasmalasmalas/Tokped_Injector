#!/usr/bin/env python3
"""Top-level entrypoint delegating to tokopedia_client.cli:main."""

from tokopedia_client.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
