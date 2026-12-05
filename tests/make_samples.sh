#!/usr/bin/env bash
# Creates one small sample of every file type in $1 (default: /tmp/ferry-samples).
set -euo pipefail
D="${1:-/tmp/ferry-samples}"
rm -rf "$D"; mkdir -p "$D"; cd "$D"

# Images
convert -size 640x420 gradient:'#2271b1-#f0b849' -fill white -pointsize 48 -gravity center -annotate 0 'Ferry' photo.png
convert -size 300x200 xc:none -fill '#d63638' -draw 'circle 150,100 150,20' transparent.png
convert photo.png -quality 88 photo.jpg
convert photo.png photo.webp
convert photo.png photo.tiff
convert photo.png photo.bmp
convert -delay 20 -size 200x120 xc:'#2271b1' xc:'#f0b849' xc:'#00a32a' -loop 0 anim.gif
cat > logo.svg <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><rect width="200" height="200" rx="40" fill="#2271b1"/><circle cx="100" cy="100" r="50" fill="#fff"/></svg>
SVG
ffmpeg -v error -y -i photo.png -c:v libaom-av1 -still-picture 1 -crf 35 photo.avif

# Video and audio
ffmpeg -v error -y -f lavfi -i testsrc2=size=640x360:rate=25 -f lavfi -i sine=frequency=440:sample_rate=44100 -t 3 -c:v libx264 -pix_fmt yuv420p -c:a aac clip.mp4
ffmpeg -v error -y -i clip.mp4 -c:v libvpx-vp9 -b:v 300k -c:a libopus clip.webm
ffmpeg -v error -y -f lavfi -i sine=frequency=330:sample_rate=44100 -t 3 -c:a libmp3lame -q:a 4 tone.mp3
ffmpeg -v error -y -i tone.mp3 tone.wav
ffmpeg -v error -y -i tone.mp3 -c:a flac tone.flac

# Documents
cat > notes.md <<'MD'
# Drina trip

Packing list for **Saturday**:

- wooden lures
- rod and reel

| Day | River |
|-----|-------|
| Sat | Drina |
MD
printf 'Plain text line one.\nLine two.\n' > plain.txt
pandoc notes.md -s -o notes.html --metadata title=Notes
pandoc notes.md -o report.docx
pandoc notes.md -o report.odt
pandoc notes.md -s -o book.epub --metadata title=Book
pandoc notes.md -s -o letter.rtf
soffice --headless --convert-to doc --outdir . report.docx >/dev/null 2>&1 && mv report.doc legacy.doc

# PDF (2 pages)
printf '# Page one\n\nName   Price   Qty\n\nLure   12   3\n\n\\newpage\n\n# Page two\n\nMore text here.\n' > pdfsrc.md
pandoc pdfsrc.md -o pdfsrc.docx
soffice --headless --convert-to pdf --outdir . pdfsrc.docx >/dev/null 2>&1 && mv pdfsrc.pdf doc.pdf
rm pdfsrc.md pdfsrc.docx

# Presentation and spreadsheets
printf 'Item,Price,Qty\nWobbler,12.5,3\nPopper,9,1\n' > prices.csv
printf 'Item\tPrice\nWobbler\t12.5\n' > prices.tsv
soffice --headless --convert-to xlsx --infilter=CSV:44,34,76,1 --outdir . prices.csv >/dev/null 2>&1
soffice --headless --convert-to ods --infilter=CSV:44,34,76,1 --outdir . prices.csv >/dev/null 2>&1
pandoc notes.md -o slides.pptx

# Subtitles
printf '1\n00:00:01,000 --> 00:00:02,500\nHello <i>river</i>\n\n2\n00:00:03,000 --> 00:00:04,000\nSecond line\n' > subs.srt
printf 'WEBVTT\n\n00:01.000 --> 00:02.500\nHello\n' > subs.vtt

# Archives and a folder
mkdir -p bundle/inner && echo one > bundle/a.txt && echo two > bundle/inner/b.txt
(cd bundle && zip -qr ../bundle.zip .)
tar -czf bundle.tar.gz bundle
tar -cf bundle.tar bundle
gzip -kc plain.txt > plain.txt.gz
ls -1 "$D" | wc -l
