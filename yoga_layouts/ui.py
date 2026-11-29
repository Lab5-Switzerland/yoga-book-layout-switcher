"""Native Qt selector and optional System Tray launcher."""
import os
import sys
import time
from pathlib import Path

from PyQt6.QtCore import QLineF, QLockFile, QRectF, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QIcon, QKeySequence, QPainter, QPalette, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMenu,
                              QPushButton, QSystemTrayIcon, QVBoxLayout)

from .i18n import _
from .plasma import PanelSession
from .transaction import Transactions


def book_labels():
    """Name the two book variants relative to the stacked primary display."""
    # Translators: These are completed rotations, not commands to flip the image.
    return {'book': _('Rotated left'), 'book-right': _('Rotated right')}


def profile_label(profile):
    """Translate a stable backend ID for the active-layout indicator."""
    if profile == 'stacked':
        return _('Stacked')
    if profile in ('book', 'book-right'):
        return f"{_('Book mode')} · {book_labels()[profile]}"
    variant = {'tent-top': _('Upper display'), 'tent-base': _('Lower display'),
               'tent-mirror': _('Presentation')}.get(profile)
    return f"{_('Tent mode')} · {variant}" if variant else _('Custom')


def glyph(kind, palette=None):
    """Draw the stacked, book, or tent symbol for a chooser row.

    Use the button text color when given a palette. Without one, use the
    accent color for the standalone window icon.
    """
    px = QPixmap(44, 44)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = palette.color(QPalette.ColorRole.ButtonText) if palette else QColor('#449084')
    painter.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    if kind == 'stacked':
        for y in (6, 24):
            painter.drawRoundedRect(QRectF(7, y, 30, 13), 2, 2)
    elif kind == 'book':
        for x in (6, 24):
            painter.drawRoundedRect(QRectF(x, 7, 13, 30), 2, 2)
    else:
        painter.drawLine(6, 35, 22, 9)
        painter.drawLine(22, 9, 38, 35)
        painter.drawLine(10, 35, 34, 35)
    painter.end()
    return px


