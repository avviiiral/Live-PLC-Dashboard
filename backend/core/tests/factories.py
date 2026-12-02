"""Small builders shared by the analytics and station-table tests."""
import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from core.models import Plant, PLCDevice, PLCTag, ProductionEvent, ProductionLine, Station

IST = ZoneInfo("Asia/Kolkata")
DETECTION = {
    "trigger_tag": "Result_MW3112", "active_values": [1, 2], "rearm_value": 0,
    "processing_value": 3, "result_mapping": {"1": "PASS", "2": "FAIL"},
}


def ist(year, month, day, hour=0, minute=0, second=0, microsecond=0):
    return datetime(year, month, day, hour, minute, second, microsecond, tzinfo=IST)


def make_station(plant_name="BGLIIN", line_name="20 Amp Manual", station_name="Middle Testing",
                 plcs=("PLC_01",), tags=(("Result_MW3112", "MW3112", "result"), ("Coil_Short_MW3008", "MW3008", "measurement")),
                 ideal=None, ip_prefix="192.0.2."):
    plant = Plant.objects.filter(name=plant_name).first() or Plant.objects.create(name=plant_name)
    line = (ProductionLine.objects.filter(plant=plant, name=line_name).first()
            or ProductionLine.objects.create(plant=plant, name=line_name))
    station = Station.objects.create(
        production_line=line, name=station_name, event_detection_config=DETECTION,
        ideal_cycle_time_seconds=Decimal(str(ideal)) if ideal is not None else None,
    )
    for index, code in enumerate(plcs, start=1):
        plc = PLCDevice.objects.create(
            station=station, plc_id=code, name=f"{station_name} {code}",
            ip_address=f"{ip_prefix}{(station.pk * 7 + index) % 250 + 1}",
        )
        for name, address, role in tags:
            PLCTag.objects.create(plc=plc, name=name, address=address, role=role)
    return station


def make_event(station, occurred_at, result="PASS", plc_code=None, cycle_time=None, tag_values=None):
    plc = station.plcs.get(plc_id=plc_code) if plc_code else station.plcs.order_by("id").first()
    return ProductionEvent.objects.create(
        event_uuid=uuid.uuid4(), plant=station.production_line.plant,
        production_line=station.production_line, station=station, plc=plc, result=result,
        occurred_at=occurred_at, cycle_time_seconds=cycle_time,
        tag_values=tag_values if tag_values is not None else {"Result_MW3112": 1 if result == "PASS" else 2},
    )
