#!/bin/sh
# Run from a checkout or use --github with a standalone copy.
set -eu
if [ "$(id -u)" = 0 ]; then
    echo 'Run as your desktop user without sudo.' >&2
    exit 1
fi
if [ ! -x /usr/bin/python ]; then
    echo 'Install Python at /usr/bin/python before running this installer.' >&2
    exit 1
fi
if [ "$#" -eq 1 ] && [ "$1" = --github ]; then
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    git clone --depth 1 --branch main https://github.com/OleksandrVolsky/Caelestia-Shell-App-Launcher.git "$tmp/launcher"
    sh "$tmp/launcher/install.sh"
    exit 0
fi
if [ "$#" -ne 0 ]; then
    echo 'Usage: sh install.sh [--github]' >&2
    exit 2
fi
cd "$(dirname -- "$0")"
if [ ! -f src/install.py ]; then
    echo 'Run from a full checkout or use sh install.sh --github.' >&2
    exit 1
fi
exec /usr/bin/python -B src/install.py
