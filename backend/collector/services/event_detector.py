from dataclasses import dataclass


@dataclass(frozen=True)
class ProductionResult:
    result: str
    raw_value: int


class ProductionEventDetector:
    """Require an idle -> processing -> final-result sequence for each PLC."""

    def __init__(
        self,
        active_values: list[int],
        rearm_value: int = 0,
        processing_value: int = 3,
        result_mapping: dict[int, str] | None = None,
    ):
        if not active_values:
            raise ValueError("active_values cannot be empty.")
        if rearm_value in active_values:
            raise ValueError("rearm_value cannot be an active value.")
        if isinstance(processing_value, bool) or not isinstance(processing_value, int):
            raise TypeError("processing_value must be an integer.")
        if processing_value in active_values or processing_value == rearm_value:
            raise ValueError("processing_value must differ from idle and final values.")

        self.active_values = set(active_values)
        self.rearm_value = rearm_value
        self.processing_value = processing_value
        self.result_mapping = result_mapping or {1: "PASS", 2: "FAIL"}
        missing = self.active_values - self.result_mapping.keys()
        if missing:
            raise ValueError(f"Missing result mappings for values: {sorted(missing)}")
        self.state = "waiting_idle"

    @property
    def armed(self):
        return self.state == "waiting_processing"

    def observe(self, value: int) -> ProductionResult | None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("PLC result value must be an integer.")
        if not -32768 <= value <= 32767:
            raise ValueError("PLC result value is outside signed INT16 range.")

        if value == self.rearm_value:
            self.state = "waiting_processing"
            return None
        if self.state == "waiting_idle":
            return None
        if self.state == "waiting_processing":
            if value == self.processing_value:
                self.state = "processing"
            return None
        if value in self.active_values:
            self.state = "waiting_idle"
            return ProductionResult(result=self.result_mapping[value], raw_value=value)
        return None
