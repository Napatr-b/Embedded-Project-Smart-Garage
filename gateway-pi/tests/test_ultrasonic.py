from ultrasonic import EchoTimer


def test_width_to_distance():
    t = EchoTimer()
    t.arm()
    t.on_edge(1, 1_000_000)
    t.on_edge(0, 1_000_000 + 2_915_452)  # 2.915 ms echo = 500 mm
    assert t.done.is_set() and t.distance_mm() == 500


def test_no_echo_and_out_of_range_give_none():
    t = EchoTimer()
    t.arm()
    assert t.distance_mm() is None and not t.saw_rise
    t.on_edge(1, 0)
    t.on_edge(0, 40_000_000)  # 40 ms: nothing in range
    assert t.saw_rise and t.distance_mm() is None


def test_a_falling_edge_without_a_rise_is_ignored():
    t = EchoTimer()
    t.arm()
    t.on_edge(0, 5)
    assert not t.done.is_set() and t.distance_mm() is None


def test_arm_clears_the_previous_reading():
    t = EchoTimer()
    t.on_edge(1, 0)
    t.on_edge(0, 1_000_000)
    assert t.distance_mm() == 172
    t.arm()
    assert t.distance_mm() is None and not t.done.is_set()


class FakeLgpio:
    """Stands in for lgpio: answers each trigger with an echo of `width_ns` (None = no echo)."""
    BOTH_EDGES = 3

    def __init__(self, width_ns):
        self.width_ns, self.func, self.trig_level = width_ns, None, 0

    def gpiochip_open(self, n): return 7
    def gpiochip_close(self, h): pass
    def gpio_get_chip_info(self, h): return (0, 54, "gpiochip0", "pinctrl-rp1")
    def gpio_claim_output(self, h, pin, level): pass
    def gpio_claim_alert(self, h, pin, edges): pass
    def gpio_read(self, h, pin): return 0

    def callback(self, h, pin, edges, func):
        self.func = func

        class Cb:
            def cancel(self): pass
        return Cb()

    def gpio_write(self, h, pin, level):
        if self.trig_level == 1 and level == 0 and self.width_ns is not None:
            self.func(h, 24, 1, 100)
            self.func(h, 24, 0, 100 + self.width_ns)
        self.trig_level = level


def test_pi_ultrasonic_measures_and_diagnoses(monkeypatch):
    import sys
    import ultrasonic

    fake = FakeLgpio(2_915_452)
    monkeypatch.setitem(sys.modules, "lgpio", fake)
    s = ultrasonic.PiUltrasonic(23, 24, lambda mm: None)
    assert s.measure() == 500
    fake.width_ns = None
    assert s.measure() is None
    assert "never went HIGH" in s.diagnose()
