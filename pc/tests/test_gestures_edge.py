from mesa.command_sync import CommandSync
from mesa.config import load_config
from mesa.frame_edge import EdgeGuard, at_frame_edge
from mesa.gesture_commands import GestureHold
from mesa.posture_classifier import Landmark

FIST, UP, DOWN = "Closed_Fist", "Thumb_Up", "Thumb_Down"


# ---------- GestureHold ----------

def test_gesture_fires_once_after_hold():
    g = GestureHold((FIST, UP, DOWN), hold_seconds=1.0)
    assert g.update({FIST}, 0.0) is None
    assert g.update({FIST}, 0.5) is None
    assert 0.4 < g.progress() < 0.6
    assert g.update({FIST}, 1.0) == FIST
    assert g.update({FIST}, 1.5) is None       # segurando: não repete
    assert g.update({FIST}, 5.0) is None
    assert g.progress() == 0.0


def test_gesture_needs_release_to_repeat():
    g = GestureHold((FIST,), 1.0)
    g.update({FIST}, 0.0)
    assert g.update({FIST}, 1.0) == FIST
    g.update(set(), 1.2)                       # baixou a mão
    g.update({FIST}, 2.0)
    assert g.update({FIST}, 3.0) == FIST


def test_gesture_interrupted_resets_timer():
    g = GestureHold((UP,), 1.0)
    g.update({UP}, 0.0)
    g.update(set(), 0.6)
    g.update({UP}, 0.7)
    assert g.update({UP}, 1.5) is None         # só 0,8 s desde que voltou
    assert g.update({UP}, 1.7) == UP


def test_gesture_ignores_unwatched_and_switch_restarts():
    g = GestureHold((FIST, UP, DOWN), 1.0)
    assert g.update({"Open_Palm", "Victory"}, 0.0) is None
    assert g.current is None
    g.update({UP}, 0.0)
    g.update({DOWN}, 0.9)                      # trocou de gesto
    assert g.update({DOWN}, 1.5) is None
    assert g.update({DOWN}, 2.0) == DOWN


def test_gesture_priority_fist_wins():
    g = GestureHold((FIST, UP, DOWN), 1.0)
    g.update({UP, FIST}, 0.0)
    assert g.update({UP, FIST}, 1.0) == FIST


# ---------- borda da imagem ----------

def _lm(nose=(0.5, 0.3), ls=(0.6, 0.5), rs=(0.4, 0.5)):
    pts = [Landmark(0.5, 0.5) for _ in range(33)]
    pts[0], pts[11], pts[12] = Landmark(*nose), Landmark(*ls), Landmark(*rs)
    return pts


def test_centered_is_not_edge():
    assert not at_frame_edge(_lm(), 0.04)
    assert not at_frame_edge(None, 0.04)


def test_sides_and_bottom_are_edge():
    assert at_frame_edge(_lm(ls=(0.98, 0.5)), 0.04)
    assert at_frame_edge(_lm(rs=(0.01, 0.5)), 0.04)
    assert at_frame_edge(_lm(rs=(-0.2, 0.5)), 0.04)       # fora do quadro
    assert at_frame_edge(_lm(nose=(0.02, 0.3)), 0.04)
    assert at_frame_edge(_lm(ls=(0.6, 0.99), rs=(0.4, 0.99)), 0.04)


def test_top_is_not_edge_standing_up_leaves_by_top():
    assert not at_frame_edge(_lm(nose=(0.5, -0.4), ls=(0.6, -0.1), rs=(0.4, -0.1)), 0.04)


def test_edge_guard_debounce():
    e = EdgeGuard(enter_seconds=0.2, exit_seconds=1.0)
    assert e.update(True, 0.0) is None
    assert e.update(True, 0.1) is None
    assert e.update(True, 0.2) == "enter" and e.active
    assert e.update(False, 0.3) is None
    assert e.update(True, 0.5) is None          # voltou à borda: zera a saída
    assert e.update(False, 0.6) is None
    assert e.update(False, 1.5) is None
    assert e.update(False, 1.6) == "exit" and not e.active


def test_edge_guard_ignores_flicker():
    e = EdgeGuard(0.2, 1.0)
    for t in (0.0, 0.1):
        e.update(True, t)
    e.update(False, 0.15)
    assert e.update(True, 0.3) is None and not e.active


# ---------- STOP no CommandSync ----------

def test_sync_stop_published_and_satisfied_by_any_stopped_state():
    s = CommandSync(2.0)
    s.set_desired("ON")
    assert s.tick(0, True, True, None) == "ON"
    s.set_desired("STOP")
    assert s.tick(1, True, True, "SUBINDO") == "STOP"
    for st in ("PARADA", "ON", "OFF"):
        assert s.tick(10, True, True, st) is None


def test_sync_stop_resent_if_still_moving():
    s = CommandSync(2.0)
    s.set_desired("STOP")
    assert s.tick(0, True, True, "SUBINDO") == "STOP"
    assert s.tick(1, True, True, "SUBINDO") is None
    assert s.tick(3, True, True, "SUBINDO") == "STOP"


# ---------- config ----------

def test_config_has_gestures_and_edge_defaults(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("edge:\n  margin: 0.1\n", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.edge.margin == 0.1 and cfg.edge.enabled
    assert cfg.gestures.enabled and cfg.gestures.hold_seconds == 1.0


def test_repo_config_loads():
    from pathlib import Path
    cfg = load_config(Path(__file__).resolve().parents[1] / "config.yaml")
    assert cfg.gestures.enabled and cfg.edge.enabled
