"""Read and extend the known Unity Addressables 2.9 binary catalog."""

from collections import defaultdict
from hashlib import md5
import struct
import zlib

from UnityPy.helpers.CompressionHelper import decompress_lz4

NONE = 0xffffffff
DYNAMIC = 0x40000000
UNICODE = 0x80000000
MASK = 0x3fffffff


class Catalog:
    def __init__(self, data):
        self.data = bytearray(data)
        self.records = {}
        self.aliases = defaultdict(list)
        key_array, = self.numbers(8)
        for key_id, set_id in struct.iter_unpack('<II', self.value(key_array)):
            type_id, object_id = self.numbers(key_id, 2)
            if self.string(self.numbers(type_id, 2)[1], '.') != 'System.String':
                raise ValueError('Unsupported Addressables catalog key type.')
            string_id, sep = struct.unpack_from('<IH', self.data, object_id)
            key = self.string(string_id, chr(sep))
            if key in self.records:
                raise ValueError('Duplicate catalog key.')
            self.records[key] = (key_id, set_id)
            for location in self.array(set_id):
                self.aliases[location].append(key)
            self.string_class = type_id

    def numbers(self, offset, count=1):
        return struct.unpack_from(f'<{count}I', self.data, offset)

    def value(self, offset):
        size, = self.numbers(offset - 4)
        if offset + size > len(self.data):
            raise ValueError('Truncated Addressables catalog record.')
        return self.data[offset:offset + size]

    def array(self, offset):
        if offset == NONE:
            return ()
        return tuple(x[0] for x in struct.iter_unpack('<I', self.value(offset)))

    def string(self, offset, separator='\0'):
        if offset == NONE:
            return None
        if offset & DYNAMIC:
            parts = []
            while offset != NONE:
                piece, offset = self.numbers(offset & MASK, 2)
                parts.append(self.string(piece))
            return separator.join(reversed(parts))
        encoding = 'utf-16-le' if offset & UNICODE else 'ascii'
        return self.value(offset & MASK).decode(encoding)

    def locations(self, key):
        return self.array(self.records[key][1])

    def append(self, buffer):
        offset = len(self.data)
        self.data.extend(buffer)
        return offset

    def store(self, *numbers):
        return self.append(struct.pack(f'<{len(numbers)}I', *numbers))

    def store_array(self, numbers):
        self.store(4 * len(numbers))
        return self.store(*numbers)

    def store_string(self, value):
        flag = 0 if value.isascii() else UNICODE
        raw = value.encode('utf-16-le' if flag else 'ascii')
        self.store(len(raw))
        return self.append(raw) | flag

    def finish(self, additions):
        keys = []
        for key, (key_id, set_id) in self.records.items():
            if key in additions:
                set_id = self.store_array([*self.array(set_id), *additions[key]])
            keys.extend((key_id, set_id))
        for key, locs in additions.items():
            if key not in self.records:
                info = self.store(self.store_string(key), 0)
                keys.extend((self.store(self.string_class, info), self.store_array(locs)))
        struct.pack_into('<I', self.data, 8, self.store_array(keys))
        return bytes(self.data)


def bundle_crc(data):
    header = data.index(b'\0', data.index(b'\0', 12) + 1) + 1
    file_size, packed_size, info_size, flags = struct.unpack_from('>QIII', data, header)
    if file_size != len(data) or flags & 63 != 3 or not flags & 0x200:
        raise ValueError('Unsupported UnityFS bundle layout.')
    info_start = (header + 35) & ~15
    info = decompress_lz4(data[info_start:info_start + packed_size], info_size)
    offset = (info_start + packed_size + 15) & ~15
    crc = 0
    for index in range(struct.unpack_from('>I', info, 16)[0]):
        size, packed, compression = struct.unpack_from('>IIH', info, 20 + 10 * index)
        mode = compression & 63
        if mode not in (0, 2, 3):
            raise ValueError('Unsupported UnityFS compression.')
        block = data[offset:offset + packed]
        unpacked = decompress_lz4(block, size) if mode else block
        if len(unpacked) != size:
            raise ValueError('Truncated UnityFS bundle.')
        crc = zlib.crc32(unpacked, crc)
        offset += packed
    if offset != len(data):
        raise ValueError('Invalid UnityFS bundle length.')
    return crc


