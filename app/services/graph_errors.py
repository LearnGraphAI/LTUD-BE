"""Domain failures shared by preview, summary and graph operations."""


class GraphServiceError(Exception):
    def __init__(self, message: str, code: str, errors: dict | None = None):
        super().__init__(message)
        self.code = code
        self.errors = errors
