"""
core/hotkeys.py  - Coach registry and the Ctrl+Tab force-scan listener.

register_coach / unregister_coach are LIVE: every coach joins the registry on
start and leaves it on shutdown (coaches/_base_coach.py BaseCoach.__init__ and
BaseCoach.shutdown). _trigger_force_scan writes data/force_scan.json and resets
each registered coach's vision timer.

The Ctrl+Tab listener (start / stop) is DORMANT. No shipped code calls start():
its one importer, app/__init__.py `_start_hotkeys`, was a dead import and was
dropped on 2026-05-01. The keyboard-free path is the dashboard Force vision scan
button (POST /api/command force_vision, dashboard/_writers.py
force_vision_scan), which writes the same marker. Before wiring start() in,
gate it on League holding the foreground: Ctrl+Tab is also the browser and
editor tab-switch chord, and an ungated global poll would spend a vision scan
on every tab switch.
"""
import logging
import threading
import time
from pathlib import Path

from core.polled_json import atomic_write_json

_log = logging.getLogger("rc.hotkeys")
_APP_DIR = Path(__file__).parent.parent

# -- State --------------------------------------------------------------------
_coaches: list = []       # registered coach objects (BaseCoach: _last_vision, _overlay)
# One lock for the registry and the listener handle. The registry is mutated
# IN PLACE under it: unregister_coach used to rebind the list, so a register
# landing between the comprehension and the rebind appended to the orphaned
# old list and was lost.
_lock = threading.Lock()
_thread: threading.Thread | None = None
# The live listener's own stop flag. A per-listener Event, not a shared bool:
# with a shared flag, stop() then start() set it back to True before the old
# thread re-read it, leaving two listeners and two scans per press.
_stop_event: threading.Event | None = None

CTRL_TAB_COOLDOWN = 3.0   # seconds between consecutive force scans
_TICK_S = 0.05            # 50ms poll - low CPU, responsive enough
_BACKOFF_CAP_S = 5.0

VK_CONTROL = 0x11
VK_TAB = 0x09


def register_coach(coach: object) -> None:
    """Register a coach for forced-scan triggering (BaseCoach.__init__ calls it)."""
    with _lock:
        if coach not in _coaches:
            _coaches.append(coach)


def unregister_coach(coach: object) -> None:
    """Drop ``coach`` from the registry (identity match); absent is a no-op."""
    with _lock:
        _coaches[:] = [c for c in _coaches if c is not coach]


def start() -> None:
    """Start the hotkey listener thread; a no-op while one is running."""
    global _thread, _stop_event
    with _lock:
        if (_thread is not None and _thread.is_alive()
                and _stop_event is not None and not _stop_event.is_set()):
            return
        stop_event = threading.Event()
        thread = threading.Thread(target=_listen_loop, args=(stop_event,),
                                  daemon=True, name="HotkeyListener")
        _thread, _stop_event = thread, stop_event
        thread.start()
    _log.info("Hotkey listener started  [Ctrl+Tab = Force Scan]")


def stop() -> None:
    """Ask the running listener to end; it exits within one tick or back-off."""
    with _lock:
        if _stop_event is not None:
            _stop_event.set()


# -- Listener -----------------------------------------------------------------
def _resolve_key_state():
    """Return user32.GetAsyncKeyState, or None where there is no Win32 API."""
    import ctypes
    windll = getattr(ctypes, "windll", None)
    try:
        return windll.user32.GetAsyncKeyState
    except AttributeError:
        return None


def _listen_loop(stop_event: threading.Event) -> None:
    """
    Uses Win32 GetAsyncKeyState to detect Ctrl+Tab without requiring
    keyboard/pynput installs and without blocking the target application.

    Inner try/except with auto-restart: a single GetAsyncKeyState glitch
    (driver hiccup, low-memory blip) used to silently kill the listener
    forever - Ctrl+Tab would stop working with no signal. Now we log,
    sleep briefly, and resume the loop instead of exiting. The back-off
    counts CONSECUTIVE glitches only, so a good tick resets it. With no
    GetAsyncKeyState at all (not Windows) the fault is permanent: log it
    once and end, rather than one warning every few seconds forever.
    """
    gaks = _resolve_key_state()
    if gaks is None:
        _log.warning("Hotkey listener unavailable: no Win32 GetAsyncKeyState"
                     " - Ctrl+Tab force scan is off")
        return
    last_fire: float | None = None
    was_down = False
    crash_count = 0

    while not stop_event.is_set():
        try:
            ctrl_down = bool(gaks(VK_CONTROL) & 0x8000)
            tab_down = bool(gaks(VK_TAB) & 0x8000)
            combo = ctrl_down and tab_down

            if combo and not was_down:
                now = time.monotonic()
                if last_fire is None or now - last_fire > CTRL_TAB_COOLDOWN:
                    last_fire = now
                    _trigger_force_scan()

            was_down = combo
            crash_count = 0
            time.sleep(_TICK_S)
        except Exception as e:  # noqa: BLE001
            crash_count += 1
            # Exponential backoff (cap at 5s) so a permanent fault doesn't
            # spin a tight error loop, but a transient blip recovers fast.
            sleep_for = min(_BACKOFF_CAP_S, 0.1 * (2 ** min(crash_count, 6)))
            _log.warning("Hotkey listener glitch %dx: %s - resuming in %.1fs",
                         crash_count, e, sleep_for)
            time.sleep(sleep_for)


def _trigger_force_scan() -> None:
    """Signal all registered coaches to run an immediate forced vision scan."""
    _log.info("Ctrl+Tab: forced scan triggered")

    # Write force-scan marker file (coaches poll this). Atomic write is a
    # hard rule for polled JSON - the sibling writer dashboard/_writers.py
    # already goes through the same helper. A failed write is logged: the
    # TFT worker reads only this marker, so a silent failure is a silently
    # dropped press. Anything but an OSError is a bug and propagates.
    marker = _APP_DIR / "data" / "force_scan.json"
    try:
        atomic_write_json(marker, {"force": time.time()})
    except OSError as e:
        _log.warning("Force scan marker %s not written: %s", marker.name, e)

    # tuple() snapshots the registry in one step (the registry is only ever
    # mutated in place, under _lock), so a register_coach on another thread
    # cannot change the list under this loop.
    for coach in tuple(_coaches):
        # Reset the vision timer FIRST and on its own, so a coach whose
        # overlay is missing, not a dict, or raises still gets its scan.
        try:
            if hasattr(coach, "_last_vision"):
                coach._last_vision = 0.0
        except AttributeError as e:  # a read-only or slotted attribute
            _log.debug("Force scan timer reset on coach: %s", e)
        try:
            overlay = getattr(coach, "_overlay", None)
            ai_bar = overlay.get("ai_bar") if isinstance(overlay, dict) else None
            if ai_bar and hasattr(ai_bar, "set_force_scan"):
                ai_bar.set_force_scan()
        except Exception as e:  # noqa: BLE001
            _log.debug("Force scan signal to coach: %s", e)
