import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import scawy_installer.installer as installer
import scawy_installer.player_prefs as player_prefs
from scawy_installer.localization import read_translation
from scawy_installer.steam import AA, APP_ID, EXE, discover

STOCK = b'original catalog'
STOCK_SHA = hashlib.sha256(STOCK).hexdigest()
BUILT = b'localized catalog'
NAMES = {f'scawy-ru-{part}-{"0" * 32}.bundle': part.encode()
         for part in ('locales', 'assets', 'strings-1', 'strings-2')}


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.library = Path(self.tmp.name)
        self.game = self.library / 'steamapps/common/Scawy Game'
        self.aa = self.game / AA
        self.bundles = self.aa / 'StandaloneWindows64'
        self.bundles.mkdir(parents=True)
        (self.game / EXE).touch()
        (self.aa / 'catalog.bin').write_bytes(STOCK)
        (self.bundles / 'ukrainian.bundle').write_bytes(b'Ukrainian')

    def test_bundle_lifecycle(self):
        with (patch.object(installer, 'CATALOG_SHA', STOCK_SHA),
              patch.object(installer, 'ensure_game_closed'),
              patch.object(installer, 'reset_russian_language', return_value=False),
              patch.object(installer, 'build_patch', return_value=(BUILT, NAMES)) as build):
            self.assertIn('Clean', installer.status(self.game))
            self.assertIn('installed', installer.install(self.game))
            self.assertEqual((self.aa / 'catalog.bin').read_bytes(), BUILT)
            self.assertEqual((self.bundles / 'ukrainian.bundle').read_bytes(), b'Ukrainian')
            self.assertIn('Already installed', installer.install(self.game))
            build.assert_called_once()
            self.assertIn('removed', installer.uninstall(self.game))
            self.assertEqual((self.aa / 'catalog.bin').read_bytes(), STOCK)
            self.assertEqual({p.name for p in self.bundles.iterdir()}, {'ukrainian.bundle'})
            self.assertIn('removed', installer.uninstall(self.game))

    def test_uninstall_resets_only_russian_wine_language(self):
        prefix = self.library / 'steamapps' / 'compatdata' / APP_ID / 'pfx'
        prefix.mkdir(parents=True)
        registry = prefix / 'user.reg'
        save = prefix / 'drive_c/save_1.json'
        save.parent.mkdir()
        save.write_bytes(b'untouched save')

        def wine_registry(language):
            settings = b'{ "languageCode": "' + language + b'", "vibration": true }\0'
            split = settings.index(language) + 1
            binary = settings[:split].hex(',') + ',\\\n  ' + settings[split:].hex(',')
            return (
                b'WINE REGISTRY Version 2\n\n[Software\\\\Another Game] 1\n'
                b'"Game.Settings_h2981671968"=hex:72,75\n\n'
                b'[Software\\\\SwyTapp\\\\The Scariest Game Ever] 2\n#time=123\n' +
                b'"Game.Settings_h2981671968"=hex:' + binary.encode() +
                b'\n"Another value"=dword:00000001\n'
            )

        with (patch.object(installer, 'CATALOG_SHA', STOCK_SHA),
              patch.object(installer, 'ensure_game_closed'),
              patch.object(installer, 'build_patch', return_value=(BUILT, NAMES)),
              patch.object(player_prefs, 'os', SimpleNamespace(name='posix')),
              patch.object(player_prefs, 'ensure_prefix_closed') as check_prefix):
            for original, expected in ((b'ru', b'en'), (b'uk', b'uk')):
                with self.subTest(language=original):
                    registry.write_bytes(wine_registry(original))
                    before = registry.stat()
                    installer.install(self.game)
                    message = installer.uninstall(self.game)
                    self.assertEqual('set to English' in message, original == b'ru')
                    self.assertEqual(registry.read_bytes(), wine_registry(expected))
                    self.assertEqual((self.aa / 'catalog.bin').read_bytes(), STOCK)
                    self.assertEqual(save.read_bytes(), b'untouched save')
                    if original == expected:
                        self.assertEqual(registry.stat().st_mtime_ns, before.st_mtime_ns)
            check_prefix.assert_called_once_with(prefix.resolve())

    def test_adding_christmas_rebuilds_existing_base_installation(self):
        christmas = self.game / installer.CHRISTMAS_BUNDLE
        christmas_files = {name.replace('0' * 32, '2' * 32): content for name, content in NAMES.items()}
        christmas_files[f'scawy-ru-christmas-{"2" * 32}.bundle'] = b'Christmas'
        old_names = {name.replace('0' * 32, '1' * 32): content for name, content in NAMES.items()}
        state = self.aa / installer.STATE
        state.mkdir()
        stale = hashlib.sha256(b'old catalog').hexdigest()
        (state / f'{stale}.json').write_text(json.dumps({
            'original': installer.PREVIOUS_CATALOG_SHA, 'catalog': stale,
            'translation': hashlib.sha256(b'old translation').hexdigest(),
            'files': {name: hashlib.sha256(data).hexdigest() for name, data in old_names.items()},
        }))
        for name, data in old_names.items():
            (self.bundles / name).write_bytes(data)
        with (patch.object(installer, 'CATALOG_SHA', STOCK_SHA),
              patch.object(installer, 'ensure_game_closed'),
              patch.object(installer, 'reset_russian_language', return_value=False),
              patch.object(installer, 'build_patch', side_effect=[(BUILT, NAMES), (b'Christmas catalog', christmas_files)]) as build):
            self.assertIn('installed', installer.install(self.game))
            self.assertFalse(any((self.bundles / name).exists() for name in old_names))
            christmas.parent.mkdir(parents=True)
            christmas.write_bytes(b'stock Christmas bundle')
            self.assertIn('synchronize', installer.status(self.game))
            self.assertIn('installed', installer.install(self.game))
            self.assertIn('Christmas DLC', installer.status(self.game))
            self.assertIn('Includes Christmas DLC', installer.install(self.game))
            self.assertEqual(build.call_count, 2)
            self.assertIn('removed', installer.uninstall(self.game))
            self.assertEqual(christmas.read_bytes(), b'stock Christmas bundle')
            self.assertEqual({p.name for p in self.bundles.iterdir()}, {'ukrainian.bundle'})

    def test_windows_uninstall_preserves_the_registry_value_type(self):
        winreg = SimpleNamespace(
            HKEY_CURRENT_USER=1, KEY_QUERY_VALUE=2, KEY_SET_VALUE=4,
            REG_BINARY=3, REG_SZ=1, OpenKey=MagicMock(), QueryValueEx=MagicMock(),
            SetValueEx=MagicMock(),
        )
        key = winreg.OpenKey.return_value
        with patch.dict(sys.modules, {'winreg': winreg}):
            for kind, value, expected in (
                (winreg.REG_BINARY, b'{"languageCode":"ru","x":1}\0', b'{"languageCode":"en","x":1}\0'),
                (winreg.REG_SZ, '{"languageCode":"ru","x":1}', '{"languageCode":"en","x":1}'),
            ):
                with self.subTest(kind=kind):
                    winreg.QueryValueEx.return_value = value, kind
                    self.assertTrue(player_prefs._reset_windows_language())
                    winreg.SetValueEx.assert_called_with(key, player_prefs.SETTINGS_VALUE, 0, kind, expected)
            winreg.SetValueEx.reset_mock()
            winreg.QueryValueEx.return_value = b'{"languageCode":"uk"}\0', winreg.REG_BINARY
            self.assertFalse(player_prefs._reset_windows_language())
            winreg.SetValueEx.assert_not_called()

    def test_unknown_catalog_is_untouched(self):
        with (patch.object(installer, 'ensure_game_closed'),
              self.assertRaisesRegex(ValueError, 'Unsupported')):
            installer.install(self.game)
        self.assertEqual((self.aa / 'catalog.bin').read_bytes(), STOCK)
        self.assertFalse((self.aa / installer.STATE).exists())

    def test_interrupted_bundle_write_keeps_original_catalog(self):
        replace = installer.replace

        def fail_one(path, content):
            if path.name.startswith('scawy-ru-assets-'):
                raise OSError('simulated write failure')
            replace(path, content)

        with (patch.object(installer, 'CATALOG_SHA', STOCK_SHA),
              patch.object(installer, 'ensure_game_closed'),
              patch.object(installer, 'reset_russian_language', return_value=False),
              patch.object(installer, 'build_patch', return_value=(BUILT, NAMES)),
              patch.object(installer, 'replace', side_effect=fail_one)):
            with self.assertRaises(OSError):
                installer.install(self.game)
            self.assertEqual((self.aa / 'catalog.bin').read_bytes(), STOCK)
            self.assertIn('removed', installer.uninstall(self.game))
            self.assertEqual({p.name for p in self.bundles.iterdir()}, {'ukrainian.bundle'})

    def test_detects_a_secondary_library(self):
        primary = self.library / 'primary'
        steamapps = primary / 'steamapps'
        steamapps.mkdir(parents=True)
        path = str(self.library).replace('\\', '\\\\')
        (steamapps / 'libraryfolders.vdf').write_text(
            f'"libraryfolders"\n{{\n"1"\n{{\n"path" "{path}"\n}}\n}}\n'
        )
        (self.library / 'steamapps' / f'appmanifest_{APP_ID}.acf').write_text(
            f'"AppState"\n{{\n"appid" "{APP_ID}"\n"installdir" "Scawy Game"\n}}\n'
        )
        with patch('scawy_installer.steam._steam_roots', return_value=[primary]):
            self.assertEqual(discover(), [self.game.resolve()])

    def test_translation_is_complete(self):
        rows = read_translation(installer.translation_file().read_bytes())
        christmas = read_translation(installer.christmas_translation_file().read_bytes(), christmas=True)
        self.assertEqual(len(rows), 1170)
        self.assertEqual(len(christmas), 1361)

    def test_translation_accepts_windows_line_endings(self):
        for path, christmas in ((installer.translation_file(), False),
                                (installer.christmas_translation_file(), True)):
            with self.subTest(csv=path.name):
                content = path.read_bytes()
                self.assertNotIn(b'\r', content)
                windows_content = content.replace(b'\n', b'\r\n')
                self.assertEqual(read_translation(windows_content, christmas=christmas),
                                 read_translation(content, christmas=christmas))


if __name__ == '__main__':
    unittest.main()
