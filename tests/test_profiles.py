"""Exercise layout planning and device checks without changing live outputs."""
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from yoga_layouts.profiles import Panel, State, target, commands, current_profile
from yoga_layouts.plasma import PanelSession, replication_sources


def setUpModule():
    """Use English for assertions about errors, regardless of the host locale."""
    language = patch.dict(os.environ, {'LANGUAGE': 'en'})
    language.start()
    unittest.addModuleCleanup(language.stop)


def initial():
    """Return a synthetic stacked layout with both sets of digitizers enabled."""
    return State({'eDP-1': Panel(True, 4, 0, 0, 2, 0, 1.65, 2880, 1800),
                  'eDP-2': Panel(True, 1, 0, 1091, 1, 1, 1.65, 2880, 1800)},
                 dict(top_touch=True, top_pen=True, base_touch=True, base_pen=True))


class DeviceDetectionTest(unittest.TestCase):
    """Check firmware identification separately from real hardware support."""

    def session(self, model, family=None, version=None, vendor='LENOVO', *, saved=None):
        """Build a session using temporary firmware fields and stubbed panel IDs."""
        with TemporaryDirectory() as directory:
            dmi = Path(directory)
            fields = dict(sys_vendor=vendor, product_name=model, product_family=family, product_version=version)
            for name, value in fields.items():
                if value is not None:
                    (dmi / name).write_text(value + '\n')
            if saved is not None:
                (dmi / 'hardware.json').write_text(saved)
            with (patch('yoga_layouts.plasma.DMI', dmi / 'product_name'),
                  patch('yoga_layouts.plasma.config_dir', return_value=dmi),
                  patch('yoga_layouts.plasma.os.geteuid', return_value=1000),
                  patch.dict(os.environ, {'WAYLAND_DISPLAY': 'wayland-test'}),
                  patch.dict(sys.modules, {'gi.repository': Mock()}),
                  patch.object(PanelSession, 'read_edids', return_value={'eDP-1': 'top', 'eDP-2': 'base'})):
                return PanelSession(calibration_required=saved is not None)

    def test_yoga_book_9_generations_are_not_blocked_by_the_machine_type(self):
        """Accept the family name on fixtures with different machine types."""
        for model, family in [('82YQ', 'Yoga Book 9 13IRU8'), ('83FF', 'Yoga Book 9 13IMU9'),
                              ('83KJ', 'Yoga Book 9i 14IAH10')]:
            with self.subTest(model=model):
                self.assertEqual(self.session(model, family).ids, {'eDP-1': 'top', 'eDP-2': 'base'})

    def test_model_identity_may_be_in_product_version_when_family_is_missing(self):
        """Use product_version as evidence when product_family is absent."""
        self.session('83KJ', version='Yoga Book 9 14IAH10')

    def test_similar_models_or_another_vendor_are_not_accepted(self):
        """Reject look-alike product names and firmware from a different vendor."""
        for model, family, vendor in [('83AA', 'Yoga 9i 2-in-1', 'LENOVO'),
                                       ('83BB', 'Yoga Book 90', 'LENOVO'),
                                       ('82YQ', 'Yoga Book 9', 'Not Lenovo')]:
            with self.subTest(model=model), self.assertRaisesRegex(RuntimeError, 'Yoga Book 9'):
                self.session(model, family, vendor=vendor)

    def test_new_generation_still_rejects_different_saved_edids(self):
        """Require the saved panel pair even when the model family is accepted."""
        with self.assertRaisesRegex(RuntimeError, 'EDIDs'):
            self.session('83KJ', 'Yoga Book 9 14IAH10', saved='{"eDP-1":"other","eDP-2":"base"}')


