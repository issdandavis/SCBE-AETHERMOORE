#!/usr/bin/env python3
"""Convenience entry point for verified endpoint promotion."""

from __future__ import annotations

import sys

from control import main

if __name__ == "__main__":
    raise SystemExit(main(["deploy", *sys.argv[1:]]))