def tray_icon(palette):
    """Draw a monitor outline in the current text color at several tray sizes."""
    icon = QIcon()
    for size in (16, 22, 32, 44):
        px = QPixmap(size, size)
        px.fill(Qt.GlobalColor.transparent)
        painter = QPainter(px)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 22, size / 22)
        painter.setPen(QPen(palette.color(QPalette.ColorRole.WindowText), 1.5,
                            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawRoundedRect(QRectF(2.75, 3.75, 16.5, 10.5), 1.5, 1.5)
        painter.drawLine(QLineF(11, 14.25, 11, 18.25))
        painter.drawLine(QLineF(6.75, 18.25, 15.25, 18.25))
        painter.end()
        icon.addPixmap(px)
    return icon


class ModeRow(QPushButton):
    """Present a layout choice with an icon, description, and shortcut hint."""

    def __init__(self, name, description, key, kind):
        """Build one accessible, checkable row whose entire surface is clickable."""
        super().__init__()
        self.setAccessibleName(name)
        self.setCheckable(True)
        self.setMinimumHeight(66)
        self.setStyleSheet('''QPushButton {border: 1px solid palette(mid); border-radius: 6px;}
            QPushButton:hover, QPushButton:checked {border-color:palette(highlight);}
            QPushButton:checked {background:palette(alternate-base);}
            QPushButton:focus {border: 2px solid palette(highlight);}''')
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 6, 10, 6)
        icon = QLabel()
        icon.setPixmap(glyph(kind, self.palette()))
        text = QVBoxLayout()
        text.setSpacing(2)
        title = QLabel(name)
        title.setWordWrap(True)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        subtitle = QLabel(description)
        subtitle.setWordWrap(True)
        text.addWidget(title)
        text.addWidget(subtitle)
        badge = QLabel(key)
        badge.setStyleSheet('padding: 2px 6px; border: 1px solid palette(mid); border-radius: 3px;')
        for item in (icon, title, subtitle, badge):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(icon)
        row.addLayout(text, 1)
        row.addWidget(badge)

    def nextCheckState(self):
        """Keep clicks from changing the checkmark until backend readback."""
        pass


class LayoutDialog(QDialog):
    """Show the active preset, offer layout previews, and collect confirmation."""

    def __init__(self, backend_factory=None):
        """Build the chooser without opening a display session or changing outputs.

        Create the session on open. Tests can supply a backend factory to
        exercise the widgets without a live Plasma session.
        """
        super().__init__()
        self.factory = backend_factory or (lambda: Transactions(PanelSession()))
        title_text = _('Yoga Book Layouts')
        self.setWindowTitle(title_text)
        self.setWindowIcon(QIcon(glyph('stacked')))
        self.setMinimumWidth(385)
        self.resize(425, 365)
        self.manager = None
        self.owns = None
        self.started_token = None
        self.active = None
        self.choices = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 16, 17, 16)
        layout.setSpacing(7)
        header = QLabel(title_text)
        header.setWordWrap(True)
        font = header.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.24)
        header.setFont(font)
        self.state = QLabel()
        self.state.setWordWrap(True)
        layout.addWidget(header)
        layout.addWidget(self.state)
        for name, title, subtitle, key in (
                ('stacked', _('Stacked'), _('Two displays, one above the other'), '1'),
                ('book', _('Book mode'), _('Two portrait displays; choose a rotation'), '2'),
                ('tent', _('Tent mode'), _('Use one display or mirror both for a presentation'), '3')):
            button = ModeRow(title, subtitle, key, name)
            # Capture this row's name now; Qt calls the handlers after the loop.
            button.clicked.connect(lambda checked, which=name: self.choose(which))
            self.choices[name] = button
            layout.addWidget(button)
            QShortcut(QKeySequence(key), self).activated.connect(lambda which=name: self.choose(which))
        self.books = QMenu(self)
        self.book_actions = {}
        for key, label in book_labels().items():
            action = self.books.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, variant=key: self.use(variant))
            self.book_actions[key] = action
        self.sides = QMenu(self)
        self.sides.addAction(f"{_('Upper display')} (eDP-1)", lambda: self.use('tent-top'))
        self.sides.addAction(f"{_('Lower display')} (eDP-2)", lambda: self.use('tent-base'))
        self.sides.addAction(_('Mirror both displays (Presentation)'), lambda: self.use('tent-mirror'))
        self.note = QLabel(_('Click a layout or press 1, 2 or 3 in this window.'))
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.controls = QHBoxLayout()
        self.controls.addStretch()
        self.undo = QPushButton(_('Undo'))
        self.keep = QPushButton(_('Keep'))
        for button in (self.undo, self.keep):
            button.setAutoDefault(False)
            button.setMinimumHeight(36)
            self.controls.addWidget(button)
            button.hide()
        self.undo.clicked.connect(lambda: self.decide(False))
        self.keep.clicked.connect(lambda: self.decide(True))
        layout.addLayout(self.controls)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.tick)

    def open_dialog(self):
        """Refresh from a new backend connection and show the chooser."""
        try:
            self.manager = self.factory()
            self.refresh()
        except Exception as exc:
            self.manager = None
            self.show_error(exc)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def show_error(self, exc):
        """Display the failure and disable layout choices while it is unresolved."""
        self.state.setText(_('No change confirmed.'))
        self.note.setText(str(exc))
        for choice in self.choices.values():
            choice.setEnabled(False)

    def refresh(self):
        """Update the checkmarks and confirmation controls from backend state."""
        self.active, pending = self.manager.status()
        self.state.setText(_('Active: {profile} (manual selection)').format(profile=profile_label(self.active)))
        active_group = self.active.split('-', 1)[0] if self.active else None
        for key, button in self.choices.items():
            button.setChecked(key == active_group)
            button.setEnabled(not pending)
        for key, action in self.book_actions.items():
            action.setChecked(key == self.active)
        for button in (self.keep, self.undo):
            button.setVisible(bool(pending))
        if pending:
            self.owns = pending
            self.timer.start()
            self.tick()
        else:
            self.timer.stop()
            self.owns = None
            self.started_token = None
            self.note.setText(_('Click a layout or press 1, 2 or 3 in this window.'))

    def choose(self, profile):
        """Open a group submenu or preview a direct choice when none is pending."""
        if not self.manager or self.owns:
            return
        submenu = {'book': self.books, 'tent': self.sides}.get(profile)
        if submenu is None:
            self.use(profile)
        else:
            button = self.choices[profile]
            submenu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def use(self, profile):
        """Request a specific preview and remember its token for this dialog."""
        if not self.manager or self.owns:
            return
        try:
            self.owns = self.manager.preview(profile)
            self.started_token = self.owns['token'] if self.owns else None
            self.refresh()
        except Exception as exc:
            try:
                self.refresh()
                self.note.setText(str(exc))
            except Exception:
                self.show_error(exc)

    def tick(self):
        """Update the countdown or refresh after another process ends the preview.

        This timer changes only the UI. The independent watchdog handles
        timeout rollback even if the dialog no longer receives timer events.
        """
        if self.owns:
            try:
                if not self.manager.read():
                    self.refresh()
                    self.note.setText(_('Preview ended.'))
                    return
                left = max(0, int(self.owns['expires'] - time.time() + 0.99))
                # Translators: s is the unit symbol for seconds, including when {seconds} is 1.
                self.note.setText(_('Keep this layout? The previous layout returns in {seconds} s.').format(seconds=left))
            except Exception as exc:
                self.timer.stop()
                self.show_error(exc)

    def decide(self, keep):
        """Send a keep or undo decision for the preview shown in the dialog."""
        if self.owns:
            try:
                self.manager.decide(keep, self.owns['token'])
                self.refresh()
            except Exception as exc:
                self.show_error(exc)

    def cancel_own_preview(self):
        """Undo a pending preview only if this dialog started it."""
        if self.owns and self.owns['token'] == self.started_token:
            self.decide(False)

    def reject(self):
        """Cancel this dialog's preview before dismissing it, such as on Escape."""
        self.cancel_own_preview()
        super().reject()

    def closeEvent(self, event):
        """Cancel this dialog's preview before handling a window close event."""
        self.cancel_own_preview()
        super().closeEvent(event)