class ProfilesTest(unittest.TestCase):
    """Cover preset geometry, command ordering, and backend verification."""

    def test_current_profile_does_not_require_changing_original_auto_policy(self):
        """Recognize stacked geometry even when planning an auto-rotation change."""
        self.assertEqual(current_profile(initial()), 'stacked')
        self.assertEqual(commands(initial().panels, target(initial(), 'stacked').panels),
                         ['output.eDP-2.autoRotatePolicy.never'])

    def test_book_physical_lower_panel_is_left_and_rotations_are_unchanged(self):
        """Put the base on the left with the expected rotations and both inputs on."""
        s = target(initial(), 'book')
        self.assertEqual((s.panels['eDP-1'].rotation, s.panels['eDP-2'].rotation), (8, 2))
        self.assertEqual((s.panels['eDP-2'].x, s.panels['eDP-2'].y), (0, 0))
        self.assertEqual((s.panels['eDP-1'].x, s.panels['eDP-1'].y), (1091, 0))
        self.assertTrue(all(s.inputs.values()))
        self.assertEqual(current_profile(s), 'book')

    def test_book_heavy_base_right_swaps_both_rotations_and_panel_order(self):
        """Reverse both panel positions and rotations without changing input flags."""
        left = target(initial(), 'book')
        right = target(left, 'book-right')
        self.assertEqual((right.panels['eDP-1'].rotation, right.panels['eDP-2'].rotation), (2, 8))
        self.assertEqual((right.panels['eDP-1'].x, right.panels['eDP-2'].x), (0, 1091))
        self.assertTrue(all(p.enabled and p.y == 0 and p.mirror_source is None for p in right.panels.values()))
        self.assertEqual(right.inputs, left.inputs)
        self.assertEqual(current_profile(right), 'book-right')
        self.assertEqual(target(right, 'book'), left)

    def test_book_right_seam_uses_the_scale_of_the_light_left_panel(self):
        """Use the left panel's scale to compute the book-right cursor seam."""
        from dataclasses import replace
        s = initial()
        s.panels['eDP-1'] = replace(s.panels['eDP-1'], scale=1.5)
        self.assertEqual(target(s, 'book-right').panels['eDP-2'].x, 1200)

    def test_presentation_has_two_enabled_panels_one_desktop_and_no_reflection(self):
        """Plan native mirroring with both panels on, then clear it for book mode."""
        old = initial()
        s = target(old, 'tent-mirror')
        self.assertTrue(all(p.enabled and p.rotation == 1 and (p.x, p.y) == (0, 0)
                            for p in s.panels.values()))
        self.assertEqual(s.panels['eDP-1'].mirror_source, 'eDP-2')
        self.assertIsNone(s.panels['eDP-2'].mirror_source)
        self.assertTrue(all(s.inputs.values()))
        self.assertIn('output.eDP-1.mirror.eDP-2', commands(old.panels, s.panels))
        self.assertEqual(current_profile(s), 'tent-mirror')
        self.assertEqual(State.from_json(s.to_json()), s)
        laid_out = target(s, 'book')
        self.assertEqual(current_profile(laid_out), 'book')
        ops = commands(s.panels, laid_out.panels)
        self.assertLess(ops.index('output.eDP-1.mirror.none'), ops.index('output.eDP-1.position.1091,0'))

    def test_live_replication_ids_resolve_to_connector_names(self):
        """Resolve a mirror source and reject disabled or recursive sources."""
        top = dict(id=41, name='eDP-1', replicationSource=83, clones=[], enabled=True)
        base = dict(id=83, name='eDP-2', replicationSource=0, clones=[], enabled=True)
        self.assertEqual(replication_sources([top, base]), {'eDP-1':'eDP-2', 'eDP-2':None})
        with self.assertRaisesRegex(ValueError, 'source'):
            replication_sources([top, dict(base, enabled=False)])
        with self.assertRaisesRegex(ValueError, 'source'):
            replication_sources([top, dict(base, replicationSource=41)])

    def test_turning_source_off_clears_replication_first(self):
        """Detach the mirror before disabling the panel it depends on."""
        old = target(initial(), 'tent-mirror')
        new = target(old, 'tent-top')
        ops = commands(old.panels, new.panels)
        self.assertLess(ops.index('output.eDP-1.mirror.none'), ops.index('output.eDP-2.disable'))

    def test_tent_side_is_explicit_and_keeps_one_panel_and_its_inputs(self):
        """Require a specific tent side and enable only that side's panel and inputs."""
        for suffix, active in [('top', 'eDP-1'), ('base', 'eDP-2')]:
            s = target(initial(), 'tent-' + suffix)
            self.assertEqual({n for n, p in s.panels.items() if p.enabled}, {active})
            self.assertEqual({n for n, enabled in s.inputs.items() if enabled},
                             {suffix + '_touch', suffix + '_pen'})
            self.assertEqual(current_profile(s), 'tent-' + suffix)
        with self.assertRaisesRegex(ValueError, 'Unknown layout'):
            target(initial(), 'tent')

    def test_switching_tent_side_enables_the_other_output_before_disabling(self):
        """Enable the incoming tent panel before turning off the previous one."""
        a = target(initial(), 'tent-top')
        b = target(initial(), 'tent-base')
        ops = commands(a.panels, b.panels)
        self.assertLess(ops.index('output.eDP-2.enable'), ops.index('output.eDP-1.disable'))

    def test_uses_current_scale_and_rejects_foreign_connector(self):
        """Use the current scale for geometry and refuse an extra connector."""
        from dataclasses import replace
        s = initial()
        s.panels['eDP-2'] = replace(s.panels['eDP-2'], scale=1.5)
        self.assertEqual(target(s, 'book').panels['eDP-1'].x, 1200)
        s.panels['DP-1'] = s.panels['eDP-1']
        with self.assertRaisesRegex(ValueError, 'internal displays'):
            target(s, 'book')

    def test_unknown_geometry_not_misidentified(self):
        """Do not label an unrelated display arrangement as a known preset."""
        from dataclasses import replace
        s = initial()
        s.panels['eDP-2'] = replace(s.panels['eDP-2'], y=4000)
        self.assertIsNone(current_profile(s))

    def test_round_trip_snapshot(self):
        """Preserve output settings and input flags through snapshot serialization."""
        s = target(initial(), 'tent-top')
        self.assertEqual(State.from_json(s.to_json()), s)

    def test_input_operations_bracket_display_write(self):
        """Disable outgoing inputs before the display change and enable new ones after it."""
        old = target(initial(), 'tent-top')
        new = target(old, 'tent-base')
        session = PanelSession.__new__(PanelSession)
        log = []
        session.set_enabled = lambda key, enabled: log.append((key, enabled))
        session.display = lambda ops: log.append(('displays', ops))
        session.snapshot = Mock(side_effect=[old, new])
        session.apply(new)
        self.assertEqual(log[0:2], [('top_touch', False), ('top_pen', False)])
        self.assertEqual(log[2][0], 'displays')
        self.assertEqual(log[3:], [('base_touch', True), ('base_pen', True)])

    def test_failed_readback_does_not_report_success(self):
        """Raise if the backend reports the old layout after a requested change."""
        original = initial()
        session = PanelSession.__new__(PanelSession)
        session.snapshot = Mock(return_value=deepcopy(original))
        session.display = Mock()
        session.set_enabled = Mock()
        with self.assertRaisesRegex(RuntimeError, 'fully apply'):
            session.apply(target(original, 'book'))
