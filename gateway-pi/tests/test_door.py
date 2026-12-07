import pytest

import contract_generated as contract
from door import CLOSED, CLOSING, FAULT, OPEN, OPENING, STOPPED, UNKNOWN, DoorConfig, DoorController

TIMEOUT = contract.MOVEMENT_TIMEOUT_MS / 1000


class Rig:
    """A door with a fake clock, servo, hall sensor and doorway."""

    def __init__(self, hall=True, **cfg):
        self.t = 0.0
        self.angles = []
        self.hall_works = hall  # False = magnet missing / sensor broken; None = no sensor wired
        self.blocked = False  # movement or a face in the doorway
        self.face = False  # a face only (counts even while the door moves)
        self.cfg = DoorConfig(driver="hardware", **{"travel_s": 2.0, "auto_close_s": 10.0, "hold_until_car": "off", **cfg})
        self.releases = 0
        self.present = None  # name of an enrolled person in front of the camera
        self.door = DoorController(self.cfg, self.angles.append, self.hall, self.doorway, clock=lambda: self.t,
                                   release=self._release, welcome=lambda: self.present)

    def _release(self):
        self.releases += 1

    def hall(self):
        if self.hall_works is None:
            return None
        angle = self.angles[-1] if self.angles else None
        return bool(self.hall_works and angle == self.cfg.closed_angle)

    def doorway(self, door_moving):
        return self.face or (self.blocked and not door_moving)

    def run(self, seconds, step=0.02):
        end = self.t + seconds
        while self.t < end:
            self.t = round(self.t + step, 6)
            self.door.tick()

    def homed(self):
        self.door.home()
        self.run(0.1)
        assert self.door.state == CLOSED
        self.door.take_acks(), self.door.take_events()
        return self


def test_home_confirms_closed_with_the_hall_sensor():
    r = Rig()
    r.door.home()
    r.run(0.1)
    assert r.door.state == CLOSED and r.angles[0] == 0


def test_open_moves_slowly_then_completes():
    r = Rig().homed()
    assert r.door.request("c1", "open") == ("accepted", None)
    r.run(1.0)
    assert r.door.state == OPENING and 40 <= r.door.angle <= 50  # half way after half the travel time
    r.run(1.1)
    assert r.door.state == OPEN and r.door.angle == 90
    assert r.door.take_acks() == [("c1", "completed", None)]
    assert max(abs(b - a) for a, b in zip(r.angles, r.angles[1:])) < 2  # small steps, no jump


def test_hall_sensor_only_reports_and_never_faults_the_door():
    r = Rig().homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.door.take_acks()
    r.door.take_events()
    r.hall_works = False  # e.g. the magnet fell off, or something keeps the flap from shutting
    r.door.request("c2", "close")
    r.run(TIMEOUT + 0.5)
    assert r.door.state == CLOSED  # closed by the servo angle; no Fault
    assert ("c2", "completed", None) in r.door.take_acks()
    assert any(e[0] == "DOOR_NOT_SHUT" for e in r.door.take_events())
    assert r.door.door_closed() is False  # reported to the dashboard as "not shut tight"
    assert r.door.request("c3", "open") == ("accepted", None)  # the door keeps working


def test_hall_sensor_confirms_shut_tight():
    r = Rig().homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.door.request("c2", "close")
    r.run(2.5)
    assert r.door.state == CLOSED and r.door.door_closed() is True
    assert not any(e[0] == "DOOR_NOT_SHUT" for e in r.door.take_events())


def test_without_a_hall_sensor_closed_is_by_angle_only():
    r = Rig(hall=None)
    r.door.home()
    r.run(0.1)
    assert r.door.state == CLOSED and r.door.door_closed() is None  # dashboard shows it as unconfirmed


def test_dashboard_close_works_with_someone_in_view():
    r = Rig().homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.face = True  # a stranger in front of the camera: the owner's Close still goes ahead
    assert r.door.request("c2", "close") == ("accepted", None)
    r.run(2.5)
    assert r.door.state == CLOSED


def test_dashboard_open_works_with_a_stranger_in_view():
    r = Rig().homed()
    r.face = r.blocked = True
    assert r.door.request("c1", "open") == ("accepted", None)
    r.run(2.5)
    assert r.door.state == OPEN


def test_close_is_refused_while_someone_is_in_the_doorway_when_configured():
    r = Rig(remote_camera_check=True).homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.blocked = True
    assert r.door.request("c2", "close") == ("rejected", "doorway_blocked")
    assert r.door.state == OPEN


def test_automatic_close_reopens_when_a_face_appears():
    r = Rig(auto_close_s=5).homed()
    r.door.face_recognized("patr")
    r.run(2.5 + 5 + 0.5)  # open, wait, start closing
    assert r.door.state == CLOSING
    r.face = True
    r.run(0.1)
    assert r.door.state == OPENING
    assert any(e[0] == "DOOR_REVERSED" for e in r.door.take_events())


