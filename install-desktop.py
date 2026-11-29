#!/usr/bin/python3
"""Install the two user-level desktop entries from this checkout."""
import os
from pathlib import Path
import subprocess
import sys

from yoga_layouts.i18n import DESKTOP_LOCALES, _, catalog

APP = 'io.github.yogabook.Layouts'


def path_for(var, default):
    """Resolve an XDG base directory or its fallback relative to the home directory."""
    return Path(os.environ.get(var) or Path.home() / default)


def exec_path(path):
    """Quote a launcher path as one desktop-entry Exec argument.

    Accept paths with spaces, but reject characters that would require
    additional escaping or could be interpreted as desktop-entry field codes.
    """
    text = str(path)
    if any(c in text for c in '\n\r%\\"$`'):
        raise ValueError(_('The source path contains characters not supported in desktop entries.'))
    return f'"{text}"'


def desktop_fields(_, tray):
    """Return the freedesktop fields using the supplied gettext function."""
    if tray:
        return {'Name': _('Yoga Book Layouts (Tray)')}
    return {
        'Name': _('Yoga Book Layouts'),
        'Comment': _('Choose stacked, book or tent mode'),
        # Translators: Keep Yoga and the semicolon separator, including the last semicolon.
        'Keywords': _('Yoga;Layout;Display;Book;Tent;'),
    }


def localized_desktop_strings(*, tray):
    """Render English base fields and every available localized variant.

    The active language at install time must not determine the base fields.
    Plasma picks the appropriate keys when displaying the entries later.
    """
    base = desktop_fields(catalog(()).gettext, tray)
    lines = [f'{key}={value}\n' for key, value in base.items()]
    for locale, lang in sorted(DESKTOP_LOCALES.items()):
        fields = desktop_fields(catalog((lang,)).gettext, tray)
        lines.extend(f'{key}[{locale}]={value}\n' for key, value in fields.items() if value != base[key])
    return ''.join(lines)


def main():
    """Install or remove the app launcher and Plasma tray autostart entry.

    Work only in the invoking user's directories and leave unrelated entries
    untouched. The shortcuts point into this checkout; no code is copied and
    no display settings are changed.
    """
    if os.geteuid() == 0:
        raise ValueError(_('Do not run the installer with sudo.'))
    launcher = Path(__file__).resolve().with_name('yoga-layout')
    if not os.access(launcher, os.X_OK):
        raise ValueError(_('Run {command} first.').format(command='chmod u+x yoga-layout'))
    run = exec_path(launcher)
    manifest = path_for('XDG_DATA_HOME', '.local/share') / 'applications' / (APP + '.desktop')
    startup = path_for('XDG_CONFIG_HOME', '.config') / 'autostart' / (APP + '.desktop')
    marker = 'X-YogaBook-Layouts-Managed=true'
    common = f'''[Desktop Entry]\nVersion=1.0\nType=Application\nIcon=video-display\nTerminal=false\n{marker}\n'''
    orders = {
        manifest: common + localized_desktop_strings(tray=False) + f'Exec={run} menu\nCategories=Utility;\n',
        startup: common + localized_desktop_strings(tray=True) + f'Exec={run} tray\nOnlyShowIn=KDE;\nNoDisplay=true\n',
    }
    remove = sys.argv[1:] == ['--uninstall']
    if sys.argv[1:] and not remove:
        raise ValueError(_('The only supported option is {option}.').format(option='--uninstall'))
    for file in orders:
        if file.exists() and marker not in file.read_text(encoding='utf-8'):
            raise ValueError(_('Refusing to overwrite an unrelated file: {path}').format(path=file))
    for file, content in orders.items():
        if remove:
            file.unlink(missing_ok=True)
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content, encoding='utf-8')
        print((_('Removed: {path}') if remove else _('Installed: {path}')).format(path=file))
    try:
        subprocess.run(['kbuildsycoca6', '--noincremental'], check=False, timeout=9,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
