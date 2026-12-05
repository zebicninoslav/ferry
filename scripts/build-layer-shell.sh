#!/usr/bin/env bash
# Builds gtk4-layer-shell into ~/.local, for systems that don't package it (Ubuntu / Pop!_OS 24.04).
# Ferry's launcher finds it there and the edge dock turns on.
set -euo pipefail
VERSION=v1.0.4
sudo apt-get install -y git meson ninja-build gcc libgtk-4-dev libwayland-dev wayland-protocols gobject-introspection libgirepository1.0-dev
SRC="$(mktemp -d)"
git clone --depth 1 --branch "$VERSION" https://github.com/wmww/gtk4-layer-shell "$SRC"
cd "$SRC"
meson setup build --prefix="$HOME/.local" -Dexamples=false -Ddocs=false -Dtests=false -Dvapi=false -Dintrospection=true
ninja -C build
ninja -C build install
rm -rf "$SRC"
echo "gtk4-layer-shell is installed in ~/.local. Restart Ferry to get the edge dock."
