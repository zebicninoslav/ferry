"""Static check of the GTK code against the GTK 4.14 / GLib 2.80 interface descriptions (GIR files).

The machine this was written on has no GTK for Python, so this catches what it can without running the UI:
names that don't exist, APIs newer than Ubuntu 24.04 / Pop!_OS 24.04, wrong constructor properties
and unknown signal names.

    python3 tests/check_gi.py /path/to/gir-files /path/to/libadwaita-1.5/src
"""
import ast
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

GIR_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else '/tmp/gir-files')
ADW_SRC = Path(sys.argv[2] if len(sys.argv) > 2 else '/tmp/libadwaita/src')
LAYER_H = Path(sys.argv[3] if len(sys.argv) > 3 else '/tmp/gtk4-layer-shell/include/gtk4-layer-shell.h')
MAX = {'Gtk': (4, 14), 'Gdk': (4, 14), 'Gio': (2, 80), 'GLib': (2, 80), 'GObject': (2, 80), 'Pango': (1, 52), 'PangoCairo': (1, 52), 'Gsk': (4, 14)}
NS = {'c': 'http://www.gtk.org/introspection/core/1.0', 'glib': 'http://www.gtk.org/introspection/glib/1.0'}

index = {}        # (ns, name) -> {'kind', 'members': {name: version}, 'props': {}, 'signals': {}, 'parent', 'implements'}
all_methods = set()
all_signals = set()


def ver(el):
    v = el.get('version')
    return tuple(int(x) for x in v.split('.')[:2]) if v else None


def load(ns):
    root = ET.parse(GIR_DIR / f'{ns}-{"2.0" if ns in ("Gio", "GLib", "GObject") else "1.0" if ns in ("Pango", "PangoCairo") else "4.0"}.gir').getroot()
    nsel = root.find('c:namespace', NS)
    for el in nsel:
        tag = el.tag.split('}')[1]
        name = el.get('name')
        if not name:
            continue
        entry = {'kind': tag, 'version': ver(el), 'members': {}, 'props': {}, 'signals': {}, 'parent': el.get('parent'), 'implements': [i.get('name') for i in el.findall('c:implements', NS)]}
        for m in el:
            mtag = m.tag.split('}')[1]
            mname = m.get('name')
            if not mname:
                continue
            if mtag in ('method', 'function', 'constructor', 'virtual-method'):
                entry['members'][mname] = ver(m)
                all_methods.add(mname)
            elif mtag == 'member':
                entry['members'][mname.upper()] = ver(m)
            elif mtag == 'property':
                entry['props'][mname] = ver(m)
            elif mtag.endswith('signal'):
                entry['signals'][mname] = ver(m)
                all_signals.add(mname)
            elif mtag == 'field':
                pass
        index[(ns, name)] = entry
        if tag in ('function', 'constant'):
            all_methods.add(name)


for ns in MAX:
    load(ns)

adw_text = '\n'.join(p.read_text(errors='ignore') for p in ADW_SRC.glob('*.[ch]'))
layer_text = LAYER_H.read_text() if LAYER_H.exists() else ''
for fn in set(re.findall(r'\b(adw_\w+)\s*\(', adw_text)) | set(re.findall(r'\b(gtk_layer_\w+)\s*\(', layer_text)):
    parts = fn.split('_')
    for i in range(1, len(parts)):
        all_methods.add('_'.join(parts[i:]))
# Python's own libraries and cairo, which are not in the GIR files.
all_methods.update({'add_argument', 'add_subparsers', 'add_parser', 'is_dir', 'is_file', 'is_set', 'new_path', 'set_source_rgba', 'set_line_width'})
for s in re.findall(r'g_signal_new\s*\(\s*"([\w-]+)"', adw_text):
    all_signals.add(s)


def lookup(ns, name):
    return index.get((ns, name))


