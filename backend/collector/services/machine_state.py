"""Persist machine-state samples as one MachineStateInterval row per state transition."""
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Iterable

from django.db import transaction
from django.utils import timezone

from collector.services.station_runner import MachineStateSample
from core.models import MachineStateInterval, PLCDevice

UNKNOWN = MachineStateInterval.State.UNKNOWN


@dataclass(frozen=True)
class _Run:
    """Consecutive samples of one state: the first marks the transition, the last is the heartbeat."""

    first: MachineStateSample
    last_at: datetime


class MachineStateRecorder:
    """Write state transitions and heartbeats for one station's PLCs.

    Samples are queued before anything is written, so a database failure keeps
    every transition with its original timestamp for the next attempt. Repeated
    samples of the same state only move ``last_observed_at`` forward.

    A heartbeat gap longer than ``max_gap_seconds`` (collector stopped, crashed
    or stalled) closes the open interval at its last observation: the gap stays
    unknown time instead of being credited to the previous state. A shorter gap,
    such as a configuration reload, continues the same interval, so an idle
    episode keeps its identity and is never alerted twice.
    """

    def __init__(self, plant_id: str, line_id: str, station_id: str, max_gap_seconds: float):
        self.plant_id = plant_id
        self.line_id = line_id
        self.station_id = station_id
        self.max_gap_seconds = max_gap_seconds
        self._plcs: dict[str, tuple[int, int]] = {}
        self._open: dict[str, MachineStateInterval | None] = {}
        self._runs: dict[str, list[_Run]] = {}

    def __call__(self, samples: Iterable[MachineStateSample]) -> int:
        for sample in samples:
            runs = self._runs.setdefault(sample.plc_id, [])
            if runs and runs[-1].first.state == sample.state:
                runs[-1] = replace(runs[-1], last_at=max(runs[-1].last_at, sample.observed_at))
            else:
                runs.append(_Run(sample, sample.observed_at))
        written = 0
        for plc_id, runs in self._runs.items():
            while runs:
                try:
                    self._apply(plc_id, runs[0])
                except Exception:
                    # Reload the open row next time; the write may have half-succeeded.
                    self._open.pop(plc_id, None)
                    raise
                runs.pop(0)
                written += 1
        return written

    def _plc(self, plc_id: str) -> tuple[int, int]:
        if plc_id not in self._plcs:
            self._plcs[plc_id] = PLCDevice.objects.values_list("pk", "station_id").get(
                plc_id=plc_id, station__station_id=self.station_id,
                station__production_line__line_id=self.line_id,
                station__production_line__plant__plant_id=self.plant_id,
            )
        return self._plcs[plc_id]

    def _open_row(self, plc_id: str) -> MachineStateInterval | None:
        if plc_id not in self._open:
            plc_pk, _ = self._plc(plc_id)
            self._open[plc_id] = MachineStateInterval.objects.filter(plc_id=plc_pk, ended_at__isnull=True).first()
        return self._open[plc_id]

    def _apply(self, plc_id: str, run: _Run) -> None:
        sample = run.first
        open_row = self._open_row(plc_id)
        continuous = (
            open_row is not None
            and (sample.observed_at - open_row.last_observed_at).total_seconds() <= self.max_gap_seconds
        )
        if continuous and open_row is not None and open_row.state == sample.state:
            if run.last_at > open_row.last_observed_at:
                MachineStateInterval.objects.filter(pk=open_row.pk).update(
                    last_observed_at=run.last_at, updated_at=timezone.now(),
                )
                open_row.last_observed_at = run.last_at
            return

        if not continuous or open_row is None or sample.state == UNKNOWN:
            # Close at the last reliable observation; nothing after it is assumed.
            boundary = open_row.last_observed_at if open_row else sample.observed_at
        else:
            # Guards against a wall clock that stepped backwards.
            boundary = max(sample.observed_at, open_row.last_observed_at)
        started_at = boundary if continuous else sample.observed_at
        plc_pk, station_pk = self._plc(plc_id)
        with transaction.atomic():
            if open_row is not None:
                MachineStateInterval.objects.filter(pk=open_row.pk).update(
                    ended_at=boundary, last_observed_at=boundary,
                    next_state=sample.state if continuous else "", updated_at=timezone.now(),
                )
            row = MachineStateInterval.objects.create(
                station_id=station_pk, plc_id=plc_pk, state=sample.state,
                previous_state=open_row.state if continuous and open_row is not None else "",
                started_at=started_at, last_observed_at=max(run.last_at, started_at),
                source_tag=sample.source_tag, raw_value=sample.raw_value,
                connection_status=sample.connection_status, detail=sample.detail[:2000],
            )
        self._open[plc_id] = row