def test_closing_door_reopens_when_a_face_appears_when_configured():
    r = Rig(remote_camera_check=True).homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.door.take_acks()
    r.door.request("c2", "close")
    r.run(0.5)
    r.face = True
    r.run(0.1)
    assert r.door.state == OPENING
    assert ("c2", "rejected", "doorway_blocked") in r.door.take_acks()
    assert any(e[0] == "DOOR_REVERSED" for e in r.door.take_events())


def test_door_movement_alone_does_not_stop_it_closing():
    r = Rig().homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.door.request("c2", "close")
    r.run(0.3)
    r.blocked = True  # the camera sees the flap itself moving: not a face, ignored while moving
    r.run(2.0)
    assert r.door.state == CLOSED


def test_stop_freezes_mid_travel():
    r = Rig().homed()
    r.door.request("c1", "open")
    r.run(1.0)
    assert r.door.request("s1", "stop") == ("completed", None)
    angle = r.door.angle
    r.run(1.0)
    assert r.door.state == STOPPED and r.door.angle == angle and r.door.command_id == "s1"
    assert ("c1", "rejected", "superseded_by_command") in r.door.take_acks()
    r.door.request("c2", "close")  # can continue from Stopped
    r.run(2.0)
    assert r.door.state == CLOSED


def test_auto_close_waits_while_the_doorway_is_busy():
    r = Rig(auto_close_s=10).homed()
    r.door.face_recognized("patr")
    r.run(2.5)
    r.blocked = True
    r.run(12)
    assert r.door.state == OPEN  # someone is still there
    r.blocked = False
    r.run(5)
    assert r.door.state == CLOSED
    assert any(e[0] == "DOOR_AUTO_CLOSE" for e in r.door.take_events())


def test_enrolled_face_opens_and_keeps_it_open():
    r = Rig(auto_close_s=10).homed()
    assert r.door.face_recognized("patr") is True
    r.run(2.5)
    assert r.door.state == OPEN
    r.run(8)
    assert r.door.face_recognized("patr") is False  # already open: just restarts the open timer
    r.run(8)
    assert r.door.state == OPEN


def test_new_command_supersedes_the_moving_one():
    r = Rig().homed()
    r.door.request("c1", "open")
    r.run(0.5)
    r.door.request("c2", "close")
    assert ("c1", "rejected", "superseded_by_command") in r.door.take_acks()
    r.run(2.0)
    assert r.door.state == CLOSED
    assert ("c2", "completed", None) in r.door.take_acks()


def test_already_there_completes_at_once():
    r = Rig().homed()
    assert r.door.request("c1", "close") == ("accepted", None)
    assert r.door.take_acks() == [("c1", "completed", None)]


def test_disabled_door_rejects_everything():
    door = DoorController(DoorConfig(driver="none"), lambda a: None, lambda: None, lambda m: False)
    assert door.request("c1", "open") == ("rejected", "actuator_disabled_no_wiring_or_feedback")
    assert door.request("c2", "stop")[0] == "rejected"
    assert door.face_recognized("patr") is False and door.state == UNKNOWN


def test_homing_does_not_reverse_when_someone_is_in_view():
    r = Rig()
    r.face = True  # someone stands at the entrance while the gateway starts
    r.door.home()
    r.run(0.1)
    assert r.door.state == CLOSED


@pytest.mark.parametrize("env, error", [
    ({"DOOR_SERVO_DRIVER": "laser"}, True),
    ({"DOOR_SERVO_DRIVER": "sim", "DOOR_OPEN_ANGLE": "200"}, True),
    ({"DOOR_SERVO_DRIVER": "sim", "DOOR_TRAVEL_S": "9"}, True),
    ({"DOOR_SERVO_DRIVER": "sim", "DOOR_HALL_PIN": "none"}, False),
])
def test_config_checks(env, error):
    if error:
        with pytest.raises(SystemExit):
            DoorConfig.from_env(env)
    else:
        assert DoorConfig.from_env(env).hall_pin is None


def test_hardware_pwm_falls_back_to_software_when_the_pin_is_not_routed(monkeypatch):
    import door

    def not_routed(*a):
        raise door.PwmNotRouted("GPIO18 = input")

    monkeypatch.setattr(door, "HardwarePwmServo", not_routed)
    monkeypatch.setattr(door, "GpiozeroServo", lambda *a: "software")
    assert door.make_servo(DoorConfig(driver="hardware")) == "software"


def test_servo_signal_is_switched_off_while_closed_and_back_on_to_move():
    r = Rig().homed()
    r.run(1.0)
    assert r.door.released and r.releases == 1
    n = len(r.angles)
    r.run(5)
    assert len(r.angles) == n and r.releases == 1  # no signal, no jitter, while it rests closed
    r.door.request("c1", "open")
    r.run(0.1)
    assert not r.door.released and len(r.angles) > n  # signal back on to move
    r.run(3)
    assert r.door.state == OPEN and not r.door.released  # holds the flap while open


def test_enrolled_person_still_in_front_opens_the_closed_door():
    r = Rig(auto_close_s=0).homed()
    r.present = "patr"
    r.run(1.0)
    assert r.door.state == CLOSED  # short pause after closing first (no open/close fight)
    r.run(1.5)
    assert r.door.state in (OPENING, OPEN)
    assert ("DOOR_OPENING", "opening for patr") in r.door.take_events()


