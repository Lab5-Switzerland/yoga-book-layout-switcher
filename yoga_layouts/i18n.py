"""Load bundled GNU gettext catalogs without altering the process locale."""
import gettext
import os
from functools import lru_cache
from pathlib import Path

DOMAIN = 'yoga-book-layout-switcher'
LOCALE_DIR = Path(__file__).resolve().with_name('locale')
LOCALES = (
    'bg', 'cs', 'da', 'de', 'el', 'es', 'fi', 'fr', 'hi', 'hu', 'is', 'it',
    'ja', 'nb', 'nl', 'nn', 'pl', 'pt', 'ro', 'ru', 'sv', 'zh_CN', 'zh_TW',
)
# freedesktop locale keys are not the same as BCP 47 language tags.
DESKTOP_LOCALES = {key: key for key in LOCALES}
DESKTOP_LOCALES.update(no='nb', zh='zh_CN', zh_SG='zh_CN', zh_HK='zh_TW', zh_MO='zh_TW')


def locale_key(value):
    """Map a POSIX locale or BCP 47 tag to a bundled catalog or English.

    Strip encoding and modifier suffixes; keep the script distinction for
    Chinese. Return None for unsupported languages so the next preference can
    be tried. English needs no catalog: the message IDs are English.
    """
    name = value.strip().split('@', 1)[0].split('.', 1)[0].replace('-', '_').lower()
    language, *variants = name.split('_')
    if language in ('c', 'posix', 'en'):
        return 'en'
    if language == 'zh':
        if 'hans' in variants:
            return 'zh_CN'
        return 'zh_TW' if set(variants) & {'hant', 'tw', 'hk', 'mo'} else 'zh_CN'
    if language == 'no':
        return 'nn' if 'ny' in variants or value.lower().endswith('@nynorsk') else 'nb'
    return language if language in LOCALES else None


def preferred_catalogs():
    """Return the supported message preferences in gettext environment order.

    Stop at English rather than choosing a lower-priority translation. The
    locale does not have to be generated on the host to use its messages.
    """
    setting = next((os.environ[key] for key in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG')
                    if os.environ.get(key)), '')
    catalogs = []
    for value in setting.split(':'):
        key = locale_key(value)
        if key == 'en':
            break
        if key and key not in catalogs:
            catalogs.append(key)
    return tuple(catalogs)


@lru_cache(maxsize=32)
def catalog(languages):
    """Load the preferred catalogs once per language tuple, with English fallback."""
    return gettext.translation(DOMAIN, localedir=LOCALE_DIR, languages=languages,
                               fallback=True)


def _(message):
    """Translate one English source message for the current process preferences."""
    return catalog(preferred_catalogs()).gettext(message)
