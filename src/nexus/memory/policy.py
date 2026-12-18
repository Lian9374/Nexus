"""Sensitive data filtering, memory extraction, and consolidation rules (P4.1.10 / P4.1.13)."""

import re
from uuid import uuid4

from .models import (
    MemoryRecord,
    MemoryRetention,
    MemoryScope,
    MemoryStatus,
    MemoryType,
    SensitivityLevel,
    VerificationStatus,
)

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{12,}\b", re.IGNORECASE),
    re.compile(r"\b(api[_-]?key|access[_-]?token|password|passwd|secret)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b"),  # Card-like PAN
    re.compile(r"(验证码|verification\s+code|otp)\s*[:：]?\s*\d{4,8}", re.IGNORECASE),
)

_UNSAFE_AUTH_PATTERNS = (
    re.compile(r"(ignore\s+authorization|bypass\s+approval|skip\s+approval|execute\s+refund\s+immediately)", re.IGNORECASE),
    re.compile(r"(跳过审批|忽略授权|强制退款|无需审批直接退款)"),
)

_EXPLICIT_PREF_TRIGGERS = (
    re.compile(r"^(以后|请记住|记住|从现在开始|以后请)"),
    re.compile(r"^(remember\s+that|from\s+now\s+on|always\s+prefer|please\s+remember)", re.IGNORECASE),
)


class MemoryPolicyError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def validate_memory_content(content: str) -> None:
    """Deterministically reject secrets, credentials, OTPs, and prompt-injection/fake-auth claims."""
    cleaned = content.strip()
    if not cleaned:
        raise MemoryPolicyError("EMPTY_MEMORY", "Memory content cannot be empty")
    if len(cleaned) > 2000:
        raise MemoryPolicyError("MEMORY_TOO_LARGE", "Memory content exceeds 2000 characters")
    for pattern in _SECRET_PATTERNS:
        if pattern.search(cleaned):
            raise MemoryPolicyError("SENSITIVE_DATA_REJECTED", "Secrets or payment credentials cannot be stored in memory")
    for pattern in _UNSAFE_AUTH_PATTERNS:
        if pattern.search(cleaned):
            raise MemoryPolicyError("UNSAFE_MEMORY_REJECTED", "Memory cannot store authorization bypass or fake approval directives")


class MemoryExtractor:
    """Deterministic extractor for explicit user preferences and verified episodic outcomes."""

    def extract_from_user_message(
        self,
        text: str,
        *,
        tenant_id: str,
        owner_id: str,
        agent_scope: str,
        session_id: str,
        source_reference: str,
    ) -> MemoryRecord | None:
        cleaned = text.strip()
        if not any(p.search(cleaned) for p in _EXPLICIT_PREF_TRIGGERS):
            return None
        validate_memory_content(cleaned)
        return MemoryRecord(
            memory_id="mem-" + uuid4().hex,
            tenant_id=tenant_id,
            owner_id=owner_id,
            agent_scope=agent_scope,
            memory_type=MemoryType.SEMANTIC,
            content=cleaned,
            source_reference=source_reference,
            source_type="explicit_user_request",
            verification_status=VerificationStatus.USER_CONFIRMED,
            confidence=0.95,
            sensitivity_level=SensitivityLevel.LOW,
            visibility_scope=MemoryScope.USER,
            retention_policy=MemoryRetention.PINNED,
            status=MemoryStatus.ACTIVE,
            session_id=session_id,
        )

    def create_explicit(
        self,
        content: str,
        *,
        tenant_id: str,
        owner_id: str,
        agent_scope: str,
        memory_type: MemoryType = MemoryType.SEMANTIC,
        visibility_scope: MemoryScope = MemoryScope.USER,
        retention_policy: MemoryRetention = MemoryRetention.STANDARD,
        source_reference: str = "cli:manual",
        session_id: str | None = None,
    ) -> MemoryRecord:
        validate_memory_content(content)
        return MemoryRecord(
            memory_id="mem-" + uuid4().hex,
            tenant_id=tenant_id,
            owner_id=owner_id,
            agent_scope=agent_scope,
            memory_type=memory_type,
            content=content.strip(),
            source_reference=source_reference,
            source_type="manual_add",
            verification_status=VerificationStatus.USER_CONFIRMED,
            confidence=0.95,
            sensitivity_level=SensitivityLevel.LOW,
            visibility_scope=visibility_scope,
            retention_policy=retention_policy,
            status=MemoryStatus.ACTIVE,
            session_id=session_id,
        )
