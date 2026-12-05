"""The edge dock: a thin strip at the side of the screen that opens into the wheel when a file is dragged onto it.

It uses gtk4-layer-shell, which works on Wayland desktops that support the layer-shell
protocol (COSMIC, KDE Plasma, Sway, Hyprland…). GNOME does not, so there the main window
is used instead. The library must be loaded before GTK, which the `ferry` launcher does
with LD_PRELOAD.
"""
import os

import gi

gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .wheel import Wheel  # noqa: E402

try:
    gi.require_version('Gtk4LayerShell', '1.0')
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

WHEEL_SIZE = 360
HIDE_DELAY_MS = 450


def layer_shell_ok():
    """True when the dock can work: the library is there, was preloaded and the compositor supports it."""
    if LayerShell is None or os.environ.get('WAYLAND_DISPLAY') is None:
        return False
    if 'gtk4-layer-shell' not in os.environ.get('LD_PRELOAD', ''):
        return False
    supported = getattr(LayerShell, 'is_supported', None)
    return bool(supported()) if supported else True


def _layer_window(app, anchor_side, namespace):
    win = Gtk.Window(application=app, decorated=False, resizable=False)
    win.add_css_class('ferry-dock')
    LayerShell.init_for_window(win)
    LayerShell.set_namespace(win, namespace)
    LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
    LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
    edge = LayerShell.Edge.LEFT if anchor_side == 'left' else LayerShell.Edge.RIGHT
    LayerShell.set_anchor(win, edge, True)
    LayerShell.set_exclusive_zone(win, -1)   # float over windows, don't push them aside
    return win


class Dock:
    def __init__(self, app):
        from .window import Board  # here to avoid an import cycle
        self.app = app
        self.side = app.settings.get('dock_side', 'right')
        self.board = Board()
        self._hide_timer = None

        # The strip: always there, small.
        self.strip_win = _layer_window(app, self.side, 'ferry-strip')
        strip = Gtk.Box(valign=Gtk.Align.CENTER)
        strip.add_css_class('ferry-strip')
        if self.side == 'left':
            strip.add_css_class('left')
        strip.set_tooltip_text('Ferry: drag files here')
        self.strip = strip
        self.strip_win.set_child(strip)

        enter = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        enter.set_preload(True)
        enter.connect('enter', self._strip_enter)
        enter.connect('leave', lambda t: strip.remove_css_class('dragging'))
        enter.connect('drop', self._strip_drop)
        strip.add_controller(enter)
        click = Gtk.GestureClick()
        click.connect('released', lambda *a: app.show_window())
        strip.add_controller(click)

        # The wheel: shown while something is dragged over the dock.
        self.wheel_win = _layer_window(app, self.side, 'ferry-wheel')
        card = Gtk.Box()
        card.add_css_class('ferry-wheel-card')
        self.wheel = Wheel(WHEEL_SIZE)
        card.append(self.wheel)
        self.wheel_win.set_child(card)
        self.wheel.connect('hovering', self._wheel_hovering)
        self.wheel.connect('chosen', self._wheel_chosen)
        self.wheel.connect('mode-changed', lambda w, m: (self.board.set_mode(m), self._refresh()))

    def show(self):
        self.strip_win.present()

    def destroy(self):
        self.strip_win.destroy()
        self.wheel_win.destroy()

    # ------------------------------------------------------------------ drag flow

    def _strip_enter(self, target, x, y):
        self.strip.add_css_class('dragging')
        self._cancel_hide()
        self.board.set_files([])
        self.wheel.set_mode('convert')
        self._refresh()
        self.wheel_win.present()
        return Gdk.DragAction.COPY

    def _strip_drop(self, target, value, x, y):
        # Dropped on the strip itself before the wheel opened: open the window with the files.
        paths = [f.get_path() for f in value.get_files() if f.get_path()]
        self.strip.remove_css_class('dragging')
        if paths:
            self.app.show_window().set_files(paths)
        self._schedule_hide()
        return bool(paths)

    def _wheel_hovering(self, wheel, paths):
        if paths:
            self._cancel_hide()
            self.board.mode = self.wheel.mode
            self.board.set_files(paths)
            self._refresh()
        else:
            self._schedule_hide()

    def _wheel_chosen(self, wheel, kind, index, paths):
        if paths:
            self.board.mode = self.wheel.mode
            self.board.set_files(paths)
        if kind == 'hub':
            if self.board.files:
                self.app.show_window().set_files(self.board.files)
            self._hide_now()
            return
        items = self.board.items()
        if 0 <= index < len(items):
            item = items[index]
            if item.get('more'):
                self.board.next_page()
                self._refresh()
                return
            parent = self.app.window or self.strip_win
            self.app.run_choice(parent, self.board.mode, item['choice'], list(self.board.files))
        self._hide_now()

    def _refresh(self):
        title, sub = self.board.hub()
        if not self.board.files:
            title, sub = 'Ferry', 'drop on an option'
        self.wheel.set_items(self.board.items(), title, sub)

    def _schedule_hide(self):
        self._cancel_hide()
        self._hide_timer = GLib.timeout_add(HIDE_DELAY_MS, self._hide_now)

    def _cancel_hide(self):
        if self._hide_timer:
            GLib.source_remove(self._hide_timer)
            self._hide_timer = None

    def _hide_now(self):
        self._hide_timer = None
        self.wheel_win.set_visible(False)
        self.strip.remove_css_class('dragging')
        return GLib.SOURCE_REMOVE
