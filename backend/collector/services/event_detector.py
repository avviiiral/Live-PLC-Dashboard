from dataclasses import dataclass


@dataclass(frozen=True)
class ProductionResult:
    result: str
    raw_value: int


class ProductionEventDetector:
    """
    Detects one production event per PLC result cycle.

    Initial state requires observing the rearm value before accepting
    the first PASS or FAIL result.
    """

    def __init__(
        self,
        active_values: list[int],
        rearm_value: int = 0,
        result_mapping: dict[int, str] | None = None,
    ):
        if not active_values:
            raise ValueError("active_values cannot be empty.")

        if rearm_value in active_values:
            raise ValueError("rearm_value cannot be an active value.")

        self.active_values = set(active_values)
        self.rearm_value = rearm_value
        self.result_mapping = result_mapping or {
            1: "PASS",
            2: "FAIL",
        }

        missing = self.active_values - self.result_mapping.keys()
        if missing:
            raise ValueError(
                f"Missing result mappings for values: {sorted(missing)}"
            )

        self.armed = False

    def observe(self, value: int) -> ProductionResult | None:
        """
        Process one PLC result-register reading.

        Returns a ProductionResult only when a new production event
        is detected. All other readings return None.
        """

        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("PLC result value must be an integer.")

        if not -32768 <= value <= 32767:
            raise ValueError("PLC result value is outside signed INT16 range.")

        if value == self.rearm_value:
            self.armed = True
            return None

        if not self.armed:
            return None

        if value not in self.active_values:
            return None

        self.armed = False

        return ProductionResult(
            result=self.result_mapping[value],
            raw_value=value,
        )
