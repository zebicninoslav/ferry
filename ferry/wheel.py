"""The wheel: a hub for the files, a ring of modes and a ring of choices.

Drop files on a choice to run it straight away, or drop them on the hub and then click.
Hovering a mode for a moment while dragging switches to it, so the whole thing works
with the mouse button still held down.
"""
import math

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gdk, GLib, GObject, Gtk, Pango, PangoCairo  # noqa: E402

from . import geometry  # noqa: E402

MODE_DWELL_MS = 280


def _rgba(spec):
    c = Gdk.RGBA()
    c.parse(spec)
    return c


class Wheel(Gtk.DrawingArea):
    __gtype_name__ = 'FerryWheel'
    __gsignals__ = {
        # kind ('item' or 'hub'), index, list of paths (empty when clicked instead of dropped)
        'chosen': (GObject.SignalFlags.RUN_FIRST, None, (str, int, object)),
        'mode-changed': (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        # paths being dragged over the wheel (None when the drag leaves)
        'hovering': (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, size=380):
        super().__init__()
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_focusable(True)
        self.set_draw_func(self._draw)
        self.mode = 'convert'
        self.items = []            # [{'label', 'sub', 'enabled'}]
        self.hub_title = 'Drop files'
        self.hub_sub = ''
        self.hover = (None, None)  # ('item'|'mode'|'hub', index)
        self.selected = None       # keyboard selection in the outer ring
        self.dragging = False
        self._dwell = None
        self._dwell_target = None

        click = Gtk.GestureClick()
        click.connect('released', self._on_click)
        self.add_controller(click)

        motion = Gtk.EventControllerMotion()
        motion.connect('motion', lambda c, x, y: self._set_hover(x, y))
        motion.connect('leave', lambda c: self._set_hover(None, None))
        self.add_controller(motion)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.set_preload(True)
        drop.connect('enter', self._on_drag_enter)
        drop.connect('motion', self._on_drag_motion)
        drop.connect('leave', self._on_drag_leave)
        drop.connect('drop', self._on_drop)
        drop.connect('notify::value', self._on_drag_value)
        self.add_controller(drop)

    # ------------------------------------------------------------------ state

    def set_items(self, items, hub_title=None, hub_sub=None):
        self.items = items
        if hub_title is not None:
            self.hub_title = hub_title
        if hub_sub is not None:
            self.hub_sub = hub_sub
        if self.selected is not None and self.selected >= len(items):
            self.selected = None
        self.queue_draw()

    def set_mode(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.selected = None
            self.emit('mode-changed', mode)
            self.queue_draw()

    def _rings(self):
        w, h = self.get_width(), self.get_height()
        return geometry.Rings.for_size(min(w, h)), w / 2, h / 2

    def _hit(self, x, y):
        rings, cx, cy = self._rings()
        return geometry.hit(rings, cx, cy, x, y, len(geometry.MODES), len(self.items))

    def _set_hover(self, x, y):
        hover = (None, None) if x is None else self._hit(x, y)
        if hover != self.hover:
            self.hover = hover
            self.queue_draw()
        # Resting on a mode switches to it; needed while dragging, when there is no click.
        if hover[0] == 'mode':
            target = geometry.MODES[hover[1]]
            if target != self.mode and target != self._dwell_target:
                self._cancel_dwell()
                self._dwell_target = target
                self._dwell = GLib.timeout_add(MODE_DWELL_MS, self._dwell_done)
        else:
            self._cancel_dwell()

    def _cancel_dwell(self):
        if self._dwell:
            GLib.source_remove(self._dwell)
        self._dwell = None
        self._dwell_target = None

    def _dwell_done(self):
        if self._dwell_target:
            self.set_mode(self._dwell_target)
        self._dwell = None
        self._dwell_target = None
        return GLib.SOURCE_REMOVE

    # ------------------------------------------------------------------ input

    def _on_click(self, gesture, n, x, y):
        self.grab_focus()
        kind, index = self._hit(x, y)
        if kind == 'mode':
            self.set_mode(geometry.MODES[index])
        elif kind == 'item' and self.items[index].get('enabled', True):
            self.emit('chosen', 'item', index, [])
        elif kind == 'hub':
            self.emit('chosen', 'hub', -1, [])

    def _on_drag_enter(self, target, x, y):
        self.dragging = True
        self._set_hover(x, y)
        self._on_drag_value(target, None)
        return Gdk.DragAction.COPY

    def _on_drag_value(self, target, _pspec):
        value = target.get_value()
        if value is not None and self.dragging:
            paths = [f.get_path() for f in value.get_files() if f.get_path()]
            if paths:
                self.emit('hovering', paths)

    def _on_drag_motion(self, target, x, y):
        self._set_hover(x, y)
        kind, index = self.hover
        if kind == 'item' and not self.items[index].get('enabled', True):
            return 0
        return Gdk.DragAction.COPY

    def _on_drag_leave(self, target):
        self.dragging = False
        self._set_hover(None, None)
        self.emit('hovering', None)

    def _on_drop(self, target, value, x, y):
        self.dragging = False
        paths = [f.get_path() for f in value.get_files() if f.get_path()]
        if not paths:
            return False
        kind, index = self._hit(x, y)
        self._cancel_dwell()
        if kind == 'item' and self.items[index].get('enabled', True):
            self.emit('chosen', 'item', index, paths)
        else:
            # Dropped on the hub, a mode or a disabled slice: keep the files and wait for a click.
            self.emit('chosen', 'hub', -1, paths)
        self.hover = (None, None)
        self.queue_draw()
        return True

    def move_selection(self, direction):
        self.selected = geometry.next_index(self.selected, len(self.items), direction)
        while self.selected is not None and not self.items[self.selected].get('enabled', True):
            nxt = geometry.next_index(self.selected, len(self.items), direction)
            if nxt == self.selected:
                break
            self.selected = nxt
        self.queue_draw()

    def activate_selection(self):
        if self.selected is not None and self.items[self.selected].get('enabled', True):
            self.emit('chosen', 'item', self.selected, [])

    # ------------------------------------------------------------------ drawing

    def _colors(self):
        dark = False
        try:
            from gi.repository import Adw
            dark = Adw.StyleManager.get_default().get_dark()
        except Exception:
            pass
        if dark:
            return {
                'slice': (1, 1, 1, 0.08), 'slice_hi': (0.33, 0.62, 0.95, 1), 'mode': (1, 1, 1, 0.05),
                'mode_on': (0.33, 0.62, 0.95, 0.35), 'hub': (1, 1, 1, 0.10), 'text': (1, 1, 1, 0.92),
                'text_dim': (1, 1, 1, 0.38), 'text_hi': (1, 1, 1, 1), 'ring': (0.33, 0.62, 0.95, 0.9),
            }
        return {
            'slice': (0, 0, 0, 0.05), 'slice_hi': (0.11, 0.44, 0.85, 1), 'mode': (0, 0, 0, 0.035),
            'mode_on': (0.11, 0.44, 0.85, 0.16), 'hub': (1, 1, 1, 1), 'text': (0.12, 0.13, 0.15, 1),
            'text_dim': (0.12, 0.13, 0.15, 0.35), 'text_hi': (1, 1, 1, 1), 'ring': (0.11, 0.44, 0.85, 0.85),
        }

    @staticmethod
    def _sector(cr, cx, cy, r1, r2, a1, a2, gap):
        g2 = gap / (2 * r2)
        g1 = gap / (2 * r1)
        cr.new_path()
        cr.arc(cx, cy, r2, a1 + g2, a2 - g2)
        cr.arc_negative(cx, cy, r1, a2 - g1, a1 + g1)
        cr.close_path()

    def _text(self, cr, x, y, text, size, color, bold=False, max_width=None):
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription.from_string(f'{"Sans Bold" if bold else "Sans"} {size}')
        layout.set_font_description(font)
        layout.set_alignment(Pango.Alignment.CENTER)
        if max_width:
            # Up to two lines, then "…": "Read text (OCR)" fits a slice better on two lines than cut short.
            layout.set_width(int(max_width * Pango.SCALE))
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_height(-2)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_text(text, -1)
        w, h = layout.get_pixel_size()
        cr.set_source_rgba(*color)
        cr.move_to(x - (max_width or w) / 2 if max_width else x - w / 2, y - h / 2)
        PangoCairo.show_layout(cr, layout)
        return h

    def _draw(self, area, cr, width, height):
        rings, cx, cy = self._rings()
        col = self._colors()
        size = min(width, height)
        label_size = max(8, round(size / 38))

        # Outer ring: the choices of the current mode.
        n = len(self.items)
        if n:
            for i, (a1, a2) in enumerate(geometry.slices(n)):
                item = self.items[i]
                on = (self.hover == ('item', i) or self.selected == i) and item.get('enabled', True)
                self._sector(cr, cx, cy, rings.inner + 6, rings.outer, a1, a2, rings.gap * 2)
                cr.set_source_rgba(*(col['slice_hi'] if on else col['slice']))
                cr.fill()
                lx, ly = geometry.label_point(cx, cy, rings.inner + 6, rings.outer, a1, a2)
                arc_width = (a2 - a1) * (rings.inner + rings.outer) / 2
                width_limit = min(arc_width - 6, rings.outer - rings.inner - 10)
                color = col['text_hi'] if on else (col['text'] if item.get('enabled', True) else col['text_dim'])
                h = self._text(cr, lx, ly - (6 if item.get('sub') else 0), item['label'], label_size, color, bold=True, max_width=max(30, width_limit))
                if item.get('sub'):
                    self._text(cr, lx, ly + h / 2 + 2, item['sub'], max(7, label_size - 3), color, max_width=max(30, width_limit))
        else:
            self._sector(cr, cx, cy, rings.inner + 6, rings.outer, 0, 2 * math.pi - 0.0001, 0)
            cr.set_source_rgba(*col['slice'])
            cr.fill()

        # Inner ring: the three modes.
        for i, (a1, a2) in enumerate(geometry.slices(len(geometry.MODES))):
            mode = geometry.MODES[i]
            active = mode == self.mode
            hovered = self.hover == ('mode', i)
            self._sector(cr, cx, cy, rings.hub + 4, rings.inner, a1, a2, rings.gap * 2)
            cr.set_source_rgba(*(col['mode_on'] if active or hovered else col['mode']))
            cr.fill()
            lx, ly = geometry.label_point(cx, cy, rings.hub + 4, rings.inner, a1, a2)
            self._text(cr, lx, ly, geometry.MODE_LABELS[mode], max(7, label_size - 2), col['text'] if active else col['text_dim'], bold=active)

        # Hub: what is being worked on.
        cr.arc(cx, cy, rings.hub, 0, 2 * math.pi)
        cr.set_source_rgba(*col['hub'])
        cr.fill_preserve()
        cr.set_line_width(2 if self.dragging else 1)
        cr.set_source_rgba(*(col['ring'] if self.dragging or self.hover[0] == 'hub' else col['mode']))
        cr.stroke()
        th = self._text(cr, cx, cy - (7 if self.hub_sub else 0), self.hub_title, label_size, col['text'], bold=True, max_width=rings.hub * 1.7)
        if self.hub_sub:
            self._text(cr, cx, cy + th / 2 + 3, self.hub_sub, max(7, label_size - 3), col['text_dim'], max_width=rings.hub * 1.7)
