<p align="center"><img src="data/icons/io.github.zebicninoslav.Ferry.svg" width="96" alt=""></p>

# Ferry

**Convert, edit and move files on Linux by dropping them on a wheel.** Drag a file to the edge of the screen (or into the Ferry window), and a wheel opens around it with everything you can turn it into. Drop it on the option you want and the result appears next to the original. You don't open an app or dialog, and nothing is uploaded: every conversion runs on your computer.

![Ferry: the Convert, Tools and Actions rings](docs/screenshots.png)

The wheel has three rings:

- **The hub** shows the files you're working on.
- **The inner ring** switches between **Convert**, **Tools** and **Actions**. While dragging, rest on one for a moment to switch to it.
- **The outer ring** lists the options. Drop the file on one, or click it.

## What it does

### Convert (hundreds of combinations)

| From | To |
|---|---|
| **Images:** JPG, PNG, WebP, HEIC, AVIF, TIFF, BMP, GIF, SVG, ICO, camera RAW (DNG, CR2, CR3, NEF, ARW, RAF, ORF, RW2…) | JPG, PNG, WebP, HEIC, AVIF, TIFF, BMP, GIF, ICO, PDF. Animated GIF also goes to MP4 and WebM. |
| **Video:** MP4, MOV, MKV, WebM, AVI, WMV, M4V, FLV, MPEG, TS, 3GP | MP4, MOV, MKV, WebM, AVI, WMV, GIF, and the audio track as MP3, M4A or WAV |
| **Audio:** MP3, M4A, AAC, WAV, FLAC, OGG, Opus, AIFF, WMA | MP3, M4A, WAV, FLAC, OGG, Opus, AIFF, WMA |
| **Documents:** DOCX, DOC, ODT, RTF, Markdown, TXT, HTML, EPUB, Apple Pages | PDF, DOCX, ODT, RTF, Markdown, TXT, HTML, EPUB |
| **PDF** | DOCX, PPTX, XLSX, JPG, PNG, SVG, TXT, Markdown, EPUB, HTML |
| **Presentations:** PPTX, PPT, ODP, Keynote | PDF, PPTX, ODP, and every slide as JPG or PNG |
| **Spreadsheets:** XLSX, XLS, ODS, CSV, TSV, Numbers | XLSX, ODS, CSV, TSV, PDF |
| **Subtitles:** SRT, VTT | SRT, VTT, TXT |
| **Archives:** ZIP, TAR, TAR.GZ, BZ2, XZ, 7Z, RAR | Extract, ZIP, TAR.GZ, TAR. Folders can be packed too. |

Several files at once: the wheel shows the formats all of them can become.

### Tools

| Tool | Works on |
|---|---|
| Compress | images, video, audio, PDF. A result that isn't smaller is thrown away. |
| Merge | PDFs and images into one PDF, videos into one MP4, audio into one MP3 |
| Resize to 1920 px or 50% | images |
| Rotate left / right | images, video, PDF |
| Split pages, pages to PNG | PDF |
| Remove metadata (camera, location, author…) | images, video, audio, PDF |
| Read text (OCR, English and Serbian) | images, scanned PDFs |

### Actions

Copy to…, Move to…, Copy path, open a Terminal in the folder, Show in folder, and Send to phone (KDE Connect).

## Install (Pop!_OS, Ubuntu, Debian)

```bash
git clone https://github.com/zebicninoslav/ferry
cd ferry
./install.sh
```

The installer copies Ferry into your home folder, adds it to the app menu and to **Open With** in Files, and offers to install the programs it uses: ffmpeg, ImageMagick, LibreOffice, pandoc, poppler, qpdf, Tesseract and a few small helpers. Each format needs only its own tools. If one is missing, the wheel shows that option greyed out with what to install.

You can also run it without installing: `./bin/ferry`. To remove it: `./install.sh --remove`.

### The edge dock

The thin strip at the side of the screen uses [gtk4-layer-shell](https://github.com/wmww/gtk4-layer-shell). It works on COSMIC, KDE Plasma, Sway and Hyprland. GNOME doesn't support it, so on GNOME you use the window, Open With and the command line instead.

- Ubuntu 24.10 and newer package gtk4-layer-shell, and `install.sh` installs it for you.
- On Pop!_OS and Ubuntu 24.04, run `scripts/build-layer-shell.sh` once.

<img src="docs/preferences.png" width="300" align="right" alt="Ferry preferences">

Then turn the dock on in **Preferences → Edge dock**, and turn on **Start at login** if you want it always there.

### Why a dock and not "hold Shift while dragging"?

On Wayland, apps can't watch the keyboard or the pointer while you drag a file out of another app, which is good for security. The dock gives you the same flow: start dragging, move to the edge, and drop on the option.

## Command line

```bash
ferry list photo.heic                 # what can it become?
ferry convert *.heic --to JPG         # next to the originals
ferry convert talk.mp4 --to "MP3 audio" --out ~/Music
```

## Keyboard

| Key | Action |
|---|---|
| Ctrl+O | choose files |
| ← → | move around the wheel |
| Enter | run the selected option |
| Tab | Convert → Tools → Actions |
| Esc | clear the files |

## How it's built

Python with GTK 4 and libadwaita. The wheel is a custom widget drawn with Cairo, and the dock is two layer-shell surfaces. The conversions call proven tools (ffmpeg, ImageMagick, LibreOffice in headless mode, pandoc, poppler, qpdf, Tesseract) through one runner, which handles progress, cancelling and errors.

```
ferry/
  convert.py     every conversion: file types, the tool that does it, what it needs
  tools.py       compress, merge, resize, rotate, split, metadata, OCR
  actions.py     copy, move, path, terminal, show in folder, send to phone
  runner.py      running programs: timeouts, cancel, progress, safe file names
  tasks.py       background queue (a few tasks at a time)
  geometry.py    the wheel's shape and hit testing (no GTK, unit tested)
  wheel.py       the wheel widget: drawing, drag and drop, mode switching
  window.py      main window and task list
  dock.py        the edge dock (gtk4-layer-shell)
  app.py         application, notifications, preferences, about
tests/           sample files, every conversion and tool, the app under a virtual display
```

Tests run on every push on Ubuntu 24.04, the same base as Pop!_OS 24.04:

- every conversion and tool on real sample files, with each result's file type checked;
- unit tests for the wheel geometry, the task queue, safe archive extraction and the settings;
- the real app started under a virtual display, which converts a file, merges PDFs, uses the clipboard and saves screenshots.

## License

GPL-3.0-or-later
