import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import scawy_installer.installer as installer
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
        self.assertEqual(len(rows), 1140)


if __name__ == '__main__':
    unittest.main()
