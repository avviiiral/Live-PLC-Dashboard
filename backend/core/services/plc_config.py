import ipaddress
import json
from pathlib import Path
from typing import Any

from django.conf import settings

from core.services.machine_state import MachineStateConfigError, parse_machine_state_config


CONFIG_PATH = settings.BASE_DIR.parent / "config" / "plc_config.json"


class PLCConfigError(Exception):
    """Raised when the private PLC configuration is missing or invalid."""


def _require(data: dict, key: str, context: str) -> Any:
    if key not in data:
        raise PLCConfigError(f"Missing '{key}' in {context}.")
    return data[key]


def _require_string(data: dict, key: str, context: str) -> str:
    value = _require(data, key, context)
    if not isinstance(value, str) or not value.strip():
        raise PLCConfigError(f"'{key}' must be a non-empty string in {context}.")
    return value.strip()


def _require_integer(data: dict, key: str, context: str) -> int:
    value = _require(data, key, context)
    if isinstance(value, bool) or not isinstance(value, int):
        raise PLCConfigError(f"'{key}' must be an integer in {context}.")
    return value


def validate_config(config: dict) -> None:
    if not isinstance(config, dict):
        raise PLCConfigError("The configuration root must be a JSON object.")

    _require(config, "schema_version", "configuration")
    plants = _require(config, "plants", "configuration")

    if not isinstance(plants, list) or not plants:
        raise PLCConfigError("'plants' must be a non-empty list.")

    plant_ids = set()

    for plant in plants:
        plant_id = _require_string(plant, "plant_id", "plant")
        _require_string(plant, "plant_name", f"plant '{plant_id}'")

        if plant_id in plant_ids:
            raise PLCConfigError(f"Duplicate plant_id: {plant_id}")
        plant_ids.add(plant_id)

        lines = _require(plant, "lines", f"plant '{plant_id}'")
        if not isinstance(lines, list) or not lines:
            raise PLCConfigError(f"Plant '{plant_id}' must contain at least one line.")

        line_ids = set()

        for line in lines:
            line_id = _require_string(line, "line_id", f"plant '{plant_id}'")
            _require_string(line, "line_name", f"line '{line_id}'")

            if line_id in line_ids:
                raise PLCConfigError(
                    f"Duplicate line_id '{line_id}' in plant '{plant_id}'."
                )
            line_ids.add(line_id)

            stations = _require(line, "stations", f"line '{line_id}'")
            if not isinstance(stations, list) or not stations:
                raise PLCConfigError(f"Line '{line_id}' must contain at least one station.")

            station_ids = set()

            for station in stations:
                station_id = _require_string(
                    station, "station_id", f"line '{line_id}'"
                )
                _require_string(station, "station_name", f"station '{station_id}'")

                if station_id in station_ids:
                    raise PLCConfigError(
                        f"Duplicate station_id '{station_id}' in line '{line_id}'."
                    )
                station_ids.add(station_id)

                polling = _require_integer(
                    station, "polling_interval_ms", f"station '{station_id}'"
                )
                reconnect = _require_integer(
                    station, "reconnect_interval_ms", f"station '{station_id}'"
                )
                if polling <= 0 or reconnect <= 0:
                    raise PLCConfigError(
                        f"Polling and reconnect intervals must be positive "
                        f"for station '{station_id}'."
                    )

                detection = _require(
                    station, "event_detection", f"station '{station_id}'"
                )
                if not isinstance(detection, dict):
                    raise PLCConfigError(
                        f"'event_detection' must be an object in station '{station_id}'."
                    )

                trigger_tag = _require_string(
                    detection, "trigger_tag", f"station '{station_id}' event_detection"
                )
                active_values = _require(
                    detection, "active_values", f"station '{station_id}' event_detection"
                )
                rearm_value = _require_integer(
                    detection, "rearm_value", f"station '{station_id}' event_detection"
                )

                if not isinstance(active_values, list) or not active_values:
                    raise PLCConfigError(
                        f"'active_values' must be a non-empty list in station '{station_id}'."
                    )
                if any(
                    isinstance(value, bool) or not isinstance(value, int)
                    for value in active_values
                ):
                    raise PLCConfigError(
                        f"All active_values must be integers in station '{station_id}'."
                    )
                if rearm_value in active_values:
                    raise PLCConfigError(
                        f"The rearm value cannot also be an active value "
                        f"in station '{station_id}'."
                    )
                processing_value = detection.get("processing_value", 3)
                if isinstance(processing_value, bool) or not isinstance(processing_value, int):
                    raise PLCConfigError(
                        f"'processing_value' must be an integer in station '{station_id}'."
                    )
                if processing_value == rearm_value or processing_value in active_values:
                    raise PLCConfigError(
                        f"The processing value must differ from idle and final values "
                        f"in station '{station_id}'."
                    )

                try:
                    parse_machine_state_config(station.get("machine_state"))
                except MachineStateConfigError as exc:
                    raise PLCConfigError(f"Invalid machine_state in station '{station_id}': {exc}") from exc

                plcs = _require(station, "plcs", f"station '{station_id}'")
                if not isinstance(plcs, list) or not plcs:
                    raise PLCConfigError(
                        f"Station '{station_id}' must contain at least one PLC."
                    )

                plc_ids = set()

                for plc in plcs:
                    plc_id = _require_string(plc, "plc_id", f"station '{station_id}'")
                    _require_string(plc, "name", f"PLC '{plc_id}'")

                    if plc_id in plc_ids:
                        raise PLCConfigError(
                            f"Duplicate plc_id '{plc_id}' in station '{station_id}'."
                        )
                    plc_ids.add(plc_id)

                    ip_address = _require_string(
                        plc, "ip_address", f"PLC '{plc_id}'"
                    )
                    try:
                        ipaddress.ip_address(ip_address)
                    except ValueError as exc:
                        raise PLCConfigError(
                            f"Invalid IP address '{ip_address}' for PLC '{plc_id}'."
                        ) from exc

                    protocol = _require_string(plc, "protocol", f"PLC '{plc_id}'")
                    if protocol != "siemens_s7":
                        raise PLCConfigError(
                            f"Unsupported protocol '{protocol}' for PLC '{plc_id}'."
                        )

                    rack = _require_integer(plc, "rack", f"PLC '{plc_id}'")
                    slot = _require_integer(plc, "slot", f"PLC '{plc_id}'")
                    if rack < 0 or slot < 0:
                        raise PLCConfigError(
                            f"Rack and slot cannot be negative for PLC '{plc_id}'."
                        )

                    tags = _require(plc, "tags", f"PLC '{plc_id}'")
                    if not isinstance(tags, list) or not tags:
                        raise PLCConfigError(
                            f"PLC '{plc_id}' must contain at least one tag."
                        )

                    tag_names = set()
                    tag_addresses = set()

                    for tag in tags:
                        tag_name = _require_string(
                            tag, "name", f"PLC '{plc_id}' tag"
                        )
                        address = _require_string(
                            tag, "address", f"tag '{tag_name}'"
                        )
                        data_type = _require_string(
                            tag, "data_type", f"tag '{tag_name}'"
                        )
                        role = _require_string(
                            tag, "role", f"tag '{tag_name}'"
                        )
                        include_in_failure_analysis = tag.get("include_in_failure_analysis", True)
                        if not isinstance(include_in_failure_analysis, bool):
                            raise PLCConfigError(
                                f"'include_in_failure_analysis' must be a boolean for tag '{tag_name}'."
                            )

                        if tag_name in tag_names:
                            raise PLCConfigError(
                                f"Duplicate tag name '{tag_name}' on PLC '{plc_id}'."
                            )
                        if address in tag_addresses:
                            raise PLCConfigError(
                                f"Duplicate tag address '{address}' on PLC '{plc_id}'."
                            )
                        tag_names.add(tag_name)
                        tag_addresses.add(address)

                        if data_type != "int16":
                            raise PLCConfigError(
                                f"Unsupported data type '{data_type}' for tag '{tag_name}'."
                            )
                        if role not in {"measurement", "result", "machine_state"}:
                            raise PLCConfigError(
                                f"Unsupported role '{role}' for tag '{tag_name}'."
                            )

                    if trigger_tag not in tag_names:
                        raise PLCConfigError(
                            f"Trigger tag '{trigger_tag}' is not configured "
                            f"on PLC '{plc_id}'."
                        )


def load_plc_config() -> dict:
    if not CONFIG_PATH.is_file():
        raise PLCConfigError(
            f"PLC configuration file not found: {CONFIG_PATH}. "
            "Create the private config/plc_config.json file first."
        )

    try:
        with CONFIG_PATH.open("r", encoding="utf-8-sig") as file:
            config = json.load(file)
    except json.JSONDecodeError as exc:
        raise PLCConfigError(
            f"Invalid JSON in {CONFIG_PATH}: {exc}"
        ) from exc
    except OSError as exc:
        raise PLCConfigError(
            f"Could not read PLC configuration: {exc}"
        ) from exc

    validate_config(config)
    return config

