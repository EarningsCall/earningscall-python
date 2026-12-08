from typing import Optional


class BaseError(RuntimeError):
    """
    Base error
    """

    def __init__(self, msg=None):
        self.msg = msg

    def __str__(self):
        if self.msg:
            return str(self.msg)
        return ""


class ClientError(BaseError):
    """
    Used to return 4XX errors.
    """

    status: int = 400  # https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/400


class InsufficientApiAccessError(ClientError):
    pass


class InvalidApiKeyError(ClientError):
    pass


class SubscriptionPausedError(ClientError):
    """
    Raised on every API request while the subscription behind the API key is paused.

    A pause keeps the API key: resuming the subscription at ``resume_url`` restores access
    with the same key, so no code or configuration needs to change.

    This is deliberately not an ``InsufficientApiAccessError``. That error means one resource
    is outside the plan, and callers often skip it and carry on; a pause refuses every request,
    so skipping would hide the way back.
    """

    status: int = 403

    def __init__(
        self,
        msg: Optional[str] = None,
        resume_url: Optional[str] = None,
        documentation_url: Optional[str] = None,
        request_id: Optional[str] = None,
    ):
        super().__init__(msg)
        self.resume_url = resume_url
        self.documentation_url = documentation_url
        self.request_id = request_id
