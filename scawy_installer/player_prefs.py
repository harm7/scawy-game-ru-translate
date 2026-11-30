"""Reset the game's saved language before removing the Russian locale."""

import json
import os
import re

from .files import replace
from .steam import ensure_prefix_closed, game_prefix

REGISTRY_KEY = r'Software\SwyTapp\The Scariest Game Ever'
SETTINGS_VALUE = 'Game.Settings_h2981671968'
RUSSIAN_LANGUAGE = re.compile(rb'"languageCode"\s*:\s*"(ru)"')
WINE_SECTION = re.compile(
    rb'^\[' + re.escape(REGISTRY_KEY.replace('\\', '\\\\').encode()) +
    rb'\][^\r\n]*\r?\n(.*?)(?=^\[|\Z)', re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
WINE_VALUE = re.compile(
    rb'^"' + re.escape(SETTINGS_VALUE.encode()) + rb'"=([^\r\n]*(?:\r?\n[ \t]+[^\r\n]*)*)',
    re.MULTILINE | re.IGNORECASE,
)
INVALID_SETTINGS = 'Could not read the saved game language. Select English in the game before removing Russian.'


def _russian_offset(settings):
    try:
        data = json.loads(settings.rstrip(b'\0'))
    except ValueError as error:
        raise ValueError(INVALID_SETTINGS) from error
    if not isinstance(data, dict):
        raise ValueError(INVALID_SETTINGS)
    if data.get('languageCode') != 'ru':
        return None
    matches = list(RUSSIAN_LANGUAGE.finditer(settings))
    if len(matches) != 1:
        raise ValueError(INVALID_SETTINGS)
    offset = matches[0].start(1)
    # Confirm the replacement changed only the top-level language.
    updated = settings[:offset] + b'en' + settings[offset + 2:]
    if json.loads(updated.rstrip(b'\0')) != {**data, 'languageCode': 'en'}:
        raise ValueError(INVALID_SETTINGS)
    return offset


def _reset_windows_language():
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY_KEY, 0,
                             winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE)
    except FileNotFoundError:
        return False
    with key:
        try:
            value, kind = winreg.QueryValueEx(key, SETTINGS_VALUE)
        except FileNotFoundError:
            return False
        if kind == winreg.REG_SZ:
            settings = value.encode('utf-8')
        elif kind == winreg.REG_BINARY:
            settings = value
        else:
            raise ValueError(INVALID_SETTINGS)
        offset = _russian_offset(settings)
        if offset is None:
            return False
        updated = settings[:offset] + b'en' + settings[offset + 2:]
        winreg.SetValueEx(key, SETTINGS_VALUE, 0, kind,
                          updated.decode('utf-8') if kind == winreg.REG_SZ else updated)
        return True


def _updated_wine_registry(source):
    section = WINE_SECTION.search(source)
    if section is None or (value := WINE_VALUE.search(section[1])) is None:
        return source
    serialized = value[1]
    # Wine wraps REG_BINARY across lines. Preserve the wrapping and every byte
    # outside the two hex tokens for the language code.
    binary = re.fullmatch(rb'hex:([0-9a-f]{2}(?:,(?:\\\r?\n[ \t]*)?[0-9a-f]{2})*)',
                          serialized, re.IGNORECASE)
    if binary is None:
        raise ValueError(INVALID_SETTINGS)
    tokens = list(re.finditer(rb'[0-9a-f]{2}', binary[1], re.IGNORECASE))
    settings = bytes.fromhex(b''.join(token[0] for token in tokens).decode('ascii'))
    offset = _russian_offset(settings)
    if offset is None:
        return source
    start = section.start(1) + value.start(1) + binary.start(1)
    first = start + tokens[offset].start()
    second = start + tokens[offset + 1].start()
    return source[:first] + b'65' + source[first + 2:second] + b'6e' + source[second + 2:]


def reset_russian_language(directory):
    if os.name == 'nt':
        return _reset_windows_language()
    prefix = game_prefix(directory)
    if prefix is None:
        return False
    registry = (prefix / 'user.reg').resolve()
    try:
        source = registry.read_bytes()
    except FileNotFoundError:
        return False
    updated = _updated_wine_registry(source)
    if updated == source:
        return False
    ensure_prefix_closed(prefix)
    if registry.read_bytes() != source:
        raise ValueError('Wine settings changed during removal. Close the Wine prefix and try again.')
    replace(registry, updated)
    return True
