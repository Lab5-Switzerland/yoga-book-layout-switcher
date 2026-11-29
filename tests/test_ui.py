"""Exercise the Qt chooser and tray artwork without changing real displays."""
import os
import time
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from yoga_layouts.transaction import WINDOW
from yoga_layouts.ui import LayoutDialog, run, tray_icon


class ChooserTest(unittest.TestCase):
    """Check what the chooser displays and requests from an isolated backend."""

    @classmethod
    def setUpClass(cls):
        """Reuse or create the QApplication shared by the widget tests."""
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        """Open a chooser in stacked mode with a stubbed transaction manager."""
        language = patch.dict(os.environ, {'LANGUAGE': 'en'})
        language.start()
        self.addCleanup(language.stop)
        self.backend = Mock()
        self.backend.status.return_value = ('stacked', None)
        self.backend.preview.return_value = None
        self.dialog = LayoutDialog(lambda: self.backend)
        self.dialog.open_dialog()
        self.addCleanup(self.dialog.close)
        self.qt.processEvents()

    def test_opening_and_zelt_submenu_are_read_only(self):
        """Leave stacked mode selected until a concrete tent action is chosen."""
        self.backend.preview.assert_not_called()
        QTest.mouseClick(self.dialog.choices['tent'], Qt.MouseButton.LeftButton)
        self.qt.processEvents()
        self.backend.preview.assert_not_called()
        self.assertTrue(self.dialog.choices['stacked'].isChecked())
        self.assertFalse(self.dialog.choices['tent'].isChecked())
        self.dialog.sides.actions()[1].trigger()
        self.backend.preview.assert_called_once_with('tent-base')

    def test_tent_has_explicit_presentation_choice(self):
        """Offer mirroring as a separate action alongside the two tent sides."""
        self.dialog.choose('tent')
        self.backend.preview.assert_not_called()
        self.assertEqual(len(self.dialog.sides.actions()), 3)
        self.assertIn('mirror', self.dialog.sides.actions()[2].text().lower())
        self.dialog.sides.actions()[2].trigger()
        self.backend.preview.assert_called_once_with('tent-mirror')

    def test_opening_book_does_not_switch_until_side_is_chosen(self):
        """Wait for a book rotation choice before requesting a preview."""
        QTest.mouseClick(self.dialog.choices['book'], Qt.MouseButton.LeftButton)
        self.qt.processEvents()
        self.assertTrue(self.dialog.choices['stacked'].isChecked())
        self.backend.preview.assert_not_called()
        self.dialog.books.actions()[1].trigger()
        self.backend.preview.assert_called_once_with('book-right')

    def test_book_menu_uses_rotation_labels(self):
        """Show both rotation directions without referring to the case or its weight."""
        self.assertEqual([action.text() for action in self.dialog.books.actions()],
                         ['Rotated left', 'Rotated right'])

    def test_shortcut_2_opens_book_choices_without_switching(self):
        """Open the book submenu with the keyboard while leaving the layout alone."""
        self.dialog.activateWindow()
        self.qt.processEvents()
        QTest.keyClick(self.dialog, Qt.Key.Key_2)
        self.qt.processEvents()
        self.assertTrue(self.dialog.books.isVisible())
        self.backend.preview.assert_not_called()
        self.dialog.books.actions()[0].trigger()
        self.backend.preview.assert_called_once_with('book')

    def test_active_right_book_variant_marks_parent_and_exact_side(self):
        """Identify the live book group and its active rotation in the chooser."""
        self.backend.status.return_value = ('book-right', None)
        self.dialog.refresh()
        self.assertTrue(self.dialog.choices['book'].isChecked())
        self.assertFalse(self.dialog.books.actions()[0].isChecked())
        self.assertTrue(self.dialog.books.actions()[1].isChecked())
        self.assertIn('Book mode · Rotated right', self.dialog.state.text())

    def test_confirmation_passes_exact_transaction_token(self):
        """Confirm the exact preview shown rather than whatever is pending later."""
        message = {'token': 'test', 'expires': time.time() + WINDOW}
        self.backend.status.return_value = ('book', message)
        self.backend.read.return_value = message
        self.dialog.refresh()
        self.backend.status.return_value = ('book', None)
        QTest.mouseClick(self.dialog.keep, Qt.MouseButton.LeftButton)
        self.backend.decide.assert_called_once_with(True, 'test')

    def test_tray_icon_uses_text_color_and_updates_with_palette(self):
        """Render the icon in the current palette and redraw it on a theme change."""
        def palette(color):
            """Create a palette with a controlled foreground color for the test."""
            result = QPalette()
            result.setColor(QPalette.ColorRole.WindowText, QColor(color))
            return result

        def opaque_colors(icon):
            """Collect solid pixel colors, ignoring transparency and edge blending."""
            image = icon.pixmap(22, 22).toImage()
            return {pixel.name() for x in range(image.width()) for y in range(image.height())
                    if (pixel := image.pixelColor(x, y)).alpha() == 255}

        with (patch('yoga_layouts.ui.QApplication') as app,
              patch('yoga_layouts.ui.QSystemTrayIcon') as tray,
              patch('yoga_layouts.ui.QLockFile'),
              patch.dict(os.environ, {'XDG_RUNTIME_DIR': '/unused-in-test'})):
            app.return_value.palette.return_value = palette('#fcfcfc')
            run(tray_mode=True)
            self.assertEqual(opaque_colors(tray.call_args.args[0]), {'#fcfcfc'})
            callback = app.return_value.paletteChanged.connect.call_args.args[0]
            callback(palette('#232629'))
            self.assertEqual(opaque_colors(tray.return_value.setIcon.call_args.args[0]), {'#232629'})

    def test_tray_icon_has_a_single_screen_and_stand(self):
        """Sample the tray glyph to check for one empty monitor with a stand."""
        image = tray_icon(QPalette()).pixmap(22, 22).toImage()
        self.assertGreater(max(image.pixelColor(11, y).alpha() for y in (3, 4)), 128)  # screen outline
        self.assertEqual(image.pixelColor(11, 9).alpha(), 0)  # empty screen
        self.assertGreater(image.pixelColor(11, 16).alpha(), 128)  # centered stand
        self.assertGreater(image.pixelColor(8, 18).alpha(), 128)  # foot
        self.assertEqual(image.pixelColor(3, 18).alpha(), 0)  # foot is narrower than screen
