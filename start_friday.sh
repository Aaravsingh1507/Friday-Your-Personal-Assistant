#!/bin/sh
# Starts Friday in the background, or calls her if she is already running. "check" tries every part of her.
cd "${FRIDAY_HOME:-$HOME/.friday}/app" 2>/dev/null && [ -x .venv/bin/python ] || { echo "Run this first: python3 setup_friday.py"; exit 1; }
[ $# -gt 0 ] && exec .venv/bin/python -m friday "$@"
nohup .venv/bin/python friday_background.pyw >/dev/null 2>&1 &
