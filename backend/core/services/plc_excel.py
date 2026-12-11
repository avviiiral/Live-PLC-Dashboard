import ipaddress
import json
import re
from collections import OrderedDict

from openpyxl import load_workbook


MAX_WORKBOOK_BYTES = 5 * 1024 * 1024
MAX_DATA_ROWS = 5000
REQUIRED_HEADERS = (
    "PLC_ID", "PLC_Name", "PLC_IP", "Protocol", "Rack", "Slot",
    "Tag_Name", "Address", "Data_Type", "Role",
)
MW_ADDRESS = re.compile(r"^MW([0-9]+)$", re.IGNORECASE)


class PLCWorkbookError(Exception):
    def __init__(self, errors):
        self.errors = errors
        super().__init__("The PLC workbook contains validation errors.")


def _text(value):
    if value is None:
        return ""
    return str(value).strip()


def _integer(value, row_number, field, errors):
    if isinstance(value, bool):
        errors.append({"row": row_number, "field": field, "message": "Must be a non-negative integer."})
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        errors.append({"row": row_number, "field": field, "message": "Must be a non-negative integer."})
        return None
    if str(value).strip() not in {str(number), f"{number}.0"} or number < 0:
        errors.append({"row": row_number, "field": field, "message": "Must be a non-negative integer."})
        return None
    return number