def run(tray_mode):
    """Run a standalone chooser or a single persistent tray icon.

    In menu mode, closing the chooser ends the process. Tray mode keeps the
    event loop running, prevents duplicate tray instances, and recolors the
    icon when the application's palette changes.
    """
    app = QApplication([sys.argv[0]])
    app.setApplicationName(_('Yoga Book Layouts'))
    app.setDesktopFileName('io.github.yogabook.Layouts')
    app.setQuitOnLastWindowClosed(not tray_mode)
    dialog = LayoutDialog()
    if not tray_mode:
        dialog.open_dialog()
        return app.exec()
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    lock = QLockFile(str(runtime / 'yogabook-layouts-tray.lock'))
    if not lock.tryLock(0):
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        raise RuntimeError(_('The system tray is unavailable. Open the app from the application launcher instead.'))
    tray = QSystemTrayIcon(tray_icon(app.palette()))
    app.paletteChanged.connect(lambda palette: tray.setIcon(tray_icon(palette)))
    tray.setToolTip(f"{_('Yoga Book Layouts')} · {_('Click to choose a layout')}")
    menu = QMenu()
    menu.addAction(_('Choose a layout...'), dialog.open_dialog)
    menu.addAction(_('Quit'), lambda: (dialog.reject(), app.quit()))
    tray.setContextMenu(menu)
    # A primary click opens the chooser; the tray handles its own context menu.
    tray.activated.connect(lambda reason: dialog.open_dialog() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()
    return app.exec()
