"""Preview/confirm/rollback shared by the launcher, tray and command line."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from .i18n import _
from .plasma import atomic_json, config_dir
from .profiles import State, commands, current_profile, target, validate

WINDOW = 10


class Transactions:
    """Coordinate a single pending layout preview across all entry points."""

    def __init__(self, backend, directory=None, clock=time.time, spawn=None):
        """Use a display backend and optional state directory, clock, and launcher.

        The injected clock and launcher let tests exercise timeout behavior
        without waiting or spawning a watchdog in the real desktop session.
        """
        self.backend = backend
        self.directory = Path(directory) if directory else config_dir()
        self.pending = self.directory / 'pending.json'
        self.clock = clock
        self.spawn = spawn or self.start_watchdog

    @contextmanager
    def lock(self):
        """Hold the user-local lock while starting or resolving a preview."""
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.directory / 'transaction.lock').open('a') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def read(self):
        """Return the saved preview record, or None if no record exists."""
        try:
            return json.loads(self.pending.read_text())
        except FileNotFoundError:
            return None

    def start_watchdog(self, token):
        """Launch a rollback worker that can outlive the tray or menu process.

        Load the worker from this checkout and send its output to the local
        rollback log. The token limits it to the preview it was started for.
        """
        src = Path(__file__).resolve().parents[1]
        log = self.directory / 'rollback.log'
        with log.open('a') as stream:
            subprocess.Popen([sys.executable, '-B', '-m', 'yoga_layouts', '_watch', token],
                             cwd=src, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=stream, stderr=stream)

    def status(self):
        """Return the recognized live profile and the pending preview record."""
        return current_profile(self.backend.snapshot()), self.read()

    def plan(self, profile):
        """Describe the display commands and input changes without applying them."""
        old = self.backend.snapshot()
        new = target(old, profile)
        return {'kscreen': commands(old.panels, new.panels),
                'inputs': {k: v for k, v in new.inputs.items() if v != old.inputs[k]}}

    def preview(self, profile):
        """Apply a preset provisionally and return its token and deadline.

        Return None for a no-op. Save the previous state and launch the
        watchdog before applying changes. Refuse a second pending preview
        and attempt to restore the previous state if applying the new one fails.
        """
        with self.lock():
            if self.read():
                raise RuntimeError(_('A layout preview is waiting for confirmation. Keep or undo it before changing layouts.'))
            old = self.backend.snapshot()
            new = target(old, profile)
            if not commands(old.panels, new.panels) and old.inputs == new.inputs:
                return None
            msg = dict(token=uuid.uuid4().hex, expires=self.clock() + WINDOW,
                       previous=old.to_json(), profile=profile)
            atomic_json(self.pending, msg)
            try:
                self.spawn(msg['token'])
            except Exception:
                self.pending.unlink()
                raise
            try:
                self.backend.apply(new)
            except Exception as change:
                try:
                    self.rollback(msg)
                except Exception as rollback:
                    raise RuntimeError(_('Layout change failed: {change}; rollback failed: {rollback}')
                                       .format(change=change, rollback=rollback)) from change
                raise
            return msg

    def rollback(self, msg):
        """Restore the saved state and remove the preview record on success.

        The caller must hold the transaction lock so a rollback cannot race
        with a new preview or confirmation.
        """
        state = State.from_json(msg['previous'])
        validate(state)
        self.backend.apply(state)
        self.pending.unlink(missing_ok=True)

    def decide(self, keep, token=None, *, expired=False):
        """Resolve a pending preview, keeping it only before the deadline.

        A supplied token must match the current preview. With expired=True,
        act only at or after its deadline. Return False if nothing was resolved.
        """
        with self.lock():
            msg = self.read()
            if not msg or (token is not None and token != msg['token']):
                return False
            if expired and self.clock() < msg['expires']:
                return False
            if keep and self.clock() < msg['expires']:
                self.pending.unlink()
            else:
                self.rollback(msg)
            return True

    def watch(self, token):
        """Wait for this preview's deadline and roll it back if still pending."""
        msg = self.read()
        if msg and msg['token'] == token:
            time.sleep(max(0, msg['expires'] - self.clock()))
            self.decide(False, token, expired=True)