def test_nobody_in_front_keeps_it_closed():
    r = Rig().homed()
    r.run(10)
    assert r.door.state == CLOSED


def test_release_when_open_is_optional():
    r = Rig(auto_close_s=0, release_when_open=True).homed()
    r.door.request("c1", "open")
    r.run(3)
    assert r.door.state == OPEN and r.door.released
    r.door.request("c2", "close")
    r.run(0.1)
    assert not r.door.released  # signal back on to move


def test_remote_open_waits_for_a_car_then_closes():
    r = Rig(auto_close_s=10, hold_until_car="remote", close_after_car_s=5).homed()
    r.door.request("c1", "open")
    r.run(60)
    assert r.door.state == OPEN and r.door.waiting_for_car  # no auto-close without a car
    r.door.parking_changed(True)  # car parked
    r.run(4)
    assert r.door.state == OPEN
    r.run(4)
    assert r.door.state == CLOSED
    events = [e[0] for e in r.door.take_events()]
    assert "DOOR_WAITING_FOR_CAR" in events and "DOOR_CAR_DETECTED" in events


def test_car_leaving_also_ends_the_wait():
    r = Rig(auto_close_s=10, hold_until_car="remote", close_after_car_s=3).homed()
    r.door.request("c1", "open")
    r.run(5)
    r.door.parking_changed(False)
    r.run(6)
    assert r.door.state == CLOSED


def test_closing_after_the_car_still_respects_the_doorway():
    r = Rig(auto_close_s=10, hold_until_car="remote", close_after_car_s=2).homed()
    r.door.request("c1", "open")
    r.run(3)
    r.blocked = True  # driver still walking out
    r.door.parking_changed(True)
    r.run(10)
    assert r.door.state == OPEN
    r.blocked = False
    r.run(5)
    assert r.door.state == CLOSED


def test_dashboard_close_ends_the_wait():
    r = Rig(hold_until_car="remote").homed()
    r.door.request("c1", "open")
    r.run(3)
    r.door.request("c2", "close")
    r.run(3)
    assert r.door.state == CLOSED and not r.door.waiting_for_car


def test_face_open_does_not_wait_for_a_car_by_default():
    r = Rig(auto_close_s=10, hold_until_car="remote").homed()
    r.door.face_recognized("patr")
    r.run(15)
    assert r.door.state == CLOSED


def test_wait_works_with_auto_close_disabled():
    r = Rig(auto_close_s=0, hold_until_car="remote", close_after_car_s=2).homed()
    r.door.request("c1", "open")
    r.run(5)
    r.door.parking_changed(True)
    r.run(5)
    assert r.door.state == CLOSED


def test_remote_open_holds_for_the_hold_time_with_a_countdown():
    r = Rig(remote_hold_s=300).homed()
    r.door.request("c1", "open")
    r.run(2.5)
    assert r.door.state == OPEN and r.door.hold_reason == "remote"
    assert 299 <= r.door.seconds_to_close() <= 300
    r.run(290)
    assert r.door.state == OPEN and r.door.seconds_to_close() < 10
    r.run(12)
    assert r.door.state == CLOSING or r.door.state == CLOSED
    assert any(e[0] == "DOOR_AUTO_CLOSE" for e in r.door.take_events())


def test_pressing_open_again_restarts_the_hold():
    r = Rig(remote_hold_s=60).homed()
    r.door.request("c1", "open")
    r.run(50)
    assert r.door.request("c2", "open") == ("accepted", None)
    assert ("c2", "completed", None) in r.door.take_acks()
    r.run(30)
    assert r.door.state == OPEN and r.door.seconds_to_close() > 25


def test_face_does_not_shorten_a_remote_hold():
    r = Rig(remote_hold_s=300, auto_close_s=10).homed()
    r.door.request("c1", "open")
    r.run(2.5)
    r.door.face_recognized("patr")
    r.run(30)
    assert r.door.state == OPEN and r.door.hold_reason == "remote"


def test_face_open_counts_down_the_short_open_time():
    r = Rig(auto_close_s=10).homed()
    r.door.face_recognized("patr")
    r.run(2.5)
    assert r.door.hold_reason == "face" and 9 <= r.door.seconds_to_close() <= 10


def test_remote_hold_is_capped_even_waiting_for_a_car():
    r = Rig(remote_hold_s=60, hold_until_car="remote").homed()
    r.door.request("c1", "open")
    r.run(70)
    assert r.door.state == CLOSED  # no car came: closed after the hold time


def test_stop_while_open_cancels_the_automatic_close():
    r = Rig(remote_hold_s=20).homed()
    r.door.request("c1", "open")
    r.run(3)
    r.door.request("s1", "stop")
    r.run(30)
    assert r.door.state == OPEN and r.door.seconds_to_close() is None


def test_closed_door_has_no_countdown():
    r = Rig().homed()
    assert r.door.seconds_to_close() is None and r.door.hold_reason is None
