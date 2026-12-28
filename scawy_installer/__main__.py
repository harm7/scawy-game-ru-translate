"""Launch the GUI or run installer operations from a shell."""

import argparse
from pathlib import Path
import sys

from scawy_installer.installer import christmas_translation_file, install, status, translation_file, uninstall
from scawy_installer.localization import read_translation
from scawy_installer.steam import discover


def main():
    parser = argparse.ArgumentParser(description='Install the Scawy Game Russian locale.')
    parser.add_argument('operation', nargs='?', default='gui',
                        choices=('gui', 'detect', 'status', 'install', 'uninstall',
                                 'validate-translation', 'check-gui'))
    parser.add_argument('--game-dir', type=Path)
    args = parser.parse_args()
    if args.operation == 'gui':
        from scawy_installer.app import open_window
        open_window(str(args.game_dir) if args.game_dir else None)
        return 0
    if args.operation == 'detect':
        print('\n'.join(map(str, discover())))
        return 0
    try:
        if args.operation == 'check-gui':
            from tkinter import Tcl
            print(f'Tcl {Tcl().eval("info patchlevel")}')
            return 0
        if args.operation == 'validate-translation':
            main_rows = read_translation(translation_file().read_bytes())
            christmas_rows = read_translation(christmas_translation_file().read_bytes(), christmas=True)
            print(f'{len(main_rows)} main game and {len(christmas_rows)} Christmas DLC translated strings.')
            return 0
        directory = args.game_dir
        if directory is None:
            candidates = discover()
            if len(candidates) != 1:
                raise ValueError('Specify the installation with --game-dir.')
            directory, = candidates
        print({'install': install, 'uninstall': uninstall, 'status': status}[args.operation](directory))
        return 0
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
