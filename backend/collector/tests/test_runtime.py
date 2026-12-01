import threading
from unittest.mock import patch

from django.test import SimpleTestCase

from collector.services.runtime import CollectorRuntime


class FakeCollector:
    def __init__(self):
        self.started = threading.Event()
        self.stopped = threading.Event()

    def run_forever(self, stop_event):
        self.started.set()
        stop_event.wait(2)
        self.stopped.set()


class CollectorRuntimeTests(SimpleTestCase):
    def test_disabled_runtime_does_not_build_collectors(self):
        runtime = CollectorRuntime()
        with patch("collector.services.runtime.build_station_collectors") as build:
            self.assertEqual(runtime.start(enabled=False), "disabled")
            build.assert_not_called()
        self.assertFalse(runtime.is_running)

    def test_start_and_stop_owns_one_thread_set(self):
        runtime = CollectorRuntime()
        collector = FakeCollector()
        with patch("collector.services.runtime.build_station_collectors", return_value=[collector]):
            self.assertEqual(runtime.start(enabled=True), "started")
            self.assertTrue(collector.started.wait(1))
            self.assertEqual(runtime.stop(), "stopped")
        self.assertTrue(collector.stopped.is_set())
        self.assertFalse(runtime.is_running)

    def test_reload_replaces_threads_after_old_generation_stops(self):
        runtime = CollectorRuntime()
        first, second = FakeCollector(), FakeCollector()
        with patch("collector.services.runtime.build_station_collectors", side_effect=[[first], [second]]):
            runtime.start(enabled=True)
            self.assertTrue(first.started.wait(1))
            self.assertEqual(runtime.reload_if_running(), "reloaded")
            self.assertTrue(first.stopped.wait(1))
            self.assertTrue(second.started.wait(1))
            runtime.stop()
        self.assertTrue(second.stopped.is_set())
