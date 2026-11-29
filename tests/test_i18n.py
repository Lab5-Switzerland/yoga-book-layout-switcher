"""Exercise English fallback and real GNU message catalogs with the launcher."""
import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]


class LanguageTest(unittest.TestCase):
    """Verify that shell locale settings affect messages, not the CLI syntax."""

    def help(self, **locale):
        """Run launcher help in a process with only the requested locale variables."""
        env = {key: value for key, value in os.environ.items()
               if key not in {'LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG'}}
        return subprocess.check_output([ROOT / 'yoga-layout', '--help'], cwd=ROOT,
                                       env=env | locale, encoding='utf-8', timeout=10)

    def test_english_fallback(self):
        """Show English with no message locale or with an unsupported one."""
        for locale in ({}, {'LANG': 'C.UTF-8'}, {'LC_MESSAGES': 'zz_ZZ.UTF-8'}):
            with self.subTest(locale=locale):
                self.assertIn('Choose a display layout manually.', self.help(**locale))

    def test_german_catalog_for_swiss_locale(self):
        """Load the German catalog for Swiss German without changing command names."""
        output = self.help(LANG='de_CH.UTF-8')
        self.assertIn('Bildschirmlayout manuell wählen.', output)
        self.assertIn('Optionen:', output)
        self.assertIn('configure', output)

    def test_language_preferences_and_explicit_english(self):
        """Use LANGUAGE in order, falling back to English when it is preferred."""
        self.assertIn('Bildschirmlayout manuell wählen.',
                      self.help(LANGUAGE='zz:de:fr', LC_ALL='en_GB.UTF-8'))
        self.assertIn('Choose a display layout manually.',
                      self.help(LANGUAGE='en:de', LC_ALL='de_CH.UTF-8'))

    def test_chinese_script_variants_and_the_norwegian_alias(self):
        """Use the right Chinese script and support the generic Norwegian locale."""
        self.assertIn('手动选择显示布局。', self.help(LANGUAGE='zh-Hans-SG'))
        self.assertIn('手動選擇顯示器配置。', self.help(LANGUAGE='zh_HK.UTF-8'))
        self.assertIn('Velg skjermoppsett manuelt.', self.help(LANGUAGE='no_NO.UTF-8'))

    def test_chooser_translates_without_changing_the_profile_ids(self):
        """Open a translated book submenu and request the same stable profile ID."""
        from yoga_layouts.ui import LayoutDialog

        qt = QApplication.instance() or QApplication([])
        manager = Mock()
        manager.status.return_value = ('book-right', None)
        manager.preview.return_value = None
        with patch.dict(os.environ, {'LANGUAGE': 'en'}):
            english = LayoutDialog(lambda: manager)
            self.assertEqual(english.choices['book'].accessibleName(), 'Book mode')
            english.close()
        with patch.dict(os.environ, {'LANGUAGE': 'de'}):
            dialog = LayoutDialog(lambda: manager)
            dialog.manager = manager
            dialog.refresh()
            self.assertEqual(dialog.choices['book'].accessibleName(), 'Buchmodus')
            self.assertIn('Buchmodus ·', dialog.state.text())
            self.assertEqual(dialog.books.actions()[1].text(), 'Nach rechts gedreht')
            dialog.books.actions()[1].trigger()
            manager.preview.assert_called_once_with('book-right')
            qt.processEvents()
            dialog.close()

    def test_desktop_metadata_has_an_english_base_and_localized_keys(self):
        """Keep the unqualified desktop fields English under a German session."""
        spec = spec_from_file_location('desktop_installer', ROOT / 'install-desktop.py')
        assert spec and spec.loader
        installer = module_from_spec(spec)
        spec.loader.exec_module(installer)
        with patch.dict(os.environ, {'LANGUAGE': 'de_CH'}):
            menu = installer.localized_desktop_strings(tray=False)
            tray = installer.localized_desktop_strings(tray=True)
        self.assertIn('Name=Yoga Book Layouts\n', menu)
        self.assertIn('Name[de]=Yoga Book – Layout\n', menu)
        self.assertIn('Comment[zh_HK]=', menu)
        self.assertIn('Keywords[fr]=Yoga;', menu)
        self.assertIn('Name[de]=Yoga Book – Layout (Tray)\n', tray)

    def test_every_catalog_can_render_a_confirmation(self):
        """Exercise the localized dialog and interpolated countdown for every catalog."""
        from yoga_layouts.i18n import LOCALES, catalog
        from yoga_layouts.ui import LayoutDialog

        qt = QApplication.instance() or QApplication([])
        message = {'token': 'test-preview', 'expires': 1010}
        manager = Mock()
        manager.status.return_value = ('tent-mirror', message)
        manager.read.return_value = message
        for lang in ('en', *LOCALES):
            with self.subTest(lang=lang), patch.dict(os.environ, {'LANGUAGE': lang}):
                tr = catalog((lang,)).gettext
                with patch('yoga_layouts.ui.time.time', return_value=1000):
                    dialog = LayoutDialog(lambda: manager)
                    dialog.manager = manager
                    dialog.refresh()
                try:
                    label = tr('Tent mode') + ' · ' + tr('Presentation')
                    self.assertEqual(dialog.state.text(), tr('Active: {profile} (manual selection)').format(profile=label))
                    self.assertEqual(dialog.keep.text(), tr('Keep'))
                    self.assertEqual(dialog.note.text(),
                                     tr('Keep this layout? The previous layout returns in {seconds} s.').format(seconds=10))
                    if lang != 'en':
                        self.assertNotEqual(dialog.keep.text(), 'Keep')
                finally:
                    dialog.timer.stop()
                    dialog.close()
                qt.processEvents()
