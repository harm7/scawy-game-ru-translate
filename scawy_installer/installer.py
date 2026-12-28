"""Install and remove the locale with the catalog as the atomic commit point."""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from .files import replace
from .localization import BUILD, CATALOG_SHA, PREVIOUS_CATALOG_SHA, CHRISTMAS_BUNDLE, FILE_NAME, PARTS, build_patch
from .player_prefs import reset_russian_language
from .steam import AA, ensure_game_closed, game_directory

STATE = '.scawy-russian'
HASH = re.compile(r'[0-9a-f]{64}\Z')


def fingerprint(data):
    return sha256(data).hexdigest()


def same_file(path, expected):
    return path.is_file() and fingerprint(path.read_bytes()) == expected


def translation_file():
    return Path(__file__).resolve().parent.parent / 'scawy-game-english-to-russian.csv'


def christmas_translation_file():
    return translation_file().with_name('scawy-game-christmas-english-to-russian.csv')


def christmas_bundle(game):
    path = game / CHRISTMAS_BUNDLE
    if path.is_file():
        return path
    if any(path.parent.glob('christmasdlc_*.bundle')):
        raise ValueError('The Christmas DLC files do not match the supported build. Verify game files in Steam.')
    return None


@contextmanager
def lock(directory):
    directory.mkdir(exist_ok=True)
    with (directory / 'lock').open('a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError('Another installer is working on this installation.') from error
        yield


def read_record(state, checksum):
    record = state / f'{checksum}.json'
    if not record.exists():
        return None
    data = json.loads(record.read_bytes())
    if (data.get('original') not in (CATALOG_SHA, PREVIOUS_CATALOG_SHA) or data.get('catalog') != checksum
            or not HASH.fullmatch(data.get('translation', ''))):
        raise ValueError('The installer record is invalid. Verify game files in Steam.')
    files = data.get('files', {})
    if not isinstance(files, dict) or any(
        not FILE_NAME.fullmatch(name) or not HASH.fullmatch(digest) for name, digest in files.items()
    ):
        raise ValueError('The installer record contains invalid bundle names or checksums.')
    parts = {FILE_NAME.fullmatch(name)[1] for name in files}
    required = set(PARTS.values())
    if (len(parts) != len(files) or parts not in (required, required | {'christmas'})
            or (data['original'] == PREVIOUS_CATALOG_SHA and parts != required)):
        raise ValueError('The installer record contains an unexpected bundle set.')
    return data


def cleanup(state, bundle_dir, active=None):
    skipped = []
    for file in state.glob('*.json'):
        if file.stem == active or not HASH.fullmatch(file.stem):
            continue
        try:
            record = read_record(state, file.stem)
        except (OSError, ValueError):
            skipped.append(file.name)
            continue
        complete = True
        for name, checksum in record['files'].items():
            bundle = bundle_dir / name
            try:
                if not bundle.exists():
                    continue
                if same_file(bundle, checksum):
                    bundle.unlink()
                    continue
            except OSError:
                pass
            skipped.append(name)
            complete = False
        if complete:
            try:
                file.unlink()
            except OSError:
                skipped.append(file.name)
    return ' Files that could not be cleaned up: ' + ', '.join(skipped) if skipped else ''


def _stock_catalog(current, state, checksum, record):
    if checksum == CATALOG_SHA:
        return current
    if record is not None and record['original'] == CATALOG_SHA:
        snapshot = state / 'catalog.original.bin'
        if same_file(snapshot, CATALOG_SHA):
            return snapshot.read_bytes()
        raise ValueError('The original catalog backup is missing. Verify game files in Steam.')
    raise ValueError(f'Unsupported or modified game catalog. This installer supports Steam build {BUILD}. '
                     'Verify game files in Steam if you already have that build.')


def status(directory):
    game = game_directory(directory)
    aa = game / AA
    catalog = aa / 'catalog.bin'
    checksum = fingerprint(catalog.read_bytes())
    if checksum == CATALOG_SHA:
        scope = 'Christmas DLC detected.' if christmas_bundle(game) else 'Main game only.'
        return f'Clean Steam build {BUILD}. {scope}'
    record = read_record(aa / STATE, checksum)
    if record is None or record['original'] != CATALOG_SHA:
        return f'Unrecognized catalog. This installer supports Steam build {BUILD}.'
    if all(same_file(aa / 'StandaloneWindows64' / name, value) for name, value in record['files'].items()):
        has_christmas = bool(christmas_bundle(game))
        if has_christmas != any(name.startswith('scawy-ru-christmas-') for name in record['files']):
            return 'Russian is installed. Install again to synchronize the Christmas DLC translation.'
        scope = 'Main game and Christmas DLC.' if has_christmas else 'Main game only.'
        return f'Russian is installed. {scope}'
    return 'Russian is installed with missing or changed bundles. Install again to repair.'


def install(directory):
    game = game_directory(directory)
    aa = game / AA
    bundle_dir = aa / 'StandaloneWindows64'
    state = aa / STATE
    catalog = aa / 'catalog.bin'
    ensure_game_closed()
    # Avoid creating installer state for an unsupported catalog.
    current = catalog.read_bytes()
    checksum = fingerprint(current)
    _stock_catalog(current, state, checksum, read_record(state, checksum))
    with lock(state):
        current = catalog.read_bytes()
        checksum = fingerprint(current)
        old = read_record(state, checksum)
        original = _stock_catalog(current, state, checksum, old)
        translation = translation_file().read_bytes()
        christmas_source = christmas_bundle(game)
        christmas_data = christmas_translation_file().read_bytes() if christmas_source else None
        scope = ' Includes Christmas DLC.' if christmas_source else ''
        release = fingerprint(translation + b'\0' + christmas_data if christmas_data is not None else translation)
        if old and old['translation'] == release and all(
            same_file(bundle_dir / name, expected) for name, expected in old['files'].items()
        ):
            note = cleanup(state, bundle_dir, active=checksum)
            return 'Already installed. Select Русский in the game settings.' + scope + note

        patched, files = build_patch(bundle_dir, original, translation, christmas_source, christmas_data)
        new_digest = fingerprint(patched)
        record = {'original': CATALOG_SHA, 'catalog': new_digest, 'translation': release,
                  'files': {name: fingerprint(data) for name, data in files.items()}}
        if not same_file(state / 'catalog.original.bin', CATALOG_SHA):
            replace(state / 'catalog.original.bin', original)
        # Record the new generation before writing it. If interrupted before the
        # catalog swap, the previous catalog still has all its dependencies.
        replace(state / f'{new_digest}.json', (json.dumps(record, indent=2) + '\n').encode())
        for name, data in files.items():
            replace(bundle_dir / name, data)
        ensure_game_closed()
        if not same_file(catalog, checksum):
            raise ValueError('The catalog changed during installation. Try again after Steam finishes updating.')
        replace(catalog, patched)
        note = cleanup(state, bundle_dir, active=new_digest)
        return 'Russian installed. Select Русский in the game settings.' + scope + note


def uninstall(directory):
    game = game_directory(directory)
    aa = game / AA
    state = aa / STATE
    catalog = aa / 'catalog.bin'
    ensure_game_closed()
    if not state.is_dir():
        return 'No translation from this installer is installed.'
    with lock(state):
        current = catalog.read_bytes()
        checksum = fingerprint(current)
        old = read_record(state, checksum)
        language_reset = False
        if checksum != CATALOG_SHA:
            if old is None:
                raise ValueError('The catalog was changed externally. Use Verify in Steam before removing this patch.')
            original = _stock_catalog(current, state, checksum, old)
            if not same_file(catalog, checksum):
                raise ValueError('The catalog changed during removal.')
            ensure_game_closed()
            # Keep the saved language valid even if the catalog write fails.
            language_reset = reset_russian_language(game)
            replace(catalog, original)
        elif same_file(state / 'catalog.original.bin', CATALOG_SHA):
            # Repair a stale Russian selection left by an earlier uninstaller.
            language_reset = reset_russian_language(game)
        note = cleanup(state, aa / 'StandaloneWindows64')
        message = 'Russian removed. The original Steam catalog is active.'
        if language_reset:
            message += ' The game language was set to English.'
        return message + note
