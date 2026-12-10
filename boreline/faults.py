class Refusal(ValueError):
    def __init__(self, code, message, offset=None):
        super().__init__(message)
        self.code = code
        self.offset = offset

    def public(self):
        result = {"ok": False, "code": self.code, "message": str(self)}
        if self.offset is not None:
            result["offset"] = self.offset
        return result
