"""Starts the real app under a virtual display, drives the window and checks the results.

Runs in CI on Ubuntu 24.04 (the base of Pop!_OS 24.04):
    xvfb-run -a python3 tests/test_ui.py /tmp/ferry-samples
Saves screenshots of the window to tests/screenshots/.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault('GDK_BACKEND', 'x11')
os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp()

import gi  # noqa: E402

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import GLib, Gtk  # noqa: E402

from ferry import geometry  # noqa: E402
from ferry.app import FerryApp  # noqa: E402

SAMPLES = Path(sys.argv[1] if len(sys.argv) > 1 else '/tmp/ferry-samples')
SHOTS = Path(__file__).resolve().parent / 'screenshots'
SHOTS.mkdir(exist_ok=True)
WORK = Path(tempfile.mkdtemp())
for name in ('photo.png', 'photo.jpg', 'doc.pdf', 'tone.mp3'):
    shutil.copy(SAMPLES / name, WORK / name)

fails = []


def ok(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg, flush=True)
    if not cond:
        fails.append(msg)


def spin(seconds=0.3, until=None):
    ctx = GLib.MainContext.default()
    end = time.time() + seconds
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        if until and until():
            return True
        time.sleep(0.02)
    return until() if until else True


def shot(name):
    spin(0.4)
    subprocess.run(['import', '-window', 'root', str(SHOTS / f'{name}.png')], check=False)


def scenario(app):
    win = app.show_window()
    spin(1)
    ok(win.is_visible(), 'window opens')
    ok(win.wheel.get_width() > 300, f'wheel is drawn ({win.wheel.get_width()} px)')
    shot('1-empty')

    win.set_files([str(WORK / 'photo.png')])
    spin(0.3)
    labels = [i['label'] for i in win.board.items()]
    ok('JPG' in labels and 'WEBP' in labels and 'PNG' not in labels, 'convert ring for a PNG: ' + ', '.join(labels))
    ok(win.wheel.hub_title == 'photo.png', 'hub shows the file name')
    shot('2-convert')

    # Draw the wheel straight into an image too: checks the drawing code on its own.
    import cairo
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 380, 380)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    win.wheel._draw(win.wheel, cr, 380, 380)
    surface.write_to_png(str(SHOTS / 'wheel.png'))
    data = surface.get_data()
    dark = sum(1 for i in range(0, len(data), 4) if data[i] < 200)
    ok(dark > 2000, f'wheel drawing has content ({dark} dark pixels)')

    # Click the JPG slice like a user would: through the wheel's own signal.
    index = labels.index('JPG')
    win.wheel.emit('chosen', 'item', index, [])
    done = spin(30, lambda: (WORK / 'photo (2).jpg').exists() or any(r.task.state in ('done', 'failed') for r in win.rows.values()))
    row = next(iter(win.rows.values()), None)
    ok(done and row and row.task.state == 'done', 'conversion task finishes: ' + (row.task.error if row and row.task.error else 'ok'))
    ok((WORK / 'photo (2).jpg').exists(), 'result saved next to the original with a new name')
    shot('3-task')

    win.wheel.set_mode('tools')
    spin(0.3)
    tools = [i['label'] for i in win.board.items()]
    ok('Compress' in tools and 'Rotate right' in tools, 'tools ring: ' + ', '.join(tools))
    shot('4-tools')

    win.wheel.set_mode('actions')
    spin(0.3)
    acts = [i['label'] for i in win.board.items()]
    ok('Copy path' in acts and 'Move to…' in acts, 'actions ring: ' + ', '.join(acts))
    win.wheel.emit('chosen', 'item', acts.index('Copy path'), [])
    spin(0.5)
    clip = {}
    win.get_clipboard().read_text_async(None, lambda c, r: clip.setdefault('t', c.read_text_finish(r)))
    spin(2, lambda: 't' in clip)
    ok(clip.get('t') == str((WORK / 'photo.png').resolve()), 'copy path puts the path on the clipboard')
    shot('5-actions')

    # Several files with nothing in common.
    win.wheel.set_mode('convert')
    win.set_files([str(WORK / 'photo.png'), str(WORK / 'tone.mp3')])
    spin(0.3)
    ok(win.board.items() == [] and 'in common' in win.hint.get_label(), 'mixed files explain why there is nothing to convert')

    # Merge two PDFs from the tools ring.
    win.set_files([str(WORK / 'doc.pdf'), str(WORK / 'doc.pdf')])
    win.wheel.set_mode('tools')
    spin(0.3)
    tools = [i['label'] for i in win.board.items()]
    win.wheel.emit('chosen', 'item', tools.index('Merge'), [])
    ok(spin(30, lambda: (WORK / 'doc (merged).pdf').exists()), 'merge creates one PDF')

    # Keyboard: arrows select, Escape clears.
    win.wheel.move_selection(1)
    ok(win.wheel.selected == 0, 'arrow key selects the first option')
    win.set_files([])
    ok(win.board.files == [] and win.wheel.hub_title == 'Drop files', 'Escape-style clear empties the wheel')

    # Preferences open without errors.
    app.show_preferences()
    spin(0.8)
    shot('6-preferences')

    ok(geometry.MODES == ('convert', 'tools', 'actions'), 'three modes')
    app.quit()


def main():
    app = FerryApp()
    app.connect('activate', lambda a: GLib.idle_add(lambda: (scenario(a), False)[1]))
    app.run([sys.argv[0]])
    print('\nALL PASSED' if not fails else f'\n{len(fails)} FAILED')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
