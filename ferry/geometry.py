"""Shape of the wheel: which ring and which slice a point is in. No GTK here, so it can be tested anywhere.

The wheel has a hub in the middle (the files), an inner ring with the three modes
(Convert, Tools, Actions) and an outer ring with the choices of the current mode.
"""
import math
from dataclasses import dataclass

MODES = ('convert', 'tools', 'actions')
MODE_LABELS = {'convert': 'Convert', 'tools': 'Tools', 'actions': 'Actions'}


@dataclass
class Rings:
    hub: float      # radius of the middle circle
    inner: float    # outer edge of the mode ring
    outer: float    # outer edge of the choices ring
    gap: float = 3  # space between slices, in pixels

    @classmethod
    def for_size(cls, size):
        r = size / 2 - 6
        return cls(hub=r * 0.25, inner=r * 0.42, outer=r)


def slices(count, start=-math.pi / 2):
    """Start and end angles of `count` equal slices, the first one centred at the top."""
    if count <= 0:
        return []
    step = 2 * math.pi / count
    first = start - step / 2
    return [(first + i * step, first + (i + 1) * step) for i in range(count)]


def angle_of(dx, dy):
    return math.atan2(dy, dx)


def _in_slice(a, start, end):
    two_pi = 2 * math.pi
    a = (a - start) % two_pi
    return a < (end - start)


def hit(rings, cx, cy, x, y, mode_count, item_count):
    """('hub', None), ('mode', i), ('item', i) or (None, None) for a point."""
    dx, dy = x - cx, y - cy
    d = math.hypot(dx, dy)
    a = angle_of(dx, dy)
    if d <= rings.hub:
        return 'hub', None
    if d <= rings.inner:
        for i, (s, e) in enumerate(slices(mode_count)):
            if _in_slice(a, s, e):
                return 'mode', i
        return None, None
    if d <= rings.outer + 4:
        for i, (s, e) in enumerate(slices(item_count)):
            if _in_slice(a, s, e):
                return 'item', i
    return None, None


def label_point(cx, cy, r1, r2, start, end):
    """Where to write a slice's label: the middle of the slice."""
    mid = (start + end) / 2
    r = (r1 + r2) / 2
    return cx + r * math.cos(mid), cy + r * math.sin(mid)


def pages(items, per_page=12):
    """Splits long lists so the wheel stays readable; the last slot of a full page is 'More'."""
    if len(items) <= per_page:
        return [items]
    out = []
    step = per_page - 1
    for i in range(0, len(items), step):
        out.append(items[i:i + step])
    return out


def next_index(current, count, direction):
    """Arrow keys: move around the wheel."""
    if count == 0:
        return None
    if current is None:
        return 0
    return (current + direction) % count
