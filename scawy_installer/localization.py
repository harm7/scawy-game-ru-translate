"""Build a Russian locale using a player's original Unity assets."""

import csv
from hashlib import md5, sha256
import io
from pathlib import Path
import re
from uuid import uuid4

import UnityPy

from .catalog import extend_catalog

BUILD = '27675280'
CATALOG_SHA = 'e8a780a01aa33e5e6438c3d2490d29388e6d0d8ae48242721191ad5e4672fd0a'
PREVIOUS_CATALOG_SHA = '3be81d4e6a9092403627bb38910fbab491d3639e552532c7a9f020ba1c41d1eb'
LOCALES = 'localization-locales_assets_all.bundle'
ASSET_TABLE = 'localization-asset-tables-english(en)_assets_all.bundle'
ENGLISH = ('localization-string-tables-english(en)_assets_all.bundle',
           'localization-string-tables-english_assets_all.bundle')
PARTS = {LOCALES: 'locales', ASSET_TABLE: 'assets', ENGLISH[0]: 'strings-1', ENGLISH[1]: 'strings-2'}
CHRISTMAS_BUNDLE = Path('DLC/Christmas/christmasdlc_assets_all_03e56a50f127ff627da3274f3a573e3c.bundle')
CHRISTMAS_SHA = 'edd9dc9083fed40042867f76b1721d747b15a3298dd2dcbb0258b6ded2a85f9d'
FILE_NAME = re.compile(r'scawy-ru-(locales|assets|strings-[12]|christmas)-[0-9a-f]{32}\.bundle\Z')
TOKENS = re.compile(r'</?[A-Za-z][^<>\r\n]*>|\{[^{}\r\n]+\}|<3|\r\n|\r|\n')
HEADER = ['table', 'id', 'key', 'english', 'russian']


def read_translation(content, *, christmas=False):
    # Unity stores these strings with LF, including line breaks inside quoted CSV fields.
    reader = csv.DictReader(io.StringIO(content.decode('utf-8-sig'), newline=None), strict=True)
    if reader.fieldnames != HEADER:
        raise ValueError('Translation CSV has unexpected columns.')
    rows = {}
    for row in reader:
        entry_id = row['id'] or ''
        if (None in row or None in row.values() or not re.fullmatch(r'-?[0-9]+', entry_id)
                or not row['table'] or not row['russian']):
            raise ValueError(f'Invalid translation row at CSV line {reader.line_num}.')
        identity = row['table'], int(entry_id)
        if identity in rows:
            raise ValueError(f'Duplicate table and ID: {identity}.')
        if TOKENS.findall(row['english']) != TOKENS.findall(row['russian']):
            raise ValueError(f'Markup, placeholders or line breaks differ for {identity}.')
        rows[identity] = row
    count, tables = (1361, 6) if christmas else (1170, 21)
    if (len(rows) != count or len({name for name, _ in rows}) != tables
            or any(name.startswith('Xmas_') != christmas for name, _ in rows)):
        raise ValueError(f'Translation CSV must cover all {count:,} strings across {tables} tables.')
    return rows


def behaviours(env):
    return (obj for obj in env.objects if obj.type.name == 'MonoBehaviour')


def relocalize_path(path):
    if path.endswith('Ukrainian (uk).asset'):
        return path.removesuffix('Ukrainian (uk).asset') + 'Russian (ru).asset'
    if not path.endswith('_en.asset'):
        raise ValueError(f'Unexpected Unity asset path: {path}.')
    return path.removesuffix('_en.asset') + '_ru.asset'


