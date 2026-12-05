"""Preferences: where results go, notifications, the edge dock and starting at login."""
import os
import sys
from pathlib import Path

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from . import APP_ID, settings as settings_mod  # noqa: E402


def _autostart_file():
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'autostart' / f'{APP_ID}.desktop'


def set_autostart(enabled):
    f = _autostart_file()
    if enabled:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(
            '[Desktop Entry]\nType=Application\nName=Ferry\nComment=Edge dock for converting files\n'
            f'Exec=ferry --background\nIcon={APP_ID}\nX-GNOME-Autostart-enabled=true\nNoDisplay=true\n'
        )
    elif f.exists():
        f.unlink()


class Preferences(Adw.PreferencesDialog):
    def __init__(self, app):
        super().__init__(title='Preferences')
        self.app = app
        s = app.settings
        page = Adw.PreferencesPage(title='General', icon_name='preferences-system-symbolic')

        # Results
        results = Adw.PreferencesGroup(title='Results')
        self.where = Adw.ComboRow(title='Save results', model=Gtk.StringList.new(['Next to the original', 'In one folder']))
        self.where.set_selected(1 if s['output'] == 'folder' else 0)
        self.where.connect('notify::selected', self._where_changed)
        results.add(self.where)

        self.folder_row = Adw.ActionRow(title='Folder', subtitle=s['output_folder'] or str(Path.home() / 'Downloads'))
        pick = Gtk.Button(icon_name='folder-open-symbolic', valign=Gtk.Align.CENTER, tooltip_text='Choose folder')
        pick.add_css_class('flat')
        pick.connect('clicked', self._pick_folder)
        self.folder_row.add_suffix(pick)
        self.folder_row.set_sensitive(s['output'] == 'folder')
        results.add(self.folder_row)

        jobs = Adw.SpinRow.new_with_range(1, 8, 1)
        jobs.set_title('Tasks at the same time')
        jobs.set_subtitle('More is faster on strong computers, but uses more memory')
        jobs.set_value(s['jobs_at_once'])
        jobs.connect('notify::value', lambda r, p: self._set('jobs_at_once', int(r.get_value())) or app.queue.set_limit(int(r.get_value())))
        results.add(jobs)

        opn = Adw.SwitchRow(title='Show the result in Files', subtitle='Opens the folder when a task finishes')
        opn.set_active(s['open_when_done'])
        opn.connect('notify::active', lambda r, p: self._set('open_when_done', r.get_active()))
        results.add(opn)

        notify = Adw.SwitchRow(title='Notifications', subtitle='When a task finishes and the window is not in front')
        notify.set_active(s['notify'])
        notify.connect('notify::active', lambda r, p: self._set('notify', r.get_active()))
        results.add(notify)
        page.add(results)

        # Dock
        from .dock import layer_shell_ok
        dock_group = Adw.PreferencesGroup(title='Edge dock', description=(
            'A thin strip at the side of the screen. Drag a file onto it and the wheel opens right there.'
            if layer_shell_ok() or s['dock'] else
            'Needs gtk4-layer-shell and a desktop that supports it (COSMIC, KDE Plasma, Sway, Hyprland). '
            'On GNOME, use the window instead.'))
        dock = Adw.SwitchRow(title='Show the edge dock')
        dock.set_active(bool(app.dock))
        dock.set_sensitive(layer_shell_ok())
        dock.connect('notify::active', lambda r, p: app.set_dock(r.get_active()))
        dock_group.add(dock)

        side = Adw.ComboRow(title='Side', subtitle='Takes effect after restarting Ferry', model=Gtk.StringList.new(['Right', 'Left']))
        side.set_selected(1 if s['dock_side'] == 'left' else 0)
        side.connect('notify::selected', lambda r, p: self._set('dock_side', 'left' if r.get_selected() == 1 else 'right'))
        side.set_sensitive(layer_shell_ok())
        dock_group.add(side)

        login = Adw.SwitchRow(title='Start at login', subtitle='Starts in the background with only the dock')
        login.set_active(_autostart_file().exists())
        login.connect('notify::active', lambda r, p: set_autostart(r.get_active()))
        dock_group.add(login)
        page.add(dock_group)
        self.add(page)

    def _set(self, key, value):
        self.app.settings[key] = value
        settings_mod.save(self.app.settings)

    def _where_changed(self, row, _p):
        folder = row.get_selected() == 1
        self._set('output', 'folder' if folder else 'beside')
        self.folder_row.set_sensitive(folder)
        if folder and not self.app.settings['output_folder']:
            default = str(Path.home() / 'Downloads')
            self._set('output_folder', default)
            self.folder_row.set_subtitle(default)

    def _pick_folder(self, button):
        dialog = Gtk.FileDialog(title='Save results in', modal=True)

        def done(d, result):
            try:
                path = d.select_folder_finish(result).get_path()
            except GLib.Error:
                return
            self._set('output_folder', path)
            self.folder_row.set_subtitle(path)

        dialog.select_folder(self.get_root(), None, done)
