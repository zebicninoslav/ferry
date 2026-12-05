"""Command line: `ferry list FILE`, `ferry convert FILE... --to PNG`. Also used by the file manager menu."""
import argparse
import sys
from pathlib import Path

from . import __version__
from .convert import ConversionError, common_targets, convert, targets_for
from .runner import Job


def main(argv=None):
    p = argparse.ArgumentParser(prog='ferry', description='Convert files without opening an app.')
    p.add_argument('--version', action='version', version=f'Ferry {__version__}')
    sub = p.add_subparsers(dest='cmd')
    ls = sub.add_parser('list', help='show what files can be converted to')
    ls.add_argument('files', nargs='+')
    cv = sub.add_parser('convert', help='convert files')
    cv.add_argument('files', nargs='+')
    cv.add_argument('--to', required=True, help='target, e.g. PNG, MP3, PDF, Extract')
    cv.add_argument('--out', help='folder for the results (default: next to each file)')
    args = p.parse_args(argv)

    if args.cmd == 'list':
        for t in common_targets(args.files):
            missing = t.missing()
            print(f'{t.label:10} {"needs " + ", ".join(missing) if missing else ""}'.rstrip())
        return 0
    if args.cmd == 'convert':
        failed = 0
        for f in args.files:
            def show(frac, name=Path(f).name):
                print(f'\r{name}: {frac * 100:5.1f}%', end='', file=sys.stderr, flush=True)
            try:
                made = convert(f, args.to, args.out, Job(on_progress=show if sys.stderr.isatty() else None))
                print(('\r' if sys.stderr.isatty() else '') + '\n'.join(str(m) for m in made))
            except ConversionError as e:
                failed += 1
                print(f'\n{f}: {e}', file=sys.stderr)
        return 1 if failed else 0
    p.print_help()
    return 0


if __name__ == '__main__':
    sys.exit(main())
