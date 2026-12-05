"""Main window: the wheel, the files on it and the list of tasks."""
from pathlib import Path

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import actions, geometry  # noqa: E402
from .convert import common_targets  # noqa: E402
from .runner import ConversionError  # noqa: E402
from .tools import tools_for  # noqa: E402
from .wheel import Wheel  # noqa: E402

PER_PAGE = 12
MORE = {'label': 'More…', 'sub': '', 'enabled': True, 'more': True}


class Board:
    """What the wheel offers for the current files and mode, page by page. Shared by the window and the dock."""

    def __init__(self):
        self.files = []
        self.mode = 'convert'
        self.page = 0
        self.choices = []   # Target, Tool or Action objects for the current mode

    def set_files(self, files):
        self.files = [str(f) for f in files]
        self.page = 0
        self._refresh()

    def set_mode(self, mode):
        self.mode = mode
        self.page = 0
        self._refresh()

    def _refresh(self):
        if not self.files:
            self.choices = []
        elif self.mode == 'convert':
            self.choices = common_targets(self.files)
        elif self.mode == 'tools':
            self.choices = tools_for(self.files)
        else:
            self.choices = actions.actions_for(self.files)

    def _pages(self):
        return geometry.pages(self.choices, PER_PAGE)

    def items(self):
        """Slices for the wheel: dicts with label, sub, enabled (and 'more' for the page switcher)."""
        pages = self._pages()
        page = pages[self.page % len(pages)] if pages else []
        out = []
        for c in page:
            if hasattr(c, 'missing'):
                missing = c.missing()
                out.append({'label': c.label, 'sub': ('needs ' + missing[0]) if missing else '', 'enabled': not missing, 'choice': c})
            else:
                out.append({'label': c.label, 'sub': '', 'enabled': getattr(c, 'available', True), 'choice': c})
        if len(pages) > 1:
            out.append({**MORE, 'sub': f'{self.page % len(pages) + 1}/{len(pages)}'})
        return out

    def next_page(self):
        self.page += 1

    def hub(self):
        if not self.files:
            return 'Drop files', 'or press Ctrl+O'
        if len(self.files) == 1:
            return Path(self.files[0]).name, ''
        return f'{len(self.files)} files', ''

    def empty_reason(self):
        if not self.files:
            return ''
        if self.mode == 'convert' and not self.choices:
            return 'These files have no conversion in common' if len(self.files) > 1 else 'No conversions for this file type'
        return ''


