class KinoheldError(Exception):
    """Base class for all Kinoheld client errors. Messages are safe to show to users."""


class InvalidRequest(KinoheldError):
    pass


class RateLimited(KinoheldError):
    def __init__(self, message: str = "Kinoheld rate limit hit.", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class Unavailable(KinoheldError):
    pass
