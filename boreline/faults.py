class Refusal(ValueError):
    """A structured refusal, optionally tied to one station of an ordered route."""

    def __init__(self, code, message, offset=None, station=None):
        super().__init__(message)
        self.code = code
        self.offset = offset
        self.station = station

    def at(self, station):
        """Keep the evidence, but record which route station produced it."""
        return Refusal(self.code, str(self), self.offset, station)

    def public(self):
        result = {"ok": False, "code": self.code, "message": str(self)}
        if self.offset is not None:
            result["offset"] = self.offset
        if self.station is not None:
            result["station"] = self.station
        return result
