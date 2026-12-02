from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ProductionResult:
    result: str
    raw_value: int
    # Wall-clock time at which the processing value was first observed.
    cycle_started_at: datetime | None = None
    # Monotonic duration from an observed processing start to the final result.
    # None when the PLC exposes only the final result or timing is unreliable.
    cycle_time_seconds: float | None = None


class ProductionEventDetector:
    """Detect one result after an idle/rearm value for each PLC.

    The PLC result register may report either:
      * idle -> processing -> PASS/FAIL, or
      * idle -> PASS/FAIL.

    The processing value is optional for event detection. When it is observed,
    it is used to measure cycle time. When the PLC goes directly from idle to a
    final result, the production event is still emitted but cycle time remains
    unknown. A result is accepted only after that PLC has been observed idle,
    and the detector must observe idle again before accepting the next result.
    """

    def __init__(
        self,
        active_values: list[int],
        rearm_value: int = 0,
        processing_value: int = 3,
        result_mapping: dict[int, str] | None = None,
        max_poll_gap_seconds: float | None = None,
    ):
        if not active_values:
            raise ValueError("active_values cannot be empty.")
        if rearm_value in active_values:
            raise ValueError("rearm_value cannot be an active value.")
        if isinstance(processing_value, bool) or not isinstance(processing_value, int):
            raise TypeError("processing_value must be an integer.")
        if processing_value in active_values or processing_value == rearm_value:
            raise ValueError("processing_value must differ from idle and final values.")
        if max_poll_gap_seconds is not None and max_poll_gap_seconds <= 0:
            raise ValueError("max_poll_gap_seconds must be positive.")

        self.active_values = set(active_values)
        self.rearm_value = rearm_value
        self.processing_value = processing_value
        self.result_mapping = result_mapping or {1: "PASS", 2: "FAIL"}
        missing = self.active_values - self.result_mapping.keys()
        if missing:
            raise ValueError(f"Missing result mappings for values: {sorted(missing)}")
        self.max_poll_gap_seconds = max_poll_gap_seconds
        self.state = "waiting_idle"
        self._reset_timing()
        self._last_observed_monotonic: float | None = None

    @property
    def armed(self):
        return self.state == "waiting_processing"

    def _reset_timing(self) -> None:
        self._cycle_started_monotonic: float | None = None
        self._cycle_started_at: datetime | None = None
        self._timing_valid = False

    def invalidate_cycle_timing(self) -> None:
        """Mark the current cycle's timing unreliable (e.g. after a failed read)."""
        self._timing_valid = False

    def observe(
        self,
        value: int,
        observed_monotonic: float | None = None,
        observed_at: datetime | None = None,
    ) -> ProductionResult | None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("PLC result value must be an integer.")
        if not -32768 <= value <= 32767:
            raise ValueError("PLC result value is outside signed INT16 range.")

        if (
            self.state == "processing"
            and self.max_poll_gap_seconds is not None
            and observed_monotonic is not None
            and self._last_observed_monotonic is not None
            and observed_monotonic - self._last_observed_monotonic > self.max_poll_gap_seconds
        ):
            self.invalidate_cycle_timing()
        self._last_observed_monotonic = observed_monotonic

        # The first observed idle value arms this PLC. Idle also re-arms it
        # after every completed result, independently of other PLCs.
        if value == self.rearm_value:
            self.state = "waiting_processing"
            self._reset_timing()
            return None

        # Do not count a result already present when the collector starts:
        # each PLC must first be observed in its rearm/idle state.
        if self.state == "waiting_idle":
            return None

        # Seeing the optional processing value starts cycle-time measurement,
        # but it is not a prerequisite for recording a PASS/FAIL result.
        if self.state == "waiting_processing" and value == self.processing_value:
            self.state = "processing"
            self._cycle_started_monotonic = observed_monotonic
            self._cycle_started_at = observed_at
            self._timing_valid = observed_monotonic is not None
            return None

        if value in self.active_values:
            cycle_time = None
            if (
                self.state == "processing"
                and self._timing_valid
                and observed_monotonic is not None
                and self._cycle_started_monotonic is not None
                and observed_monotonic >= self._cycle_started_monotonic
            ):
                cycle_time = observed_monotonic - self._cycle_started_monotonic

            result = ProductionResult(
                result=self.result_mapping[value],
                raw_value=value,
                cycle_started_at=self._cycle_started_at if cycle_time is not None else None,
                cycle_time_seconds=cycle_time,
            )
            # Prevent duplicate events while the result register remains at
            # PASS/FAIL. The next result requires a newly observed idle value.
            self.state = "waiting_idle"
            self._reset_timing()
            return result

        return None
