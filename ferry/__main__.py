import sys


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ('list', 'convert', '--version', '-h', '--help'):
        from .cli import main as cli
        return cli()
    from .app import main as gui
    return gui(sys.argv)


if __name__ == '__main__':
    sys.exit(main())
