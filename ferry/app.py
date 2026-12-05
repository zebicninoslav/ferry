"""The application: one instance, the window, the edge dock, preferences and notifications."""
import sys
from pathlib import Path

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, __version__, actions, settings as settings_mod  # noqa: E402
from .convert import convert  # noqa: E402
from .runner import ConversionError  # noqa: E402
from .tasks import TaskQueue  # noqa: E402
from .window import MainWindow  # noqa: E402

CSS = b"""
.ferry-dock { background: transparent; }
.ferry-strip {
  min-width: 10px; min-height: 150px; border-radius: 10px 0 0 10px;
  background: alpha(@accent_bg_color, 0.55);
}
.ferry-strip.left { border-radius: 0 10px 10px 0; }
.ferry-strip:hover, .ferry-strip.dragging { background: @accent_bg_color; min-width: 16px; }
.ferry-wheel-card {
  background: alpha(@window_bg_color, 0.94); border-radius: 999px; padding: 10px;
  box-shadow: 0 10px 40px rgba(0,0,0,0.35);
}
"""


class FerryApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.settings = settings_mod.load()
        self.window = None
        self.dock = None
        self.background = False
        self._held = False
        self.queue = TaskQueue(self._post, self._task_changed, self.settings['jobs_at_once'])
        self.add_main_option('background', ord('b'), GLib.OptionFlags.NONE, GLib.OptionArg.NONE, 'Start in the background with only the edge dock', None)
        self.add_main_option('version', 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, 'Show the version', None)

    # ------------------------------------------------------------------ startup

    def do_handle_local_options(self, options):
        if options.contains('version'):
            print(f'Ferry {__version__}')
            return 0
        if options.contains('background'):
            self.background = True
        return -1

    def do_startup(self):
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        if hasattr(provider, 'load_from_string'):   # GTK 4.12+
            provider.load_from_string(CSS.decode())
        else:
            provider.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        for name, handler, accels in (
            ('preferences', lambda *a: self.show_preferences(), ['<Ctrl>comma']),
            ('about', lambda *a: self.show_about(), []),
            ('shortcuts', lambda *a: self.show_shortcuts(), ['<Ctrl>question']),
            ('quit', lambda *a: self.quit(), ['<Ctrl>q']),
            ('show-window', lambda *a: self.show_window(), []),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', handler)
            self.add_action(action)
            if accels:
                self.set_accels_for_action(f'app.{name}', accels)
        show = Gio.SimpleAction.new('show-results', GLib.VariantType.new('s'))
        show.connect('activate', lambda a, v: actions.show_in_folder(v.get_string().split('\n')))
        self.add_action(show)
        self._setup_dock()

    def do_activate(self):
        if self.background and self.window is None:
            self.background = False
            if self.dock:
                return
        self.show_window()

    def do_open(self, files, n_files, hint):
        paths = [f.get_path() for f in files if f.get_path()]
        self.show_window()
        if paths:
            self.window.set_files(paths)

    def show_window(self):
        if self.window is None:
            self.window = MainWindow(self)
            self.window.set_hide_on_close(bool(self.dock))
        self.window.present()
        return self.window

    def _setup_dock(self):
        if not self.settings['dock']:
            return
        from .dock import Dock, layer_shell_ok
        if not layer_shell_ok():
            return
        self.dock = Dock(self)
        self.dock.show()
        if not self._held:
            self.hold()   # keep running for the dock when the window is closed
            self._held = True

    def set_dock(self, enabled):
        self.settings['dock'] = enabled
        settings_mod.save(self.settings)
        if enabled and not self.dock:
            self._setup_dock()
        elif not enabled and self.dock:
            self.dock.destroy()
            self.dock = None
            if self._held:
                self.release()
                self._held = False
        if self.window:
            self.window.set_hide_on_close(bool(self.dock))

    # ------------------------------------------------------------------ running choices

    @staticmethod
    def _post(fn, *args):
        GLib.idle_add(lambda: (fn(*args), False)[1])

    def run_choice(self, parent, mode, choice, files):
        """Starts what was chosen on the wheel. `parent` is the window to show dialogs and messages on."""
        if mode == 'convert':
            for f in files:
                folder = settings_mod.output_folder(self.settings, f)
                self.queue.add(f'{Path(f).name} → {choice.label}', lambda job, f=f, folder=folder, label=choice.label: convert(f, label, folder, job))
        elif mode == 'tools':
            missing = choice.missing()
            if missing:
                self.message(parent, f'{choice.label} needs {", ".join(missing)}')
                return
            if choice.together:
                folder = settings_mod.output_folder(self.settings, files[0])
                self.queue.add(f'{choice.label}: {len(files)} files', lambda job: choice.run(job, files, str(folder)))
            else:
                for f in files:
                    folder = settings_mod.output_folder(self.settings, f)
                    self.queue.add(f'{Path(f).name} → {choice.label}', lambda job, f=f, folder=folder: choice.run(job, f, str(folder)))
        else:
            self._run_action(parent, choice, files)

    def _run_action(self, parent, action, files):
        if action.id in ('copy', 'move'):
            dialog = Gtk.FileDialog(title='Copy to' if action.id == 'copy' else 'Move to', modal=True)

            def picked(d, result):
                try:
                    folder = d.select_folder_finish(result).get_path()
                except GLib.Error:
                    return
                fn = actions.copy_to if action.id == 'copy' else actions.move_to
                verb = 'Copy' if action.id == 'copy' else 'Move'
                self.queue.add(f'{verb} {len(files)} item{"s" if len(files) > 1 else ""} to {Path(folder).name}', lambda job: fn(files, folder))
                if action.id == 'move' and self.window:
                    self.window.set_files([])

            dialog.select_folder(parent, None, picked)
        elif action.id == 'path':
            text = actions.path_text(files)
            data = GLib.Bytes.new(text.encode())
            parent.get_clipboard().set_content(Gdk.ContentProvider.new_union([
                Gdk.ContentProvider.new_for_bytes('text/plain;charset=utf-8', data),
                Gdk.ContentProvider.new_for_bytes('text/plain', data),
            ]))
            self.message(parent, 'Path copied' if len(files) == 1 else f'{len(files)} paths copied')
        elif action.id == 'terminal':
            try:
                actions.open_terminal(files)
            except ConversionError as e:
                self.message(parent, str(e))
        elif action.id == 'show':
            actions.show_in_folder(files)
        elif action.id == 'phone':
            phones = actions.phones()
            if not phones:
                self.message(parent, 'No phone found. Pair one in KDE Connect and keep it on the same Wi-Fi.')
            elif len(phones) == 1:
                self._send(phones[0], files)
            else:
                dialog = Adw.AlertDialog(heading='Send to which phone?')
                for dev_id, name in phones:
                    dialog.add_response(dev_id, name)
                dialog.add_response('cancel', 'Cancel')
                dialog.set_close_response('cancel')
                dialog.connect('response', lambda d, r: r != 'cancel' and self._send(next(p for p in phones if p[0] == r), files))
                dialog.present(parent)

    def _send(self, phone, files):
        dev_id, name = phone
        self.queue.add(f'Send to {name}', lambda job: (actions.send_to_phone(files, dev_id), [])[1])

    # ------------------------------------------------------------------ feedback

    def _task_changed(self, task):
        if self.window:
            self.window.task_changed(task)
        if task.state not in ('done', 'failed'):
            return
        visible = self.window is not None and self.window.is_visible() and self.window.is_active()
        if task.state == 'done' and self.settings['open_when_done'] and task.results:
            actions.show_in_folder(task.results)
        if visible:
            if task.state == 'done' and task.results:
                self.window.toast(f'Saved {Path(task.results[0]).name}' + (f' and {len(task.results) - 1} more' if len(task.results) > 1 else ''), task.results)
            elif task.state == 'failed':
                self.window.toast(f'{task.title}: {task.error}')
        elif self.settings['notify']:
            n = Gio.Notification.new('Done' if task.state == 'done' else 'Could not finish')
            n.set_body(task.title if task.state == 'done' else f'{task.title}\n{task.error}')
            if task.state == 'done' and task.results:
                n.add_button_with_target('Show', 'app.show-results', GLib.Variant('s', '\n'.join(str(r) for r in task.results)))
            n.set_default_action('app.show-window')
            self.send_notification(f'task-{task.id}', n)

    def message(self, parent, text):
        if isinstance(parent, MainWindow):
            parent.toast(text)
        else:
            n = Gio.Notification.new('Ferry')
            n.set_body(text)
            self.send_notification(None, n)

    # ------------------------------------------------------------------ dialogs

    def show_about(self):
        about = Adw.AboutDialog(
            application_name='Ferry',
            application_icon=APP_ID,
            developer_name='Ninoslav Zebic',
            version=__version__,
            website='https://github.com/zebicninoslav/ferry',
            issue_url='https://github.com/zebicninoslav/ferry/issues',
            license_type=Gtk.License.GPL_3_0,
            comments='Convert, edit and move files by dropping them on a wheel. Everything happens on your computer.',
        )
        about.present(self.show_window())

    def show_shortcuts(self):
        dialog = Adw.AlertDialog(heading='Keyboard shortcuts', body=(
            'Ctrl+O\tchoose files\n'
            '← →\tmove around the wheel\n'
            'Enter\trun the selected option\n'
            'Tab\tConvert → Tools → Actions\n'
            'Esc\tclear the files\n'
            'Ctrl+,\tpreferences\n'
            'Ctrl+Q\tquit'))
        dialog.add_response('ok', 'OK')
        dialog.present(self.show_window())

    def show_preferences(self):
        from .preferences import Preferences
        Preferences(self).present(self.show_window())


def main(argv=None):
    app = FerryApp()
    return app.run(argv if argv is not None else sys.argv)
