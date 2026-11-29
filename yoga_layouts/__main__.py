"""Dispatch graphical, setup, and command-line entry points."""
import argparse
import json
import sys

from .i18n import _
from .plasma import PanelSession, atomic_json, config_dir
from .profiles import PROFILES, current_profile
from .transaction import Transactions

SIMPLE_COMMANDS = ('menu', 'tray', 'configure', 'status', 'keep', 'undo')
PROFILE_COMMANDS = ('plan', 'apply')


class HelpFormatter(argparse.HelpFormatter):
    """Localize the usage heading without changing argparse's wrapping rules."""

    def _format_usage(self, usage, actions, groups, prefix=None):
        """Supply an app-catalog heading instead of the system argparse heading."""
        return super()._format_usage(usage, actions, groups, _('Usage:') + ' ' if prefix is None else prefix)


class Parser(argparse.ArgumentParser):
    """Use the app catalog for help headings, options and error summaries."""

    def __init__(self, *args, **kwargs):
        """Apply the same language choices to the main parser and its subcommands."""
        super().__init__(*args, **kwargs, formatter_class=HelpFormatter, add_help=False)
        self._positionals.title = _('Arguments')
        self._optionals.title = _('Options')
        self.add_argument('-h', '--help', action='help', help=_('Show this help and exit.'))

    def error(self, message):
        """Report a localized summary and preserve argparse's exact diagnostic."""
        self.print_usage(sys.stderr)
        self.exit(2, _('Invalid command or arguments: {details}').format(details=message) + '\n')


def main():
    """Parse the requested action and run it against the shared layout backend.

    Open the chooser when no action is given. Setup saves the panel pair only
    after verifying the stacked layout; apply starts a provisional change.
    Runtime errors are reported on stderr with a nonzero exit status.
    """
    parser = Parser(prog='yoga-layout', description=_('Choose a display layout manually.'))
    visible = '{' + ','.join(SIMPLE_COMMANDS + PROFILE_COMMANDS) + '}'
    sub = parser.add_subparsers(dest='action', title=_('Commands'), metavar=visible)
    for command in SIMPLE_COMMANDS:
        sub.add_parser(command)
    for command in PROFILE_COMMANDS:
        sub.add_parser(command).add_argument('profile', choices=PROFILES)
    sub.add_parser('_watch').add_argument('token')
    args = parser.parse_args()
    action = args.action or 'menu'
    try:
        if action in ('menu', 'tray'):
            from .ui import run
            return run(action == 'tray')
        if action == 'configure':
            backend = PanelSession(calibration_required=False)
            if current_profile(backend.snapshot()) != 'stacked':
                # Translators: {command} is a literal shell command.
                raise RuntimeError(_('Switch to a working stacked layout before running {command}.')
                                   .format(command='./yoga-layout configure'))
            atomic_json(config_dir() / 'hardware.json', backend.ids)
            print(_('Display pair saved locally. The display layout was not changed.'))
            return 0
        manager = Transactions(PanelSession())
        if action == 'status':
            profile, pending = manager.status()
            print(json.dumps({'profile': profile, 'pending': pending is not None}))
        elif action == 'plan':
            print(json.dumps(manager.plan(args.profile), ensure_ascii=False, indent=2))
        elif action == 'apply':
            msg = manager.preview(args.profile)
            # Translators: {keep} and {undo} are literal shell commands.
            print(_('Preview active. Run {keep} to keep it or {undo} to restore the previous layout.')
                  .format(keep='./yoga-layout keep', undo='./yoga-layout undo') if msg else _('This layout is already active.'))
        elif action in ('keep', 'undo'):
            print(_('Done.') if manager.decide(action == 'keep') else _('No pending preview.'))
        elif action == '_watch':
            manager.watch(args.token)
        return 0
    except Exception as exc:
        print(f"{_('Yoga Book Layouts')}: {exc}", file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
