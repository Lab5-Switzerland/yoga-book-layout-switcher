"""Extract, build, and verify the GNU gettext catalogs for the app."""
import argparse
import ast
from collections import Counter
from gettext import GNUTranslations
from pathlib import Path
from string import Formatter
import subprocess
from tempfile import TemporaryDirectory

from yoga_layouts.i18n import DOMAIN, LOCALE_DIR, LOCALES

ROOT = Path(__file__).resolve().parents[1]
PO = ROOT / 'po'
POT = PO / f'{DOMAIN}.pot'
HEADER = '''# English source messages for Yoga Book Layout Switcher.
msgid ""
msgstr ""
"Project-Id-Version: Yoga Book Layout Switcher\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"

'''


def app_sources():
    """List the source paths from which the public message IDs are extracted."""
    return [Path('install-desktop.py'), *(p.relative_to(ROOT) for p in sorted((ROOT / 'yoga_layouts').glob('*.py')))]


def template(sources):
    """Generate a reproducible POT without machine paths or translator identity."""
    messages = subprocess.check_output([
        'xgettext', '--language=Python', '--from-code=UTF-8', '--no-wrap',
        '--omit-header', '--add-comments=Translators:', '--keyword=_',
        '--output=-', *[str(path) for path in sources],
    ], cwd=ROOT, encoding='utf-8')
    return HEADER + messages


def source_messages(sources):
    """Collect literal gettext calls independently of the xgettext extractor."""
    messages = set()
    for path in sources:
        tree = ast.parse((ROOT / path).read_bytes(), filename=str(path))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == '_'):
                continue
            if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                raise ValueError(f'{path}:{node.lineno}: gettext needs a single literal message')
            messages.add(node.args[0].value)
    return messages


def placeholders(text):
    """Count named format fields so translations can reorder but not drop them."""
    return Counter(name for _, name, _, _ in Formatter().parse(text) if name is not None)


def compile_one(lang, temporary, messages, *, check):
    """Compile a PO, then enforce coverage and Python placeholder integrity."""
    path = temporary / f'{lang}.mo'
    subprocess.run(['msgfmt', '--check', '--check-format', '--no-hash', '-o', str(path), str(PO / f'{lang}.po')],
                   check=True)
    with path.open('rb') as stream:
        translation = GNUTranslations(stream)
    # Inspect the compiled entries, not fallback lookups, to detect missing translations.
    actual = {key: text for key, text in vars(translation)['_catalog'].items() if key}
    missing, obsolete = messages - actual.keys(), actual.keys() - messages
    if missing or obsolete:
        raise ValueError(f'{lang}: missing or fuzzy: {sorted(missing)!r}; obsolete: {sorted(obsolete)!r}')
    if translation.info().get('language') != lang:
        raise ValueError(f'{lang}: the catalog header must declare the same language')
    for english, localized in actual.items():
        if placeholders(english) != placeholders(localized):
            raise ValueError(f'{lang}: format placeholders changed for {english!r}')
    keywords = translation.gettext('Yoga;Layout;Display;Book;Tent;')
    if not keywords.startswith('Yoga;') or not keywords.endswith(';') or any(not k.strip() for k in keywords[:-1].split(';')):
        raise ValueError(f'{lang}: desktop keywords must be a semicolon-separated list beginning with Yoga')
    for msg in ('Yoga Book Layouts', 'Yoga Book Layouts (Tray)', 'Choose stacked, book or tent mode',
                'Yoga;Layout;Display;Book;Tent;'):
        if any(char in translation.gettext(msg) for char in '\n\r\\'):
            raise ValueError(f'{lang}: invalid desktop-entry value for {msg!r}')
    target = LOCALE_DIR / lang / 'LC_MESSAGES' / f'{DOMAIN}.mo'
    blob = path.read_bytes()
    if check:
        if not target.is_file() or target.read_bytes() != blob:
            raise ValueError(f'{lang}: the bundled MO is missing or stale; rebuild the catalogs')
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)


def main():
    """Refresh the POT or build and verify the catalogs from an app checkout."""
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--extract', action='store_true', help='Refresh the POT and exit.')
    actions.add_argument('--check', action='store_true', help='Verify the POT and all bundled MOs without writing.')
    args = parser.parse_args()
    sources = app_sources()
    if args.extract:
        PO.mkdir(parents=True, exist_ok=True)
        POT.write_text(template(sources), encoding='utf-8')
        print(POT.relative_to(ROOT))
        return
    if args.check and POT.read_text(encoding='utf-8') != template(sources):
        raise SystemExit('The POT is stale; run with --extract and update the catalogs.')
    messages = source_messages(sources)
    with TemporaryDirectory(prefix='yoga-book-i18n-') as work:
        for lang in LOCALES:
            compile_one(lang, Path(work), messages, check=args.check)
    print(f'{"Verified" if args.check else "Built"} {len(LOCALES)} catalogs with {len(messages)} messages each.')


if __name__ == '__main__':
    main()
