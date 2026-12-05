"""Settings in ~/.config/ferry/settings.json."""
import json
import os
from pathlib import Path

DEFAULTS = {
    'output': 'beside',        # 'beside' the original, or 'folder'
    'output_folder': '',
    'dock': True,              # the drop zone at the screen edge
    'dock_side': 'right',      # 'left' or 'right'
    'notify': True,
    'open_when_done': False,
    'jobs_at_once': 2,
}


def _path():
    base = os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config')
    return Path(base) / 'ferry' / 'settings.json'


def load():
    try:
        data = json.loads(_path().read_text())
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}


def save(settings):
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(settings, indent=2))
    tmp.replace(p)


def output_folder(settings, source):
    """Where results of `source` go."""
    if settings.get('output') == 'folder' and settings.get('output_folder'):
        folder = Path(settings['output_folder']).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    src = Path(source)
    return src.parent if src.parent != Path('') else Path.cwd()
