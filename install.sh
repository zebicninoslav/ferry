#!/usr/bin/env bash
# Installs Ferry for the current user (no root needed for Ferry itself).
#   ./install.sh            install, and offer to install the programs Ferry uses
#   ./install.sh --remove   uninstall
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP_ID=io.github.zebicninoslav.Ferry
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN="$HOME/.local/bin"

if [ "${1:-}" = "--remove" ]; then
	rm -rf "$DATA/ferry" "$BIN/ferry" "$DATA/applications/$APP_ID.desktop" \
		"$DATA/icons/hicolor/scalable/apps/$APP_ID.svg" "$DATA/icons/hicolor/symbolic/apps/$APP_ID-symbolic.svg" \
		"$DATA"/icons/hicolor/*x*/apps/"$APP_ID.png" \
		"${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$APP_ID.desktop"
	update-desktop-database "$DATA/applications" 2>/dev/null || true
	echo "Ferry removed. Your settings stay in ~/.config/ferry."
	exit 0
fi

# Programs Ferry calls. The UI needs the first line; each of the others adds a group of formats.
PACKAGES=(
	python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1
	ffmpeg imagemagick librsvg2-bin libheif-examples libavif-bin libraw-bin
	pandoc poppler-utils qpdf libimage-exiftool-perl
	libreoffice-writer libreoffice-calc libreoffice-impress libreoffice-draw
	tesseract-ocr tesseract-ocr-srp tesseract-ocr-srp-latn
	libarchive-tools 7zip
)
if command -v apt-get >/dev/null; then
	missing=()
	for p in "${PACKAGES[@]}"; do
		dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p")
	done
	if [ ${#missing[@]} -gt 0 ]; then
		echo "Ferry uses these programs, which are not installed yet:"
		echo "  ${missing[*]}"
		read -r -p "Install them now with apt? [Y/n] " answer || answer=n
		if [ "${answer:-y}" != "n" ] && [ "${answer:-y}" != "N" ]; then
			sudo apt-get install -y "${missing[@]}" || echo "Some packages could not be installed; Ferry will show which formats need them."
		fi
	fi
	# The edge dock: packaged in Ubuntu 24.10 and newer. On 24.04 see scripts/build-layer-shell.sh.
	if ! dpkg -s gir1.2-gtk4layershell-1.0 >/dev/null 2>&1 && [ ! -e "$HOME/.local/lib/x86_64-linux-gnu/libgtk4-layer-shell.so.0" ]; then
		[ -t 0 ] && sudo apt-get install -y gir1.2-gtk4layershell-1.0 libgtk4-layer-shell0 2>/dev/null \
			|| echo "Note: gtk4-layer-shell is not in your apt sources, so the edge dock is off. Run scripts/build-layer-shell.sh to add it."
	fi
fi

mkdir -p "$DATA/ferry" "$BIN" "$DATA/applications" "$DATA/icons/hicolor/scalable/apps" "$DATA/icons/hicolor/symbolic/apps"
rm -rf "$DATA/ferry/ferry"
cp -r "$HERE/ferry" "$DATA/ferry/"
find "$DATA/ferry" -name '__pycache__' -prune -exec rm -rf {} +
install -m 755 "$HERE/bin/ferry" "$BIN/ferry"
# Full icon path in the menu entry, so it shows even before the icon cache refreshes.
sed -e "s|^Exec=ferry|Exec=$BIN/ferry|" -e "s|^Icon=$APP_ID\$|Icon=$DATA/icons/hicolor/256x256/apps/$APP_ID.png|" \
	"$HERE/data/$APP_ID.desktop" > "$DATA/applications/$APP_ID.desktop"
cp "$HERE/data/icons/$APP_ID.svg" "$DATA/icons/hicolor/scalable/apps/"
cp "$HERE/data/icons/$APP_ID-symbolic.svg" "$DATA/icons/hicolor/symbolic/apps/"
# PNG sizes too: some launchers (COSMIC's app library among them) look for those first.
for size in 32 48 64 128 256 512; do
	mkdir -p "$DATA/icons/hicolor/${size}x${size}/apps"
	cp "$HERE/data/icons/png/$size/$APP_ID.png" "$DATA/icons/hicolor/${size}x${size}/apps/"
done
# Without index.theme in the user's hicolor folder, some icon lookups skip that folder entirely.
[ -f "$DATA/icons/hicolor/index.theme" ] || cp /usr/share/icons/hicolor/index.theme "$DATA/icons/hicolor/" 2>/dev/null || true
update-desktop-database "$DATA/applications" 2>/dev/null || true
gtk-update-icon-cache -q -t "$DATA/icons/hicolor" 2>/dev/null || true

echo
echo "Ferry is installed. Open it from the app menu, run 'ferry', or right-click a file → Open With → Ferry."
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Add $BIN to your PATH to run 'ferry' from a terminal." ;; esac