def extend_catalog(original, replacements, asset_paths):
    catalog = Catalog(original)
    additions = defaultdict(list)
    relocated = {}
    for position in catalog.aliases:
        _, internal, provider, deps, dep_hash, extra, resource = catalog.numbers(position, 7)
        path = catalog.string(internal, '/')
        leaf = path.rsplit('\\', 1)[-1]
        if leaf not in replacements or not catalog.string(provider, '.').endswith('.AssetBundleProvider'):
            continue
        source, filename, data = replacements[leaf]
        serializer, old_options = catalog.numbers(extra, 2)
        _, _, crc, size, common = catalog.numbers(old_options, 5)
        old_data = source.read_bytes()
        # Steam's Christmas bundle disables CRC checking. The patch builder
        # verifies its SHA-256 separately before cloning it.
        if len(old_data) != size or (crc and bundle_crc(old_data) != crc):
            raise ValueError(f'Steam bundle differs from the catalog: {leaf}. Verify game files in Steam.')
        options = catalog.store(catalog.append(md5(data).digest()), catalog.store_string(filename),
                                bundle_crc(data), len(data), common)
        wrapped = catalog.store(serializer, options)
        new_path = '{UnityEngine.AddressableAssets.Addressables.RuntimePath}\\StandaloneWindows64\\' + filename
        new_position = catalog.store(catalog.store_string(filename), catalog.store_string(new_path),
                                     provider, deps, dep_hash, wrapped, resource)
        relocated[position] = new_position
        additions[filename].append(new_position)
    if len(relocated) != len(replacements):
        raise ValueError('Could not resolve all source bundle locations.')

    matched = set()
    for position, aliases in catalog.aliases.items():
        old_name, internal, provider, deps, dep_hash, extra, resource = catalog.numbers(position, 7)
        path = catalog.string(internal, '/')
        if path not in asset_paths or not catalog.string(provider, '.').endswith('.BundledAssetProvider'):
            continue
        dependencies = catalog.array(deps)
        if sum(dep in relocated for dep in dependencies) != 1:
            raise ValueError(f'Could not resolve bundle dependency for {path}.')
        new_deps = catalog.store_array([relocated.get(dep, dep) for dep in dependencies])
        classname = catalog.string(catalog.numbers(resource, 2)[1], '.')
        if classname == 'UnityEngine.Localization.Locale':
            name, labels = 'Russian', ['Locale', 'Russian']
        else:
            name = catalog.string(old_name, '/')
            if not name.endswith('_en') or 'Locale-en' not in aliases:
                raise ValueError(f'Unexpected localization asset: {path}.')
            name = name.removesuffix('_en') + '_ru'
            labels = [name, 'Locale-ru']
            if 'Preload' in aliases:
                labels.append('Preload')
        new_position = catalog.store(catalog.store_string(name), catalog.store_string(asset_paths[path]),
                                     provider, new_deps, dep_hash, extra, resource)
        for label in labels:
            additions[label].append(new_position)
        matched.add(path)
    if matched != asset_paths.keys():
        raise ValueError('Could not resolve all Russian assets in the catalog.')
    result = catalog.finish(additions)
    readback = Catalog(result)
    if not all(readback.locations(key)[:len(catalog.locations(key))] == catalog.locations(key)
               for key in catalog.records):
        raise ValueError('Catalog rewrote an original location.')
    if (len(readback.locations('Locale-ru')) != len(asset_paths) - 1
            or len(readback.locations('Locale')) != len(catalog.locations('Locale')) + 1):
        raise ValueError('The Russian locale is incomplete.')
    return result
