"""Test confirmation and rollback without a compositor or a real clock."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from test_profiles import initial
from yoga_layouts.profiles import target
from yoga_layouts.transaction import Transactions, WINDOW


class MemoryBackend:
    """Store the selected layout in memory instead of applying it to displays."""

    def __init__(self):
        """Start with the synthetic stacked layout used by the profile tests."""
        self.state = initial()

    def snapshot(self):
        """Return the latest state stored by the in-memory backend."""
        return self.state

    def apply(self, state):
        """Replace the in-memory state without performing desktop operations."""
        self.state = state


class TransactionTest(unittest.TestCase):
    """Exercise transactions using temporary state and a controlled deadline."""

    def setUp(self):
        """Create an isolated state directory and stub out watchdog startup."""
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.backend = MemoryBackend()
        self.now = 1000
        self.spawn = Mock()
        self.transactions = Transactions(self.backend, Path(self.dir.name), lambda: self.now, self.spawn)

    def test_compare_view_is_read_only(self):
        """Plan a change without updating the backend or starting a watchdog."""
        self.transactions.plan('book')
        self.assertEqual(self.backend.state, initial())
        self.assertIsNone(self.transactions.read())
        self.spawn.assert_not_called()

    def test_unconfirmed_change_returns_to_previous_after_ten_seconds(self):
        """Refuse early expiry and restore the saved state at the ten-second mark."""
        msg = self.transactions.preview('tent-top')
        self.assertEqual(self.backend.state, target(initial(), 'tent-top'))
        self.now += 9
        self.assertFalse(self.transactions.decide(False, msg['token'], expired=True))
        self.now += 1
        self.assertTrue(self.transactions.decide(False, msg['token'], expired=True))
        self.assertEqual(self.backend.state, initial())
        self.assertIsNone(self.transactions.read())

    def test_watchdog_restores_a_previous_presentation_after_a_book_preview(self):
        """Restore the actual previous mirror layout rather than a fixed default."""
        presentation = target(initial(), 'tent-mirror')
        self.backend.state = presentation
        msg = self.transactions.preview('book')
        self.assertEqual(self.backend.state, target(initial(), 'book'))
        self.now += WINDOW
        self.assertTrue(self.transactions.decide(False, msg['token'], expired=True))
        self.assertEqual(self.backend.state, presentation)

    def test_confirmation_prevents_old_watchdog_from_undoing(self):
        """Keep a confirmed layout even when its former watchdog reaches the deadline."""
        msg = self.transactions.preview('book')
        self.assertTrue(self.transactions.decide(True, msg['token']))
        self.now += WINDOW
        self.assertFalse(self.transactions.decide(False, msg['token'], expired=True))
        self.assertEqual(self.backend.state, target(initial(), 'book'))

    def test_new_transition_does_not_overwrite_pending_one(self):
        """Reject concurrent previews without replacing the pending record."""
        msg = self.transactions.preview('book')
        with self.assertRaises(RuntimeError):
            self.transactions.preview('tent-base')
        self.assertEqual(self.transactions.read()['token'], msg['token'])

    def test_no_writes_if_rollback_helper_cannot_start(self):
        """Do not apply a layout when starting the watchdog raises an error."""
        self.spawn.side_effect = OSError('blocked')
        with self.assertRaises(OSError):
            self.transactions.preview('book')
        self.assertEqual(self.backend.state, initial())
        self.assertIsNone(self.transactions.read())
