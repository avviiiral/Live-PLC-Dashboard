"""Persist the latest PLC readings as one in-place snapshot row per PLC."""
import logging
from typing import Iterable

from core.models import PLCDevice, PLCLiveSnapshot
from collector.services.station_runner import PLCReadingState

logger = logging.getLogger(__name__)

MAX_ERROR_LENGTH = 2000
SNAPSHOT_UPDATE_FIELDS = [
    "connection_status", "tag_values", "last_success_at",
    "last_attempt_at", "last_error", "updated_at",
]


class LiveSnapshotWriter:
    """Upserts ``PLCLiveSnapshot`` rows for one station's PLCs.

    One INSERT ... ON CONFLICT (plc) DO UPDATE statement per poll keeps exactly
    one row per PLC. ``PLCDevice.connection_status``/``last_error``/
    ``last_seen_at`` are updated only when a PLC's status changes, so the
    configuration rows are not rewritten on every poll.
    """

    def __init__(self, plant_id: str, line_id: str, station_id: str):
        self.plant_id = plant_id
        self.line_id = line_id
        self.station_id = station_id
        self._plc_pks: dict[str, int] = {}
        self._last_status: dict[str, str] = {}

    def _resolve(self, plc_codes: Iterable[str]) -> None:
        missing = [code for code in plc_codes if code not in self._plc_pks]
        if not missing:
            return
        rows = PLCDevice.objects.filter(
            plc_id__in=missing, station__station_id=self.station_id,
            station__production_line__line_id=self.line_id,
            station__production_line__plant__plant_id=self.plant_id,
        ).values_list("plc_id", "pk")
        self._plc_pks.update(dict(rows))

    def __call__(self, states: Iterable[PLCReadingState]) -> int:
        states = list(states)
        self._resolve(state.plc_id for state in states)
        snapshots = []
        transitions = []
        for state in states:
            pk = self._plc_pks.get(state.plc_id)
            if pk is None:
                continue
            error = (state.last_error or "")[:MAX_ERROR_LENGTH]
            snapshots.append(PLCLiveSnapshot(
                plc_id=pk, connection_status=state.status, tag_values=dict(state.tag_values),
                last_success_at=state.last_success_at, last_attempt_at=state.last_attempt_at,
                last_error=error,
            ))
            if self._last_status.get(state.plc_id) != state.status:
                transitions.append((pk, state, error))
        if snapshots:
            PLCLiveSnapshot.objects.bulk_create(
                snapshots, update_conflicts=True, unique_fields=["plc"],
                update_fields=SNAPSHOT_UPDATE_FIELDS,
            )
        for pk, state, error in transitions:
            PLCDevice.objects.filter(pk=pk).update(
                connection_status=state.status, last_error=error,
                last_seen_at=state.last_success_at,
            )
            self._last_status[state.plc_id] = state.status
        return len(snapshots)
