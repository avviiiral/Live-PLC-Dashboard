from threading import Lock
from typing import Any


class MockPLCAdapter:
    """
    Independent in-memory PLC simulator.

    Each instance represents one PLC and maintains its own tag values.
    It never communicates with physical PLC hardware.
    """

    def __init__(self, plc_config: dict[str, Any]):
        self.plc_id = plc_config["plc_id"]
        self.name = plc_config["name"]

        tags = plc_config["tags"]
        self._tag_names = {tag["name"] for tag in tags}

        if len(self._tag_names) != len(tags):
            raise ValueError(f"Duplicate tag names configured for {self.plc_id}.")

        self._memory = {tag_name: 0 for tag_name in self._tag_names}
        self._connected = False
        self._lock = Lock()

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        """Mark this simulated PLC as connected."""
        self._connected = True

    def disconnect(self) -> None:
        """Disconnect this simulated PLC."""
        self._connected = False

    def read_tag(self, tag_name: str) -> int:
        """Return one configured simulated PLC tag."""
        if not self._connected:
            raise ConnectionError(f"Mock PLC '{self.plc_id}' is disconnected.")
        if tag_name not in self._tag_names:
            raise KeyError(f"Tag '{tag_name}' is not configured for PLC '{self.plc_id}'.")
        with self._lock:
            return self._memory[tag_name]

    def read_measurements(self, trigger_tag: str) -> dict[str, int]:
        """Return non-trigger values for a completed production event."""
        if not self._connected:
            raise ConnectionError(f"Mock PLC '{self.plc_id}' is disconnected.")
        with self._lock:
            return {name: value for name, value in self._memory.items() if name != trigger_tag}

    def read_all(self) -> dict[str, int]:
        """
        Return a snapshot of all configured tag values.

        The returned dictionary is a copy, so callers cannot modify
        the adapter's internal memory directly.
        """
        if not self._connected:
            raise ConnectionError(f"Mock PLC '{self.plc_id}' is disconnected.")

        with self._lock:
            return self._memory.copy()

    def set_value(self, tag_name: str, value: int) -> None:
        """
        Set a simulated tag value for tests and mock operation.

        This method changes only the in-memory simulator.
        It does not write to a physical PLC.
        """
        if tag_name not in self._tag_names:
            raise KeyError(
                f"Tag '{tag_name}' is not configured for PLC '{self.plc_id}'."
            )

        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("Mock PLC values must be integers.")

        if not -32768 <= value <= 32767:
            raise ValueError("Value is outside signed INT16 range.")

        with self._lock:
            self._memory[tag_name] = value
