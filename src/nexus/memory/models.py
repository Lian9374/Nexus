"""Long-term memory data models and scope/lifecycle enums (P4.1.08 / P4.1.09)."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class MemoryType(StrEnum):
    WORKING = "WORKING"
    EPISODIC = "EPISODIC"
    SEMANTIC = "SEMANTIC"
    PROCEDURAL = "PROCEDURAL"


class MemoryScope(StrEnum):
    SESSION = "SESSION"
    USER = "USER"
    AGENT = "AGENT"
    PROJECT = "PROJECT"
    TENANT = "TENANT"


class MemoryStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"
    ARCHIVED = "ARCHIVED"
    DELETED = "DELETED"


class VerificationStatus(StrEnum):
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    USER_CONFIRMED = "USER_CONFIRMED"


class SensitivityLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class MemoryRetention(StrEnum):
    STANDARD = "STANDARD"
    PINNED = "PINNED"
    EPHEMERAL = "EPHEMERAL"


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    memory_id: str
    tenant_id: str
    owner_id: str
    agent_scope: str
    memory_type: MemoryType
    content: str
    source_reference: str
    source_type: str
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    confidence: float = 0.8
    sensitivity_level: SensitivityLevel = SensitivityLevel.LOW
    visibility_scope: MemoryScope = MemoryScope.USER
    retention_policy: MemoryRetention = MemoryRetention.STANDARD
    status: MemoryStatus = MemoryStatus.ACTIVE
    version: int = 1
    access_count: int = 0
    session_id: str | None = None
    project_id: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    last_accessed_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    expires_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "tenant_id": self.tenant_id,
            "owner_id": self.owner_id,
            "agent_scope": self.agent_scope,
            "session_id": self.session_id,
            "project_id": self.project_id,
            "memory_type": self.memory_type.value,
            "visibility_scope": self.visibility_scope.value,
            "content": self.content,
            "source_reference": self.source_reference,
            "source_type": self.source_type,
            "verification_status": self.verification_status.value,
            "confidence": self.confidence,
            "sensitivity_level": self.sensitivity_level.value,
            "retention_policy": self.retention_policy.value,
            "status": self.status.value,
            "version": self.version,
            "access_count": self.access_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_accessed_at": self.last_accessed_at,
            "expires_at": self.expires_at,
        }


@dataclass(frozen=True, slots=True)
class MemorySearchHit:
    record: MemoryRecord
    score: float
    relevance: float
    decay_score: float
