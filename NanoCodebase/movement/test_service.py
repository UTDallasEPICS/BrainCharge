"""Hardware-free tests for the movement worker lifecycle."""

import threading
import unittest

from movement.service import MovementService


class FakeController:
    def __init__(self):
        self.moved = threading.Event()
        self.stopped = threading.Event()
        self.positions = []
        self.stop_count = 0
        self.shutdown_count = 0

    def move_toward_user(self, x, y, z):
        self.positions.append((x, y, z))
        self.moved.set()

    def stop(self):
        self.stop_count += 1
        self.stopped.set()

    def shutdown(self):
        self.shutdown_count += 1


class MovementServiceTests(unittest.TestCase):
    def test_worker_moves_on_position_and_stops_when_position_is_stale(self):
        position_reads = 0
        observed_max_ages = []

        def position_provider(max_age_seconds):
            nonlocal position_reads
            position_reads += 1
            observed_max_ages.append(max_age_seconds)
            if position_reads == 1:
                return (0.1, 1.2, 0.0)
            return None

        controller = FakeController()
        service = MovementService(
            position_provider=position_provider,
            max_position_age_seconds=0.25,
            poll_interval_seconds=0.005,
            controller=controller,
        )

        service.start()
        try:
            self.assertTrue(controller.moved.wait(timeout=1))
            self.assertTrue(controller.stopped.wait(timeout=1))
        finally:
            service.stop()

        self.assertEqual(controller.positions, [(0.1, 1.2, 0.0)])
        self.assertEqual(controller.stop_count, 1)
        self.assertEqual(controller.shutdown_count, 1)
        self.assertTrue(observed_max_ages)
        self.assertTrue(all(age == 0.25 for age in observed_max_ages))

    def test_worker_stays_stopped_when_no_position_is_available(self):
        provider_called = threading.Event()

        def position_provider(max_age_seconds):
            provider_called.set()
            return None

        controller = FakeController()
        service = MovementService(
            position_provider=position_provider,
            poll_interval_seconds=0.005,
            controller=controller,
        )

        service.start()
        try:
            self.assertTrue(provider_called.wait(timeout=1))
        finally:
            service.stop()

        self.assertEqual(controller.positions, [])
        self.assertEqual(controller.stop_count, 0)
        self.assertEqual(controller.shutdown_count, 1)

    def test_worker_shuts_down_controller_when_position_provider_fails(self):
        def position_provider(max_age_seconds):
            raise RuntimeError("vision position unavailable")

        controller = FakeController()
        service = MovementService(
            position_provider=position_provider,
            controller=controller,
        )

        with self.assertRaisesRegex(RuntimeError, "vision position unavailable"):
            service._run()

        self.assertEqual(controller.shutdown_count, 1)

    def test_rejects_invalid_age_and_poll_intervals(self):
        invalid_settings = (
            {"max_position_age_seconds": -0.1},
            {"max_position_age_seconds": float("nan")},
            {"max_position_age_seconds": float("inf")},
            {"poll_interval_seconds": 0},
            {"poll_interval_seconds": -0.1},
            {"poll_interval_seconds": float("nan")},
        )

        for settings in invalid_settings:
            with self.subTest(settings=settings):
                with self.assertRaises(ValueError):
                    MovementService(lambda max_age_seconds: None, **settings)


if __name__ == "__main__":
    unittest.main()
