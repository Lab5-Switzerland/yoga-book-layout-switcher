"""Layout policy, independent of KWin and the user interface."""
from dataclasses import asdict, dataclass, replace
from math import floor, isfinite

from .i18n import _

TOP, BASE = 'eDP-1', 'eDP-2'
INPUT_OUTPUT = {'top_touch': TOP, 'top_pen': TOP, 'base_touch': BASE, 'base_pen': BASE}
ROTATION = {1: 'none', 2: 'left', 4: 'inverted', 8: 'right', 16: 'flipped',
            32: 'flipped90', 64: 'flipped180', 128: 'flipped270'}
POLICY = {0: 'never', 1: 'inTabletMode', 2: 'always'}
# IDs are stable across languages and are shared with the CLI and rollback files.
PROFILES = ('stacked', 'book', 'book-right', 'tent-top', 'tent-base', 'tent-mirror')


@dataclass(frozen=True)
class Panel:
    """Describe one display output without storing its EDID or KScreen ID.

    Positions are in logical pixels. Width and height describe the unrotated
    mode in physical pixels. A mirror source is identified by connector name.
    """

    enabled: bool
    rotation: int
    x: int
    y: int
    priority: int
    policy: int
    scale: float
    width: int
    height: int
    mirror_source: str | None = None


@dataclass(frozen=True)
class State:
    """Pair the panel settings with the four touch and pen enable flags.

    The input keys identify panel roles rather than transient event numbers.
    Calibration and persistent input assignments are outside this snapshot.
    """

    panels: dict[str, Panel]
    inputs: dict[str, bool]

    def to_json(self):
        """Convert the snapshot to JSON-compatible dictionaries for rollback."""
        return asdict(self)

    @classmethod
    def from_json(cls, data):
        """Rebuild the panel records and input flags from a saved snapshot."""
        return cls({name: Panel(**panel) for name, panel in data['panels'].items()}, data['inputs'])


def validate(state):
    """Reject snapshots that cannot be used safely with these presets.

    Require the two expected panels, at least one enabled output, and all
    four input flags. Allow mirroring only from a separate, enabled source
    that is not itself a mirror. Raise ValueError for an unsupported state.
    """
    if set(state.panels) != {TOP, BASE} or not any(p.enabled for p in state.panels.values()):
        raise ValueError(_('Exactly two internal displays and at least one active display are required.'))
    if set(state.inputs) != set(INPUT_OUTPUT) or any(type(v) is not bool for v in state.inputs.values()):
        raise ValueError(_('The four expected input devices are missing.'))
    for name, p in state.panels.items():
        if (p.rotation not in ROTATION or p.policy not in POLICY or p.priority < 0
                or not isfinite(p.scale) or p.scale <= 0 or p.height <= 0 or p.width <= 0):
            raise ValueError(_('Unrecognized display settings; no changes made.'))
        if p.mirror_source is not None:
            source = state.panels.get(p.mirror_source)
            if (not p.enabled or p.mirror_source == name or source is None
                    or not source.enabled or source.mirror_source is not None):
                raise ValueError(_('Unknown or unsupported display mirroring.'))


def target(state, profile):
    """Calculate the desired state for a preset without touching the desktop.

    Keep the reported mode and scale, compute the seam in logical pixels,
    and disable automatic rotation. Match input enable flags to the panels
    that will be on; do not change the underlying touch or pen assignments.
    """
    validate(state)
    if profile not in PROFILES:
        raise ValueError(_('Unknown layout. Choose a specific book or tent option.'))
    top, base = state.panels[TOP], state.panels[BASE]
    # The adjoining edge is the height of a landscape panel or width of a
    # portrait panel. Use the current scale of the panel preceding that edge.
    if profile == 'stacked':
        seam = floor(top.height / top.scale + .5)
        params = ((True, 4, 0, 0, 2), (True, 1, 0, seam, 1))
    elif profile == 'book':
        # With these two native rotations, the physical eDP-2 panel is on
        # the viewer's left. The old opposite order put the seam outside.
        seam = floor(base.height / base.scale + .5)
        params = ((True, 8, seam, 0, 2), (True, 2, 0, 0, 1))
    elif profile == 'book-right':
        # Same unfolded book turned the other way: exchange positions AND
        # reverse both quarter-turns so the hinge is still the cursor seam.
        seam = floor(top.height / top.scale + .5)
        params = ((True, 2, 0, 0, 2), (True, 8, seam, 0, 1))
    elif profile == 'tent-top':
        params = ((True, 1, 0, 0, 1), (False, base.rotation, base.x, base.y, 0))
    elif profile == 'tent-base':
        params = ((False, top.rotation, top.x, top.y, 0), (True, 1, 0, 0, 1))
    else:
        # The single-sided tent rotations are retained; duplicate content,
        # never reflect text. The lower display is the logical source.
        params = ((True, 1, 0, 0, 2), (True, 1, 0, 0, 1))
    panels = {}
    for name, args in zip((TOP, BASE), params):
        enabled, rotation, x, y, priority = args
        panels[name] = replace(state.panels[name], enabled=enabled, rotation=rotation,
                               x=x, y=y, priority=priority, policy=0,
                               mirror_source=BASE if profile == 'tent-mirror' and name == TOP else None)
    return State(panels, {key: panels[name].enabled for key, name in INPUT_OUTPUT.items()})


def commands(previous, desired, *, match_only=False):
    """Return ordered kscreen-doctor arguments for a single display update.

    Enable a new output before disabling the old one, clear old mirroring
    before moving outputs, and set new mirroring last. With match_only, ignore
    priority and automatic rotation so display geometry can identify a preset.
    """
    before, unmirror, after, priority, disable, mirror = [], [], [], [], [], []
    reorder = False
    for name, p in desired.items():
        old = previous[name]
        prefix = f'output.{name}.'
        if p.mirror_source != old.mirror_source:
            if old.mirror_source is not None:
                unmirror.append(prefix + 'mirror.none')
            if p.mirror_source is not None:
                mirror.append(prefix + 'mirror.' + p.mirror_source)
        if p.enabled != old.enabled:
            reorder = True
            (before if p.enabled else disable).append(prefix + ('enable' if p.enabled else 'disable'))
        if p.policy != old.policy and not match_only:
            after.append(prefix + 'autoRotatePolicy.' + POLICY[p.policy])
        if not p.enabled:
            continue
        if (p.x, p.y) != (old.x, old.y):
            after.append(prefix + f'position.{p.x},{p.y}')
        if p.rotation != old.rotation:
            after.append(prefix + 'rotation.' + ROTATION[p.rotation])
        reorder |= p.priority != old.priority
    if reorder and not match_only:
        for name, p in sorted(desired.items(), key=lambda item: -item[1].priority):
            if p.enabled:
                priority.append(f'output.{name}.priority.{p.priority}')
    return before + unmirror + after + disable + priority + mirror


def current_profile(state):
    """Return the preset matching the display and input state, or None."""
    for name in PROFILES:
        desired = target(state, name)
        if state.inputs == desired.inputs and not commands(state.panels, desired.panels, match_only=True):
            return name
    return None
