"""KScreen/KWin adapter for the two internal panels of the Yoga Book 9 series."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from .i18n import _
from .profiles import TOP, BASE, INPUT_OUTPUT, Panel, State, commands, validate

DMI = Path('/sys/class/dmi/id/product_name')
DRM = Path('/sys/class/drm')
MANAGER = '/org/kde/KWin/InputDevice'
SERVICE = 'org.kde.KWin'
DEVICE = SERVICE + '.InputDevice'
PREFIX = 'INGENIC Gadget Serial and keyboard '
NAMES = dict(top_touch='Touchscreen Top', top_pen='Stylus Top',
             base_touch='Touchscreen Bottom', base_pen='Stylus Bottom')
YOGA_BOOK_FAMILY = re.compile(r'^Yoga\s+Book\s+9i?(?:\s|$)', re.IGNORECASE)


def require_yoga_book_family():
    """Require Lenovo firmware to identify the Yoga Book 9 or 9i family.

    Product names may appear in different DMI fields. Do not use a machine
    type as a generation whitelist; check the displays and inputs separately.
    """
    def read(field):
        """Read a trimmed DMI field, treating an absent field as empty."""
        try:
            return (DMI.parent / field).read_text(errors='replace').strip()
        except FileNotFoundError:
            return ''

    fields = ('product_family', 'product_version', 'product_name')
    if read('sys_vendor').casefold() != 'lenovo' or not any(
            YOGA_BOOK_FAMILY.match(read(field)) for field in fields):
        raise RuntimeError(_('The firmware does not identify this device as a Lenovo Yoga Book 9/9i.'))


def config_dir():
    """Return the app's user configuration path, honoring XDG_CONFIG_HOME."""
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'yogabook-layouts'


def replication_sources(outputs):
    """Resolve short-lived KScreen mirror IDs to connector names for rollback.

    Return None as the source for independent outputs. Reject ambiguous IDs,
    clone lists, and replication chains that the app cannot restore safely.
    """
    by_id = {o['id']: o for o in outputs}
    if len(by_id) != len(outputs) or any(o['clones'] for o in outputs):
        raise ValueError(_('KScreen output IDs are not unique or the configuration uses clones.'))
    resolved = {}
    for out in outputs:
        source_id = out['replicationSource']
        if not source_id:
            resolved[out['name']] = None
            continue
        source = by_id.get(source_id)
        if (not out['enabled'] or source is None or source is out
                or not source['enabled'] or source['replicationSource']):
            raise ValueError(_('The mirror or its source is not uniquely identified and active.'))
        resolved[out['name']] = source['name']
    return resolved


def atomic_json(path, value):
    """Write a JSON value to a temporary sibling, then replace the target.

    Keep the temporary file on the same filesystem so another process sees
    either the old file or the completed replacement, never a partial write.
    """
    from tempfile import NamedTemporaryFile
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        name = Path(f.name)
        try:
            json.dump(value, f, indent=2)
            f.write('\n')
            f.close()
            name.replace(path)
        finally:
            name.unlink(missing_ok=True)


