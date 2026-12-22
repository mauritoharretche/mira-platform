from datetime import datetime, timedelta, timezone
from unittest import TestCase

from system.tests.storefront_browser import wait_guest_read_window


class GuestReadBarrierTests(TestCase):
    def test_uses_actual_expiry_without_reset_or_fixed_delay(self):
        wall = datetime(2026, 12, 18, tzinfo=timezone.utc)
        clock = [0.0]
        window = (93, wall + timedelta(seconds=17.25))
        waits = []
        def wait(seconds):
            waits.append(seconds); clock[0] += seconds
        result = wait_guest_read_window(lambda: window, deadline=50,
            now=lambda: wall+timedelta(seconds=clock[0]), monotonic=lambda: clock[0], wait=wait)
        self.assertEqual(waits, [17.25])
        self.assertEqual(result['before_available'], 27)
        self.assertEqual(result['after_available'], 120)
        self.assertEqual(window[0], 93)

    def test_absent_window_needs_no_wait(self):
        result = wait_guest_read_window(lambda: None, deadline=10, monotonic=lambda: 0,
            wait=lambda _: self.fail('An absent window cannot justify sleeping'))
        self.assertEqual(result['waited_seconds'], 0)

    def test_competing_activity_or_insufficient_deadline_is_not_repaired(self):
        wall = datetime(2026, 12, 18, tzinfo=timezone.utc)
        original = (40, wall+timedelta(seconds=20))
        values = iter((original, (41, original[1])))
        with self.assertRaisesRegex(AssertionError, 'Competing'):
            wait_guest_read_window(lambda: next(values), deadline=30, now=lambda: wall,
                monotonic=lambda: 0, wait=lambda _: None)
        with self.assertRaisesRegex(AssertionError, 'deadline'):
            wait_guest_read_window(lambda: original, deadline=10, now=lambda: wall,
                monotonic=lambda: 0, wait=lambda _: self.fail('Deadline must reject before waiting'))