def parse_plc_workbook(upload, station):
    if not upload:
        raise PLCWorkbookError([{"row": 0, "field": "file", "message": "Select an Excel workbook."}])
    if upload.size > MAX_WORKBOOK_BYTES:
        raise PLCWorkbookError([{"row": 0, "field": "file", "message": "Workbook must be 5 MB or smaller."}])
    if not upload.name.lower().endswith(".xlsx"):
        raise PLCWorkbookError([{"row": 0, "field": "file", "message": "Only .xlsx workbooks are supported."}])

    errors = []
    try:
        upload.seek(0)
        workbook = load_workbook(upload, read_only=True, data_only=True)
    except Exception as exc:
        raise PLCWorkbookError([{"row": 0, "field": "file", "message": f"Cannot read workbook: {exc}"}]) from exc

    try:
        if "PLC_Tags" not in workbook.sheetnames:
            raise PLCWorkbookError([{"row": 0, "field": "sheet", "message": "Workbook must contain a sheet named PLC_Tags."}])
        sheet = workbook["PLC_Tags"]
        rows = sheet.iter_rows(values_only=True)
        header_row = next(rows, None)
        if not header_row:
            raise PLCWorkbookError([{"row": 1, "field": "header", "message": "Worksheet is empty."}])
        headers = [_text(value).upper() for value in header_row]

        if len(headers) != len(set(headers)):
            raise PLCWorkbookError([{"row": 1, "field": "header", "message": "Duplicate column headers are not allowed."}])

        required_normalized = {name: name.upper() for name in REQUIRED_HEADERS}

        missing = [
            name for name, normalized in required_normalized.items()
            if normalized not in headers
        ]

        if missing:
            raise PLCWorkbookError([{"row": 1, "field": "header", "message": "Missing columns: " + ", ".join(missing)}])

        indexes = {
            name: headers.index(normalized)
            for name, normalized in required_normalized.items()
        }
        plcs = OrderedDict()
        ip_owners = {}
        for row_number, values in enumerate(rows, start=2):
            if row_number > MAX_DATA_ROWS + 1:
                errors.append({"row": row_number, "field": "file", "message": f"Maximum {MAX_DATA_ROWS} data rows allowed."})
                break
            if not values or not any(value is not None and _text(value) for value in values):
                continue
            record = {name: values[indexes[name]] if indexes[name] < len(values) else None for name in REQUIRED_HEADERS}
            plc_id = _text(record["PLC_ID"])
            plc_name = _text(record["PLC_Name"])
            raw_ip = _text(record["PLC_IP"])
            protocol = _text(record["Protocol"]).lower()
            tag_name = _text(record["Tag_Name"])
            address = _text(record["Address"]).upper()
            data_type = _text(record["Data_Type"]).lower()
            role = _text(record["Role"]).lower()
            raw_include = values[headers.index("INCLUDE_IN_FAILURE_ANALYSIS")] if "INCLUDE_IN_FAILURE_ANALYSIS" in headers and headers.index("INCLUDE_IN_FAILURE_ANALYSIS") < len(values) else None
            if raw_include is None or _text(raw_include) == "":
                include_in_failure_analysis = True
            elif isinstance(raw_include, bool):
                include_in_failure_analysis = raw_include
            elif _text(raw_include).casefold() in {"true", "yes", "1"}:
                include_in_failure_analysis = True
            elif _text(raw_include).casefold() in {"false", "no", "0"}:
                include_in_failure_analysis = False
            else:
                errors.append({"row": row_number, "field": "Include_In_Failure_Analysis", "message": "Use TRUE or FALSE."})
                continue

            mapping_index = headers.index("STATE_MAPPING_JSON") if "STATE_MAPPING_JSON" in headers else None
            raw_mapping = values[mapping_index] if mapping_index is not None and mapping_index < len(values) else None
            state_mapping = {}
            if raw_mapping is not None and _text(raw_mapping):
                try:
                    parsed_mapping = json.loads(_text(raw_mapping))
                    if not isinstance(parsed_mapping, dict) or any(
                        not isinstance(key, str) or not isinstance(label, str) or not label.strip()
                        for key, label in parsed_mapping.items()
                    ):
                        raise ValueError
                    state_mapping = parsed_mapping
                except (TypeError, ValueError):
                    errors.append({
                        "row": row_number,
                        "field": "State_Mapping_JSON",
                        "message": 'Use a JSON object mapping raw PLC values to labels, e.g. {"0":"NOT_TESTED","1":"PASS","2":"FAIL"}.',
                    })
                    continue
            if not plc_id or not plc_name or not raw_ip or not tag_name or not address:
                errors.append({"row": row_number, "field": "required", "message": "PLC_ID, PLC_Name, PLC_IP, Tag_Name and Address are required."})
                continue
            try:
                ip = str(ipaddress.ip_address(raw_ip))
                if ":" in ip:
                    raise ValueError("IPv4 required")
            except ValueError:
                errors.append({"row": row_number, "field": "PLC_IP", "message": "Enter a valid IPv4 address."})
                continue
            rack = _integer(record["Rack"], row_number, "Rack", errors)
            slot = _integer(record["Slot"], row_number, "Slot", errors)
            if protocol != "siemens_s7":
                errors.append({"row": row_number, "field": "Protocol", "message": "Only siemens_s7 is supported."})
            if data_type != "int16":
                errors.append({"row": row_number, "field": "Data_Type", "message": "Only int16 is supported."})
            if role not in {"measurement", "result", "machine_state"}:
                errors.append({"row": row_number, "field": "Role", "message": "Use measurement, result or machine_state."})
            match = MW_ADDRESS.fullmatch(address)
            if not match or int(match.group(1)) % 2:
                errors.append({"row": row_number, "field": "Address", "message": "Use an even Siemens MW byte offset, for example MW3008."})
            if rack is None or slot is None:
                continue
            if ip in ip_owners and ip_owners[ip] != plc_id:
                errors.append({"row": row_number, "field": "PLC_IP", "message": f"IP address is already assigned to PLC {ip_owners[ip]} in this workbook."})
            ip_owners[ip] = plc_id
            metadata = {"plc_id": plc_id, "name": plc_name, "ip_address": ip, "protocol": protocol, "rack": rack, "slot": slot}
            if plc_id not in plcs:
                plcs[plc_id] = {**metadata, "tags": [], "_names": set(), "_addresses": set(), "_row": row_number}
            elif any(plcs[plc_id][key] != metadata[key] for key in metadata):
                errors.append({"row": row_number, "field": "PLC metadata", "message": f"PLC metadata differs from the first row for {plc_id}."})
                continue
            plc = plcs[plc_id]
            if tag_name in plc["_names"]:
                errors.append({"row": row_number, "field": "Tag_Name", "message": f"Duplicate tag name {tag_name} for {plc_id}."})
            if address in plc["_addresses"]:
                errors.append({"row": row_number, "field": "Address", "message": f"Duplicate address {address} for {plc_id}."})
            plc["_names"].add(tag_name)
            plc["_addresses"].add(address)
            plc["tags"].append({
                "name": tag_name, "address": address, "data_type": data_type,
                "role": role, "include_in_failure_analysis": include_in_failure_analysis,
                "state_mapping": state_mapping,
            })

        if not plcs:
            errors.append({"row": 0, "field": "data", "message": "No valid PLC tag rows were found."})
        detection = station.event_detection_config or {}
        trigger_tag = detection.get("trigger_tag")
        if not trigger_tag:
            errors.append({"row": 0, "field": "station", "message": "Station has no event-detection trigger_tag configured. Configure it before importing PLC tags."})
        for plc in plcs.values():
            result_tags = [tag for tag in plc["tags"] if tag["role"] == "result"]
            if len(result_tags) != 1:
                errors.append({"row": plc["_row"], "field": "Role", "message": f"{plc['plc_id']} must have exactly one result tag."})
            elif result_tags[0]["name"] != trigger_tag:
                errors.append({"row": plc["_row"], "field": "Role", "message": f"The result tag must match station trigger_tag ({trigger_tag})."})
            if sum(tag["role"] == "machine_state" for tag in plc["tags"]) > 1:
                errors.append({"row": plc["_row"], "field": "Role", "message": f"{plc['plc_id']} may have at most one machine_state tag."})
            if trigger_tag and trigger_tag not in plc["_names"]:
                errors.append({"row": plc["_row"], "field": "Tag_Name", "message": f"{plc['plc_id']} is missing trigger tag {trigger_tag}."})
        if errors:
            raise PLCWorkbookError(errors)
        result = []
        for plc in plcs.values():
            plc.pop("_names", None)
            plc.pop("_addresses", None)
            plc.pop("_row", None)
            result.append(plc)
        return result
    finally:
        workbook.close()
