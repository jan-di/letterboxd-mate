class LetterboxdError(Exception):
    """Base class for all Letterboxd client errors. Messages are safe to show to users."""


class NotFound(LetterboxdError):
    pass


class InvalidRequest(LetterboxdError):
    pass


class RateLimited(LetterboxdError):
    def __init__(
        self, message: str = "Letterboxd rate limit hit.", retry_after: float | None = None
    ):
        super().__init__(message)
        self.retry_after = retry_after


class AuthFailed(LetterboxdError):
    pass


class Unavailable(LetterboxdError):
    pass
