"""Discover the Windows Steam depot, including libraries in Wine prefixes."""

import os
from pathlib import Path, PureWindowsPath
import sys

import psutil
import vdf

APP_ID = '4992660'
EXE = 'The_Scariest_Game_Ever.exe'
AA = Path('The_Scariest_Game_Ever_Data/StreamingAssets/aa')


def _steam_roots():
    home = Path.home()
    override = os.environ.get('STEAM_DIR')
    if override:
        yield Path(override).expanduser()
    if sys.platform == 'win32':
        import winreg

        for hive, key, field in (
            (winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
            (winreg.HKEY_LOCAL_MACHINE, r'Software\Valve\Steam', 'InstallPath'),
            (winreg.HKEY_LOCAL_MACHINE, r'Software\WOW6432Node\Valve\Steam', 'InstallPath'),
        ):
            try:
                with winreg.OpenKey(hive, key) as entry:
                    yield Path(winreg.QueryValueEx(entry, field)[0])
            except OSError:
                pass
        for variable in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA'):
            if folder := os.environ.get(variable):
                yield Path(folder) / 'Steam'
    elif sys.platform == 'darwin':
        support = home / 'Library/Application Support'
        yield support / 'Steam'
        for parent in (
            support / 'CrossOver/Bottles',
            home / 'Library/Containers/com.isaacmarovitz.Whisky/Bottles',
            support / 'com.isaacmarovitz.Whisky/Bottles',
            support / 'Whisky/Bottles',
        ):
            for folder in ('Program Files (x86)', 'Program Files'):
                yield from parent.glob(f'*/drive_c/{folder}/Steam')
    else:
        data = Path(os.environ.get('XDG_DATA_HOME', home / '.local/share'))
        for root in (
            data / 'Steam', home / '.local/share/Steam', home / '.steam/steam', home / '.steam/root',
            home / '.var/app/com.valvesoftware.Steam/data/Steam',
            home / '.var/app/com.valvesoftware.Steam/.local/share/Steam',
            home / 'snap/steam/common/.local/share/Steam',
        ):
            yield root
    if prefix := os.environ.get('WINEPREFIX'):
        for folder in ('Program Files (x86)', 'Program Files'):
            yield Path(prefix).expanduser() / 'drive_c' / folder / 'Steam'


def _read_vdf(path):
    try:
        with path.open(encoding='utf-8-sig') as stream:
            return vdf.load(stream)
    except (OSError, ValueError, SyntaxError):
        return {}


def _library_path(value, steam_root):
    windows = PureWindowsPath(value)
    if sys.platform == 'win32' or not windows.drive.endswith(':'):
        return Path(value).expanduser()
    drive = windows.drive[0].lower()
    if drive == 'z':
        return Path('/', *windows.parts[1:])
    prefix = next((p.parent for p in steam_root.parents if p.name.lower() == 'drive_c'), None)
    if prefix is None:
        return None
    if drive == 'c':
        return prefix.joinpath('drive_c', *windows.parts[1:])
    return prefix.joinpath('dosdevices', windows.drive.lower(), *windows.parts[1:])


def game_directory(path):
    selected = Path(path).expanduser().resolve()
    if (selected / EXE).is_file() and (selected / AA / 'catalog.bin').is_file():
        return selected
    raise ValueError('Select the Scawy Game folder containing The_Scariest_Game_Ever.exe.')


def _steam_installations():
    roots_seen = set()
    for root in _steam_roots():
        steam_root = root.resolve()
        if steam_root in roots_seen:
            continue
        roots_seen.add(steam_root)
        libraries = {steam_root}
        folders = _read_vdf(steam_root / 'steamapps/libraryfolders.vdf')
        for key, value in folders.get('libraryfolders', folders.get('LibraryFolders', {})).items():
            if not key.isdigit():
                continue
            location = value.get('path') if isinstance(value, dict) else value
            if isinstance(location, str) and (library := _library_path(location, steam_root)):
                libraries.add(library.resolve())
        for library in libraries:
            steamapps = (library / 'steamapps').resolve()
            app = _read_vdf(steamapps / f'appmanifest_{APP_ID}.acf').get('AppState', {})
            folder = app.get('installdir', 'Scawy Game')
            if not isinstance(folder, str) or '/' in folder or '\\' in folder or folder in ('.', '..'):
                continue
            try:
                game = game_directory(steamapps / 'common' / folder)
            except (ValueError, OSError):
                continue
            yield game, steam_root


def discover():
    return sorted({game for game, _ in _steam_installations()}, key=str)


def _wine_prefix(path):
    return next((parent.parent for parent in path.parents if parent.name.lower() == 'drive_c'), None)


def game_prefix(directory):
    if prefix := _wine_prefix(directory):
        return prefix
    proton = directory.parent.parent / 'compatdata' / APP_ID / 'pfx'
    if proton.is_dir():
        return proton.resolve()

    # Windows Steam can point a Wine bottle at a library outside drive_c.
    prefixes = {prefix for game, root in _steam_installations()
                if game == directory and (prefix := _wine_prefix(root))}
    if len(prefixes) > 1:
        raise ValueError('Multiple Wine bottles use this Steam library. Select English in the game before removing Russian.')
    return next(iter(prefixes), None)


def ensure_prefix_closed(prefix):
    for process in psutil.process_iter(['name']):
        if not (process.info['name'] or '').casefold().startswith('wineserver'):
            continue
        try:
            active = process.environ().get('WINEPREFIX') or Path.home() / '.wine'
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if Path(active).expanduser().resolve() == prefix:
            raise ValueError('Close Windows Steam and any other apps in this Wine prefix before removing Russian.')


def ensure_game_closed():
    for process in psutil.process_iter(['name', 'cmdline']):
        name = process.info['name'] or ''
        arguments = process.info['cmdline'] or ()
        if any(value.replace('\\', '/').rsplit('/', 1)[-1].casefold() == EXE.casefold()
               for value in (name, *arguments)):
            raise ValueError('Close Scawy Game before installing or removing the translation.')