def resolve(ns, parent):
    if not parent:
        return None, None
    if '.' in parent:
        pns, pname = parent.split('.')
        return pns, pname
    return ns, parent


def find_member(ns, cls, member, want='members'):
    seen = set()
    stack = [(ns, cls)]
    while stack:
        n, c = stack.pop()
        if (n, c) in seen:
            continue
        seen.add((n, c))
        e = lookup(n, c)
        if not e:
            continue
        if member in e[want]:
            return n, e[want][member]
        stack.append(resolve(n, e['parent']))
        for i in e['implements']:
            stack.append(resolve(n, i))
    return None


problems = []


def check_version(where, ns, v):
    if v and ns in MAX and v > MAX[ns]:
        problems.append(f'{where}: needs {ns} {v[0]}.{v[1]} (Pop!_OS 24.04 has {MAX[ns][0]}.{MAX[ns][1]})')


PY_METHODS = set()
SRC = sorted((Path(__file__).resolve().parent.parent / 'ferry').glob('*.py'))
for f in SRC:
    for node in ast.walk(ast.parse(f.read_text())):
        if isinstance(node, ast.FunctionDef):
            PY_METHODS.add(node.name)

for f in SRC:
    tree = ast.parse(f.read_text())
    gsignals = set(re.findall(r"'([\w-]+)': \(GObject\.SignalFlags", f.read_text()))
    for node in ast.walk(tree):
        # Gtk.Something.MEMBER / Gtk.Something / Gtk.func
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute) and isinstance(node.value.value, ast.Name) and node.value.value.id in MAX:
            ns, cls, member = node.value.value.id, node.value.attr, node.attr
            e = lookup(ns, cls)
            where = f'{f.name}:{node.lineno} {ns}.{cls}.{member}'
            if not e:
                problems.append(f'{where}: no {ns}.{cls}')
                continue
            found = find_member(ns, cls, member) or find_member(ns, cls, member.lower())
            if not found:
                problems.append(f'{where}: not found')
            else:
                check_version(where, found[0], found[1])
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in MAX:
            ns, name = node.value.id, node.attr
            e = lookup(ns, name)
            if not e and name.upper() != name:
                problems.append(f'{f.name}:{node.lineno} {ns}.{name}: not found')
            elif e:
                check_version(f'{f.name}:{node.lineno} {ns}.{name}', ns, e['version'])
        # Constructor properties
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in MAX:
            ns, cls = node.func.value.id, node.func.attr
            if lookup(ns, cls) and lookup(ns, cls)['kind'] == 'class':
                for kw in node.keywords:
                    if kw.arg is None:
                        continue
                    found = find_member(ns, cls, kw.arg.replace('_', '-'), 'props')
                    if not found:
                        problems.append(f'{f.name}:{node.lineno} {ns}.{cls}({kw.arg}=…): no such property')
                    else:
                        check_version(f'{f.name}:{node.lineno} {ns}.{cls}({kw.arg})', found[0], found[1])
        # Method names anywhere: catch typos
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            name = node.func.attr
            if re.match(r'^(set|get|add|remove|append|prepend|is|new|load|present|pack|grab|queue|connect|emit|select|open|send|init)_?', name) and '_' in name:
                if name not in all_methods and name not in PY_METHODS and not name.startswith('_'):
                    problems.append(f'{f.name}:{node.lineno} .{name}(): unknown method')
            if name == 'connect' and node.args and isinstance(node.args[0], ast.Constant):
                sig = node.args[0].value.split('::')[0]
                if sig not in all_signals and sig not in gsignals and sig != 'notify' and not any(sig in s for s in [open(x).read() for x in SRC if 'gsignals' in open(x).read()]):
                    problems.append(f'{f.name}:{node.lineno} signal "{sig}": unknown')

for p in sorted(set(problems)):
    print(p)
print(f'\n{len(set(problems))} problems in {len(SRC)} files')
sys.exit(1 if problems else 0)
