class Refusal(ValueError):
    def __init__(self, code, message, offset=None, slot=None):
        super().__init__(message)
        self.code = code
        self.offset = offset
        self.slot = slot

    def public(self):
        result = {"ok": False, "code": self.code, "message": str(self)}
        if self.offset is not None:
            result["offset"] = self.offset
        if self.slot is not None:
            result["slot"] = self.slot
        return result
