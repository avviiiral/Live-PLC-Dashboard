import re
from threading import Lock
from typing import Any, Callable

from snap7 import Area, Client


class SiemensS7Adapter:
    """
    Read-only Siemens S7 adapter.

    Supports configured marker-memory WORD tags (MW addresses).
    Values are decoded as signed, big-endian 16-bit integers.

    No PLC write operations are implemented.
    """

    ADDRESS_PATTERN = re.compile(r"^MW(\d+)$")

    def __init__(
        self,
        plc_config: dict[str, Any],
        client_factory: Callable[[], Any] | None = None,
    ):
        self.plc_id = plc_config["plc_id"]
        self.name = plc_config["name"]
        self.ip_address = plc_config["ip_address"]
        self.rack = plc_config["rack"]
        self.slot = plc_config["slot"]

        factory = client_factory or Client
        self.client = factory()
        self._lock = Lock()

        self.tags = []

        for tag in plc_config["tags"]:
            if tag["data_type"] != "int16":
                raise ValueError(
                    f"Unsupported data type for {tag['name']}: "
                    f"{tag['data_type']}"
                )

            match = self.ADDRESS_PATTERN.fullmatch(tag["address"])

            if not match:
                raise ValueError(
                    f"Unsupported Siemens address '{tag['address']}' "
                    f"for tag '{tag['name']}'. Expected MW followed by "
                    "a byte offset, for example MW3112."
                )

            offset = int(match.group(1))

            if offset < 0 or offset % 2 != 0:
                raise ValueError(
                    f"INT16 marker address must use a non-negative, "
                    f"even byte offset: {tag['address']}"
                )

            self.tags.append({
                "name": tag["name"],
                "address": tag["address"],
                "offset": offset,
            })

    @property
    def is_connected(self) -> bool:
        return bool(self.client.get_connected())

    def connect(self) -> None:
        with self._lock:
            if self.is_connected:
                return

            self.client.connect(
                self.ip_address,
                self.rack,
                self.slot,
            )

            if not self.is_connected:
                raise ConnectionError(
                    f"Snap7 connection to PLC '{self.plc_id}' "
                    "did not become active."
                )

    def disconnect(self) -> None:
        with self._lock:
            if self.is_connected:
                self.client.disconnect()

    def _read_configured_tag(self, tag: dict[str, Any]) -> int:
        raw = self.client.read_area(Area.MK, 0, tag["offset"], 2)
        if len(raw) != 2:
            raise IOError(
                f"Expected 2 bytes for {tag['address']} "
                f"on PLC '{self.plc_id}', received {len(raw)}."
            )
        return int.from_bytes(raw, byteorder="big", signed=True)

    def read_tag(self, tag_name: str) -> int:
        """Read one configured tag; used for high-frequency result monitoring."""
        with self._lock:
            if not self.is_connected:
                raise ConnectionError(f"Siemens PLC '{self.plc_id}' is disconnected.")
            tag = next((item for item in self.tags if item["name"] == tag_name), None)
            if tag is None:
                raise KeyError(f"Tag '{tag_name}' is not configured for PLC '{self.plc_id}'.")
            return self._read_configured_tag(tag)

    def read_measurements(self, trigger_tag: str) -> dict[str, int]:
        """Read configured non-trigger tags only when a production result completes."""
        with self._lock:
            if not self.is_connected:
                raise ConnectionError(f"Siemens PLC '{self.plc_id}' is disconnected.")
            return {
                tag["name"]: self._read_configured_tag(tag)
                for tag in self.tags if tag["name"] != trigger_tag
            }

    def read_all(self) -> dict[str, int]:
        """
        Read every configured INT16 tag from marker memory.

        Each tag is read as two bytes from its configured MW byte offset.
        """

        with self._lock:
            if not self.is_connected:
                raise ConnectionError(
                    f"Siemens PLC '{self.plc_id}' is disconnected."
                )

            values = {}

            for tag in self.tags:
                values[tag["name"]] = self._read_configured_tag(tag)

            return values
