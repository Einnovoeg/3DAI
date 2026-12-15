#!/bin/bash
# Double-click to open 3DAI as a desktop app on macOS.
cd "$(dirname "$0")" || exit 1
if [ ! -x app/env/bin/python ]; then
  echo "3DAI is not installed yet."
  echo "Install it with Pinokio, or run:"
  echo "  cd app && python3 -m venv env && env/bin/pip install -r requirements.txt"
  read -r -p "Press Return to close."
  exit 1
fi
exec app/env/bin/python app/desktop.py