def clone(source, part, filename, shared, remaining):
    env = UnityPy.load(str(source))
    bundle = env.file
    if len(bundle.files) != 1:
        raise ValueError(f'Unexpected UnityFS contents in {source}.')
    original_cab, serialized = next(iter(bundle.files.items()))
    new_cab = 'CAB-' + md5((original_cab + filename).encode()).hexdigest()
    bundle.files = {new_cab: serialized}
    serialized.name = new_cab
    container = next(obj for obj in env.objects if obj.type.name == 'AssetBundle')
    structure = container.read_typetree()
    kept = set()
    expected = {}

    for obj in list(behaviours(env)):
        item = obj.read_typetree()
        if part == 'locales':
            if item['m_Identifier']['m_Code'] != 'uk':
                del serialized.objects[obj.path_id]
                continue
            if item['m_Metadata']['m_Items'] or item['references']['RefIds']:
                raise ValueError('Unexpected locale metadata.')
            item['m_Identifier']['m_Code'] = 'ru'
            item['m_LocaleName'] = 'Русский'
            item['m_Name'] = 'Russian (ru)'
        else:
            if part == 'christmas' and item['m_LocaleId']['m_Code'] != 'en':
                del serialized.objects[obj.path_id]
                continue
            if item['m_LocaleId']['m_Code'] != 'en' or not item['m_Name'].endswith('_en'):
                raise ValueError('Unexpected English table identity.')
            item['m_LocaleId']['m_Code'] = 'ru'
            item['m_Name'] = item['m_Name'].removesuffix('_en') + '_ru'
            if part in ('strings-1', 'strings-2', 'christmas'):
                collection = shared[item['m_SharedData']['m_PathID']]
                name = collection['m_TableCollectionName']
                keys = {row['m_Id']: row['m_Key'] for row in collection['m_Entries']}
                values = []
                for row in item['m_TableData']:
                    entry_id = row['m_Id']
                    identity = name, entry_id
                    translation = remaining.pop(identity, None)
                    key = keys.get(entry_id, '')
                    if (translation is None or translation['english'] != row['m_Localized']
                            or translation['key'].rstrip('\n') != key.rstrip('\n')):
                        raise ValueError(f'Translation CSV does not match source entry {identity}.')
                    row['m_Localized'] = translation['russian']
                    values.append((entry_id, translation['russian']))
                expected[obj.path_id] = values
            elif item['m_TableData']:
                raise ValueError('Unexpected localized asset table entries.')
        obj.save_typetree(item)
        kept.add(obj.path_id)

    paths = {}
    assets = []
    preloads = []
    for path, entry in structure['m_Container']:
        if entry['asset']['m_PathID'] not in kept:
            continue
        start = entry['preloadIndex']
        deps = structure['m_PreloadTable'][start:start + entry['preloadSize']]
        if any(not dep['m_FileID'] and dep['m_PathID'] not in kept for dep in deps):
            raise ValueError(f'Unexpected internal dependency for {path}.')
        entry['preloadIndex'] = len(preloads)
        preloads.extend(deps)
        paths[path] = relocalize_path(path)
        assets.append((paths[path], entry))
    if len(paths) != len(kept):
        raise ValueError(f'Unity bundle has missing container entries: {source}.')
    structure.update(m_PreloadTable=preloads, m_Container=assets, m_Name=filename, m_AssetBundleName=filename)
    container.save_typetree(structure)
    packed = bundle.save(packer='original')
    readback = UnityPy.load(packed)
    if list(readback.file.files) != [new_cab] or {o.path_id for o in behaviours(readback)} != kept:
        raise ValueError(f'Bundle readback failed: {filename}.')
    for obj in behaviours(readback):
        if obj.path_id in expected:
            records = obj.read_typetree()['m_TableData']
            if [(row['m_Id'], row['m_Localized']) for row in records] != expected[obj.path_id]:
                raise ValueError(f'Russian text did not survive bundle serialization: {filename}.')
    return packed, paths


def build_patch(folder, catalog, csv_data, christmas_source=None, christmas_data=None):
    remaining = read_translation(csv_data)
    sources = {folder / source: part for source, part in PARTS.items()}
    if christmas_source is not None:
        if sha256(christmas_source.read_bytes()).hexdigest() != CHRISTMAS_SHA:
            raise ValueError('The Christmas DLC bundle differs from the supported build. Verify game files in Steam.')
        remaining.update(read_translation(christmas_data, christmas=True))
        sources[christmas_source] = 'christmas'
    shared_file = folder / 'localization-assets-shared_assets_all.bundle'
    shared = {obj.path_id: obj.read_typetree() for obj in behaviours(UnityPy.load(str(shared_file)))}
    generation = uuid4().hex
    replacements = {}
    paths = {}
    for source, part in sources.items():
        name = f'scawy-ru-{part}-{generation}.bundle'
        data, asset_paths = clone(source, part, name, shared, remaining)
        replacements[source.name] = source, name, data
        if paths.keys() & asset_paths.keys():
            raise ValueError('Duplicate localization asset paths.')
        paths.update(asset_paths)
    if remaining or len(paths) != (29 if christmas_source is not None else 23):
        raise ValueError('Some translation entries could not be matched to installed assets.')
    return extend_catalog(catalog, replacements, paths), {name: data for _, name, data in replacements.values()}
