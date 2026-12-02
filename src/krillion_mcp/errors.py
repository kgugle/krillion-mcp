class KrillionError(Exception):
    """Public, stable error code. Never include upstream bodies or credentials."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