class TaskRow(Gtk.ListBoxRow):
    def __init__(self, task, on_cancel, on_show):
        super().__init__()
        self.task = task
        box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=12, margin_end=8)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        self.title = Gtk.Label(label=task.title, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.title.add_css_class('heading')
        self.status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.status.add_css_class('dim-label')
        self.status.add_css_class('caption')
        self.bar = Gtk.ProgressBar()
        text.append(self.title)
        text.append(self.bar)
        text.append(self.status)
        self.button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.button.add_css_class('flat')
        self.button.connect('clicked', lambda b: (on_show if self.task.state == 'done' else on_cancel)(self.task))
        box.append(text)
        box.append(self.button)
        self.set_child(box)
        self._pulse = None
        self.update()

    def update(self):
        t = self.task
        self.bar.set_visible(t.state in ('waiting', 'running'))
        if t.state == 'running':
            if t.progress is None:
                if not self._pulse:
                    self._pulse = GLib.timeout_add(120, lambda: (self.bar.pulse(), True)[1])
            else:
                self._stop_pulse()
                self.bar.set_fraction(t.progress)
        else:
            self._stop_pulse()
        status = {
            'waiting': 'Waiting',
            'running': 'Working…' if t.progress is None else f'{round(t.progress * 100)}%',
            'done': 'Saved as ' + ', '.join(Path(r).name for r in t.results) if t.results else 'Done',
            'failed': t.error or 'Failed',
            'cancelled': 'Cancelled',
        }[t.state]
        self.status.set_label(status)
        self.status.set_tooltip_text(status)
        if t.state == 'failed':
            self.status.add_css_class('error')
        self.button.set_visible(t.state != 'failed' and t.state != 'cancelled')
        self.button.set_icon_name('folder-open-symbolic' if t.state == 'done' else 'process-stop-symbolic')
        self.button.set_tooltip_text('Show in folder' if t.state == 'done' else 'Cancel')

    def _stop_pulse(self):
        if self._pulse:
            GLib.source_remove(self._pulse)
            self._pulse = None


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Ferry', default_width=460, default_height=760)
        self.app = app
        self.board = Board()
        self.rows = {}
        self._before_drag = None

        header = Adw.HeaderBar()
        menu = Gio.Menu()
        menu.append('Preferences', 'app.preferences')
        menu.append('Keyboard shortcuts', 'app.shortcuts')
        menu.append('About Ferry', 'app.about')
        menu.append('Quit', 'app.quit')
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu, tooltip_text='Main menu'))
        open_btn = Gtk.Button(icon_name='document-open-symbolic', tooltip_text='Choose files (Ctrl+O)')
        open_btn.connect('clicked', lambda b: self.choose_files())
        header.pack_start(open_btn)

        self.wheel = Wheel(380)
        self.wheel.set_halign(Gtk.Align.CENTER)
        self.wheel.set_margin_top(12)
        self.wheel.connect('chosen', self._on_chosen)
        self.wheel.connect('mode-changed', lambda w, m: (self.board.set_mode(m), self._show()))
        self.wheel.connect('hovering', self._on_hovering)

        self.hint = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, margin_start=24, margin_end=24)
        self.hint.add_css_class('dim-label')

        self.tasks = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.tasks.add_css_class('boxed-list')
        self.tasks.set_placeholder(self._placeholder())
        scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=False)
        clamp = Adw.Clamp(maximum_size=520, margin_start=12, margin_end=12, margin_bottom=12)
        clamp.set_child(self.tasks)
        scroller.set_child(clamp)

        clear = Gtk.Button(label='Clear finished', halign=Gtk.Align.END, margin_end=12)
        clear.add_css_class('flat')
        clear.connect('clicked', lambda b: self._clear_finished())
        tasks_head = Gtk.Box(margin_start=16, margin_top=6)
        lbl = Gtk.Label(label='Tasks', xalign=0, hexpand=True)
        lbl.add_css_class('heading')
        tasks_head.append(lbl)
        tasks_head.append(clear)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.append(self.wheel)
        body.append(self.hint)
        body.append(tasks_head)
        body.append(scroller)

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(body)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.toasts)
        self.set_content(view)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._on_key)
        self.add_controller(keys)
        self._show()

    def _placeholder(self):
        lbl = Gtk.Label(label='Converted files are saved next to the originals.', margin_top=18, margin_bottom=18, wrap=True)
        lbl.add_css_class('dim-label')
        return lbl

    # ------------------------------------------------------------------ files and wheel

    def set_files(self, files):
        self.board.set_files(files)
        self._show()

    def _show(self):
        title, sub = self.board.hub()
        self.wheel.set_items(self.board.items(), title, sub)
        reason = self.board.empty_reason()
        if reason:
            self.hint.set_label(reason)
        elif not self.board.files:
            self.hint.set_label('Drag files onto the wheel. Rest on Convert, Tools or Actions to switch, then drop on what you need.')
        else:
            self.hint.set_label('Click an option, or use the arrow keys and Enter. Esc clears the files.')

    def _on_hovering(self, wheel, paths):
        # While dragging, the wheel already shows the options for the files under the pointer.
        # If the drag leaves without a drop, the files that were there before come back.
        if not paths:
            if self._before_drag is not None:
                self.board.set_files(self._before_drag)
                self._before_drag = None
                self._show()
            return
        if self._before_drag is None:
            self._before_drag = list(self.board.files)
        if paths:
            self.board.set_files(paths)
            self.board.mode = self.wheel.mode
            self.board._refresh()
            self._show()

    def _on_chosen(self, wheel, kind, index, paths):
        self._before_drag = None
        if paths:
            self.board.set_files(paths)
            self.board.mode = self.wheel.mode
            self.board._refresh()
        if kind == 'hub':
            if not self.board.files:
                self.choose_files()
            self._show()
            return
        items = self.board.items()
        if index >= len(items):
            return
        item = items[index]
        if item.get('more'):
            self.board.next_page()
            self._show()
            return
        self.app.run_choice(self, self.board.mode, item['choice'], list(self.board.files))

    def _on_key(self, ctrl, keyval, keycode, state):
        name = Gdk.keyval_name(keyval)
        if state & Gdk.ModifierType.CONTROL_MASK and name in ('o', 'O'):
            self.choose_files()
            return True
        if not self.board.files:
            return False
        if name in ('Right', 'Down'):
            self.wheel.move_selection(1)
        elif name in ('Left', 'Up'):
            self.wheel.move_selection(-1)
        elif name in ('Return', 'KP_Enter', 'space'):
            if self.wheel.selected is None:
                self.wheel.move_selection(1)
            else:
                self.wheel.activate_selection()
        elif name == 'Tab':
            modes = geometry.MODES
            self.wheel.set_mode(modes[(modes.index(self.wheel.mode) + 1) % len(modes)])
        elif name == 'Escape':
            self.set_files([])
        else:
            return False
        return True

    def choose_files(self):
        dialog = Gtk.FileDialog(title='Choose files', modal=True)

        def done(d, result):
            try:
                files = d.open_multiple_finish(result)
            except GLib.Error:
                return
            paths = [f.get_path() for f in files if f.get_path()]
            if paths:
                self.set_files(paths)

        dialog.open_multiple(self, None, done)

    # ------------------------------------------------------------------ tasks

    def task_changed(self, task):
        row = self.rows.get(task.id)
        if row is None:
            row = TaskRow(task, self.app.queue.cancel, lambda t: actions.show_in_folder(t.results))
            self.rows[task.id] = row
            self.tasks.prepend(row)
        row.update()

    def _clear_finished(self):
        for tid, row in list(self.rows.items()):
            if row.task.state in ('done', 'failed', 'cancelled'):
                self.tasks.remove(row)
                del self.rows[tid]

    def toast(self, text, show_paths=None):
        toast = Adw.Toast(title=text, timeout=4)
        if show_paths:
            toast.set_button_label('Show')
            toast.connect('button-clicked', lambda t: actions.show_in_folder(show_paths))
        self.toasts.add_toast(toast)
