from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from datetime import datetime
from enum import Enum


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    TIMEOUT = "TIMEOUT"
    POST_APPROVED = "POST_APPROVED"
    SKIPPED = "SKIPPED"


class ApprovalType(str, Enum):
    REGULAR = "regular"
    HOTFIX = "hotfix"


class ApprovalAction(str, Enum):
    ASSIGN = "ASSIGN"
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    DELEGATE = "DELEGATE"
    POST_APPROVE = "POST_APPROVE"
    TIMEOUT = "TIMEOUT"
    SKIP = "SKIP"


@dataclass
class ApprovalStageDef:
    stage: str
    name: str
    role: str
    description: str
    timeout_hours: int
    stage_order: int = 0
    parallel: bool = False
    default_approvers: List[str] = field(default_factory=list)


@dataclass
class ApprovalContext:
    release_id: str
    release_type: ApprovalType
    release_title: str
    target_version: str
    submitter_id: str
    submitter_name: str
    emergency_reason: Optional[str] = None
    deviation_report: Optional[str] = None
    created_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ApprovalActionLog:
    stage: str
    action: ApprovalAction
    operator_id: str
    operator_name: str
    comment: Optional[str] = None
    timestamp: Optional[datetime] = None


@dataclass
class ApprovalResult:
    release_id: str
    approval_type: ApprovalType
    overall_status: ApprovalStatus
    current_stage_index: int = 0
    total_stages: int = 0
    approved_count: int = 0
    rejected_count: int = 0
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    stages: List[Dict[str, Any]] = field(default_factory=list)
    action_logs: List[ApprovalActionLog] = field(default_factory=list)

    @property
    def is_passed(self) -> bool:
        return self.overall_status == ApprovalStatus.APPROVED

    @property
    def is_rejected(self) -> bool:
        return self.overall_status == ApprovalStatus.REJECTED

    @property
    def is_pending(self) -> bool:
        return self.overall_status in (ApprovalStatus.PENDING, ApprovalStatus.ASSIGNED, ApprovalStatus.IN_PROGRESS)

    @property
    def average_approval_hours(self) -> float:
        if self.approved_count == 0 or not self.started_at or not self.finished_at:
            return 0.0
        total = (self.finished_at - self.started_at).total_seconds() / 3600
        return total / self.approved_count

    def to_dict(self) -> Dict[str, Any]:
        return {
            "release_id": self.release_id,
            "approval_type": self.approval_type.value,
            "overall_status": self.overall_status.value,
            "current_stage_index": self.current_stage_index,
            "total_stages": self.total_stages,
            "approved_count": self.approved_count,
            "rejected_count": self.rejected_count,
            "is_passed": self.is_passed,
            "is_rejected": self.is_rejected,
            "average_approval_hours": round(self.average_approval_hours, 2),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_seconds": self.duration_seconds,
            "stages": self.stages,
            "action_logs": [
                {
                    "stage": al.stage,
                    "action": al.action.value,
                    "operator_id": al.operator_id,
                    "operator_name": al.operator_name,
                    "comment": al.comment,
                    "timestamp": al.timestamp.isoformat() if al.timestamp else None,
                }
                for al in self.action_logs
            ],
        }
