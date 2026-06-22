from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from datetime import datetime
from enum import Enum


class CheckStatus(str, Enum):
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    WARNING = "WARNING"
    SKIPPED = "SKIPPED"
    ERROR = "ERROR"


class CheckSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass
class CheckDetailItem:
    key: str
    label: str
    value: Any
    status: str = "normal"
    remark: Optional[str] = None


@dataclass
class SingleCheckResult:
    category: str
    check_name: str
    status: CheckStatus = CheckStatus.RUNNING
    severity: CheckSeverity = CheckSeverity.HIGH
    actual_value: Optional[Any] = None
    threshold_value: Optional[Any] = None
    pass_rate: Optional[float] = None
    result_summary: str = ""
    fix_suggestion: str = ""
    details: List[CheckDetailItem] = field(default_factory=list)
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "check_name": self.check_name,
            "status": self.status.value,
            "severity": self.severity.value,
            "actual_value": self.actual_value,
            "threshold_value": self.threshold_value,
            "pass_rate": self.pass_rate,
            "result_summary": self.result_summary,
            "fix_suggestion": self.fix_suggestion,
            "details": [d.__dict__ for d in self.details],
            "error_message": self.error_message,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_seconds": self.duration_seconds,
        }


@dataclass
class PreCheckSummary:
    release_id: str
    total_checks: int = 0
    passed: int = 0
    failed: int = 0
    warnings: int = 0
    errors: int = 0
    skipped: int = 0
    overall_status: CheckStatus = CheckStatus.RUNNING
    check_results: List[SingleCheckResult] = field(default_factory=list)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None

    @property
    def is_blocking(self) -> bool:
        return any(
            r.status in (CheckStatus.FAILED, CheckStatus.ERROR)
            and r.severity in (CheckSeverity.CRITICAL, CheckSeverity.HIGH)
            for r in self.check_results
        )

    @property
    def passed_rate(self) -> float:
        if self.total_checks == 0:
            return 0.0
        return self.passed / self.total_checks

    def to_dict(self) -> Dict[str, Any]:
        return {
            "release_id": self.release_id,
            "total_checks": self.total_checks,
            "passed": self.passed,
            "failed": self.failed,
            "warnings": self.warnings,
            "errors": self.errors,
            "skipped": self.skipped,
            "overall_status": self.overall_status.value,
            "is_blocking": self.is_blocking,
            "passed_rate": f"{self.passed_rate * 100:.2f}%",
            "check_results": [r.to_dict() for r in self.check_results],
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_seconds": self.duration_seconds,
        }
