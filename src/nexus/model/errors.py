"""Model call failures with safe, machine-readable diagnostics."""

from nexus.core.errors import ErrorCategory, ErrorInfo, NexusError, RetryHint
from nexus.core.model import TokenUsage


class GatewayError(NexusError):
    def __init__(
        self,
        code: str,
        *,
        stage: str = "protocol",
        status: int | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
        provider_code: str | None = None,
        provider_request_id: str | None = None,
    ) -> None:
        category = {
            "protocol": ErrorCategory.PROTOCOL,
            "configuration": ErrorCategory.CONFIGURATION,
            "budget": ErrorCategory.BUDGET,
            "deadline": ErrorCategory.TIMEOUT,
            "first_content": ErrorCategory.TIMEOUT,
            "read_idle": ErrorCategory.TIMEOUT,
            "connect_timeout": ErrorCategory.TIMEOUT,
        }.get(stage, ErrorCategory.MODEL)
        if code == "PERMISSION_DENIED":
            category = ErrorCategory.PERMISSION
        super().__init__(
            ErrorInfo(
                category=category,
                code=code,
                retry=RetryHint.POSSIBLE if retryable else RetryHint.NEVER,
            )
        )
        self.stage = stage
        self.status = status
        self.retry_after = retry_after
        self.provider_code = provider_code
        self.provider_request_id = provider_request_id
        self.emitted = False
        self.usage = TokenUsage()
