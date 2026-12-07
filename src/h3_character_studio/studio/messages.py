from dataclasses import dataclass


class Notice(ValueError):
    """An actionable Studio error with a locale-independent presentation key."""

    def __init__(self, key, detail, values=None):
        super().__init__(detail)
        self.key = key
        self.values = values


@dataclass(frozen=True)
class Progress:
    key: str
    detail: str
    values: dict

    def message(self):
        return {"key": self.key, "values": self.values}
