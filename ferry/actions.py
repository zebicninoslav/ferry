"""File actions on the third ring: copy, move, copy path, terminal, show in folder, send to phone."""
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .runner import ConversionError, unique_path, which

# Terminals and how each one is told where to start.
TERMINALS = [
    ('cosmic-term', ['--working-directory', '{dir}']),
    ('gnome-terminal', ['--working-directory={dir}']),
    ('kgx', ['--working-directory={dir}']),
    ('ptyxis', ['--working-directory={dir}']),
    ('konsole', ['--workdir', '{dir}']),
    ('xfce4-terminal', ['--working-directory={dir}']),
    ('tilix', ['--working-directory={dir}']),
    ('kitty', ['--directory', '{dir}']),
    ('alacritty', ['--working-directory', '{dir}']),
    ('foot', ['--working-directory={dir}']),
    ('wezterm', ['start', '--cwd', '{dir}']),
    ('x-terminal-emulator', []),
]


@dataclass
class Action:
    id: str
    label: str
    needs_folder: bool = False   # asks where to put the files first
    available: bool = True


def actions_for(paths):
    return [
        Action('copy', 'Copy to…', needs_folder=True),
        Action('move', 'Move to…', needs_folder=True),
        Action('path', 'Copy path'),
        Action('terminal', 'Terminal', available=terminal() is not None),
        Action('show', 'Show in folder'),
        Action('phone', 'Send to phone', available=bool(which('kdeconnect-cli'))),
    ]


def copy_to(paths, folder):
    out = []
    for p in map(Path, paths):
        dest = unique_path(Path(folder) / p.name)
        if p.is_dir():
            shutil.copytree(p, dest, symlinks=True)
        else:
            shutil.copy2(p, dest)
        out.append(dest)
    return out


def move_to(paths, folder):
    out = []
    for p in map(Path, paths):
        if p.parent.resolve() == Path(folder).resolve():
            out.append(p)
            continue
        dest = unique_path(Path(folder) / p.name)
        shutil.move(str(p), dest)
        out.append(dest)
    return out


def path_text(paths):
    """Paths for the clipboard, one per line; names with spaces are not quoted, like Files does."""
    return '\n'.join(str(Path(p).resolve()) for p in paths)


def terminal():
    for name, args in TERMINALS:
        exe = which(name)
        if exe:
            return exe, args
    return None


def open_terminal(paths):
    found = terminal()
    if not found:
        raise ConversionError('No terminal app found')
    exe, args = found
    first = Path(paths[0])
    folder = first if first.is_dir() else first.parent
    cmd = [exe] + [a.replace('{dir}', str(folder)) for a in args]
    subprocess.Popen(cmd, cwd=str(folder), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show_in_folder(paths):
    """Opens the file manager with the file selected, or just its folder when that is not supported."""
    uris = [Path(p).resolve().as_uri() for p in paths]
    gdbus = which('gdbus')
    if gdbus:
        r = subprocess.run(
            [gdbus, 'call', '--session', '--dest', 'org.freedesktop.FileManager1', '--object-path', '/org/freedesktop/FileManager1',
             '--method', 'org.freedesktop.FileManager1.ShowItems', '[' + ','.join(f"'{u}'" for u in uris) + ']', "''"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
        if r.returncode == 0:
            return
    folder = Path(paths[0]).resolve().parent
    subprocess.Popen(['xdg-open', str(folder)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def phones():
    """Paired, reachable phones from KDE Connect: [(id, name)]."""
    if not which('kdeconnect-cli'):
        return []
    try:
        out = subprocess.run(['kdeconnect-cli', '-a', '--id-name-only'], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    result = []
    for line in out.splitlines():
        dev_id, _, name = line.partition(' ')
        if dev_id:
            result.append((dev_id, name or dev_id))
    return result


def send_to_phone(paths, device_id):
    for p in paths:
        if Path(p).is_dir():
            raise ConversionError('KDE Connect can only send files, not folders')
        r = subprocess.run(['kdeconnect-cli', '-d', device_id, '--share', os.path.abspath(p)], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise ConversionError(r.stderr.strip() or 'KDE Connect could not send the file')