class PanelSession:
    """Read and apply layout state through KScreen and the user's KWin bus."""

    def __init__(self, *, calibration_required=True):
        """Set up a non-root Wayland session and verify the internal panel pair.

        Initial configuration skips the comparison with the saved EDIDs. It
        still fingerprints both panels and does not calibrate any input device.
        """
        if os.geteuid() == 0 or not os.environ.get('WAYLAND_DISPLAY'):
            raise RuntimeError(_('Start the app in a Plasma Wayland session without sudo.'))
        require_yoga_book_family()
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.pathmap = {}
        self.calibration_required = calibration_required
        self.ids = self.read_edids()
        if calibration_required:
            config = config_dir() / 'hardware.json'
            try:
                saved = json.loads(config.read_text())
            except FileNotFoundError:
                # Translators: {command} is a literal shell command.
                raise RuntimeError(_('No verified display pair was found. Run {command} in a working stacked layout first.')
                                   .format(command='./yoga-layout configure'))
            if saved != self.ids:
                raise RuntimeError(_('The EDIDs do not match the locally verified display pair.'))

    def read_edids(self):
        """Hash each connector's EDID without depending on DRM card numbering.

        Require one nonempty EDID per connector and two distinct fingerprints.
        """
        result = {}
        for name in (TOP, BASE):
            data = [edid.read_bytes() for edid in DRM.glob(f'card*-{name}/edid')]
            live = [d for d in data if d]
            if len(live) != 1:
                raise RuntimeError(_('{display}: display identity is not unique.').format(display=name))
            result[name] = hashlib.sha256(live[0]).hexdigest()
        if len(set(result.values())) != 2:
            raise RuntimeError(_('The two internal displays cannot be distinguished.'))
        return result

    def call(self, path, method, signature, args):
        """Call a KWin D-Bus property method and unpack its typed reply."""
        return self.bus.call_sync(SERVICE, path, 'org.freedesktop.DBus.Properties', method,
                                  self.GLib.Variant(signature, args), None,
                                  self.Gio.DBusCallFlags.NONE, 2500, None).unpack()

    def display(self, operations):
        """Run kscreen-doctor on Wayland and return stdout or raise on failure.

        The caller supplies either a query or a batch of display changes.
        Pass arguments directly, not through a shell.
        """
        env = dict(os.environ, LC_ALL='C', QT_QPA_PLATFORM='wayland')
        result = subprocess.run(['kscreen-doctor', *operations], env=env, text=True,
                                capture_output=True, timeout=9)
        if result.returncode:
            raise RuntimeError(f'KScreen: {result.stderr.strip() or result.stdout.strip() or result.returncode}')
        return result.stdout

    def get_panels(self):
        """Read the two internal outputs as Panel records keyed by connector.

        Check the EDIDs again to catch hardware changes. Reject extra outputs
        and unsupported mirrors. Use a preferred mode if the current mode
        is unavailable, as can happen on a disabled panel.
        """
        if self.ids != self.read_edids():
            raise RuntimeError(_('Display connections have changed.'))
        outputs = [o for o in json.loads(self.display(['-j']))['outputs'] if o['connected']]
        if len(outputs) != 2 or {o['name'] for o in outputs} != {TOP, BASE}:
            raise RuntimeError(_('External or unknown displays detected. Connect only the two internal displays.'))
        try:
            replication = replication_sources(outputs)
        except ValueError as exc:
            raise RuntimeError(_('Unsupported display mirroring: {details}').format(details=exc)) from exc
        panels = {}
        for o in outputs:
            # Disabled outputs can omit currentModeId. Use a preferred mode as
            # the geometry reference until the panel is re-enabled.
            modes = {str(m['id']): m for m in o['modes']}
            mode = modes.get(str(o.get('currentModeId')))
            if mode is None:
                mode = next((modes[x] for x in map(str, o['preferredModes']) if x in modes), None)
            if mode is None:
                raise RuntimeError(_('{display}: could not determine the display mode.').format(display=o['name']))
            name, dimensions = o['name'], mode['size']
            panels[name] = Panel(o['enabled'], o['rotation'], o['pos']['x'], o['pos']['y'],
                                 o['priority'], o['autoRotatePolicy'], o['scale'],
                                 dimensions['width'], dimensions['height'], replication[name])
        return panels

    def get_inputs(self, panels):
        """Read event delivery flags for the expected touch and pen devices.

        Check device identity, capabilities, and existing output assignments.
        Refresh the role-to-D-Bus-path map so later writes use live event names.
        """
        (paths,) = self.call(MANAGER, 'Get', '(ss)', (DEVICE + 'Manager', 'devicesSysNames'))
        by_name = {PREFIX + name: key for key, name in NAMES.items()}
        result, names = {}, {}
        for event in paths:
            if not re.fullmatch(r'event[0-9]+', event):
                continue
            path = f'{MANAGER}/{event}'
            (p,) = self.call(path, 'GetAll', '(s)', (DEVICE,))
            key = by_name.get(p.get('name'))
            if key is None:
                continue
            touch = key.endswith('_touch')
            if (key in result or (p['vendor'], p['product'], p['touch'], p['tabletTool']) != (6127, 24929, touch, not touch)
                    or not p['supportsDisableEvents'] or p['mapToWorkspace'] or p['tabletToolIsRelative']):
                raise RuntimeError(_('{device}: unsupported input configuration.').format(device=NAMES[key]))
            expected = INPUT_OUTPUT[key]
            if panels[expected].enabled and p['outputName'] != expected:
                raise RuntimeError(_('{device}: the existing KWin mapping must point to {display}.')
                                   .format(device=NAMES[key], display=expected))
            if not panels[expected].enabled and p['outputName'] not in ('', expected):
                raise RuntimeError(_('{device}: incorrect KWin mapping.').format(device=NAMES[key]))
            result[key], names[key] = p['enabled'], path
        if result.keys() != INPUT_OUTPUT.keys():
            raise RuntimeError(_('Some touch or pen devices are missing. If you just logged in, wait a moment and try again.'))
        self.pathmap = names
        return result

    def snapshot(self):
        """Read and validate the combined display and input state without writes."""
        panels = self.get_panels()
        state = State(panels, self.get_inputs(panels))
        validate(state)
        return state

    def set_enabled(self, key, enabled):
        """Set event delivery for a resolved input role without remapping it."""
        self.call(self.pathmap[key], 'Set', '(ssv)', (DEVICE, 'enabled', self.GLib.Variant('b', enabled)))

    def apply(self, desired):
        """Apply a planned state and return the settings confirmed by readback.

        Refuse a resolution or scale change since planning. Disable input
        before its panel goes dark, batch the display writes, then enable the
        remaining target inputs. The transaction layer handles failed changes.
        """
        validate(desired)
        previous = self.snapshot()
        for name, panel in previous.panels.items():
            wanted = desired.panels[name]
            if (panel.width, panel.height, panel.scale) != (wanted.width, wanted.height, wanted.scale):
                raise RuntimeError(_('The display mode or scale changed. The layout was not overwritten.'))
        # Inactive panel must not send a tap or pen event to the surviving panel.
        for key, enabled in desired.inputs.items():
            if not enabled and previous.inputs[key]:
                self.set_enabled(key, False)
        operations = commands(previous.panels, desired.panels)
        if operations:
            self.display(operations)
        for key, enabled in desired.inputs.items():
            if enabled and not previous.inputs[key]:
                self.set_enabled(key, True)
        actual = self.snapshot()
        if commands(actual.panels, desired.panels) or actual.inputs != desired.inputs:
            raise RuntimeError(_('KWin/KScreen did not fully apply the requested layout.'))
        return actual
