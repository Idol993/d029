from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from datetime import datetime
from enum import Enum


class CanaryStageStatus(str, Enum):
    PENDING = "PENDING"
    DEPLOYING = "DEPLOYING"
    RUNNING = "RUNNING"
    MONITORING = "MONITORING"
    PASSED = "PASSED"
    PAUSED = "PAUSED"
    FAILED = "FAILED"
    ROLLBACK_TRIGGERED = "ROLLBACK_TRIGGERED"
    SKIPPED = "SKIPPED"


class RollbackTriggerType(str, Enum):
    CIRCUIT_BREAKER = "circuit_breaker"
    MANUAL = "manual"
    MONITOR_ALERT = "monitor_alert"
    HEALTH_CHECK_FAIL = "health_check_fail"
    DRILL = "drill"


class MetricCategory(str, Enum):
    INVENTORY = "inventory"
    EXPIRY = "expiry"
    GSP_DOCUMENT = "gsp_document"
    FINANCE = "finance"
    ORDER = "order"
    SYSTEM = "system"


class AdvanceDecision(str, Enum):
    ADVANCE = "ADVANCE"
    HOLD = "HOLD"
    EXTEND = "EXTEND"
    ROLLBACK = "ROLLBACK"


@dataclass
class MetricSnapshot:
    name: str
    category: str
    value: float
    threshold: float
    unit: str = ""
    breach: bool = False
    raw_data: Optional[Dict[str, Any]] = None
    warehouse_scope: Optional[List[str]] = None
    timestamp: Optional[datetime] = None


@dataclass
class CanaryStageConfig:
    stage_index: int
    stage_name: str
    warehouses: List[str]
    duration_minutes: int
    description: str = ""
    risk_level: str = "low"
    auto_advance: bool = True


@dataclass
class CanaryRunResult:
    release_id: str
    overall_status: CanaryStageStatus
    total_stages: int
    completed_stages: int = 0
    failed_stages: int = 0
    rollback_triggered: bool = False
    rollback_stage: Optional[int] = None
    rollback_reason: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    duration_minutes: Optional[float] = None
    stages: List[Dict[str, Any]] = field(default_factory=list)
    monitor_metrics: List[MetricSnapshot] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "release_id": self.release_id,
            "overall_status": self.overall_status.value,
            "total_stages": self.total_stages,
            "completed_stages": self.completed_stages,
            "failed_stages": self.failed_stages,
            "rollback_triggered": self.rollback_triggered,
            "rollback_stage": self.rollback_stage,
            "rollback_reason": self.rollback_reason,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_minutes": round(self.duration_minutes, 2) if self.duration_minutes else None,
            "stages": self.stages,
            "monitor_metrics": [
                {
                    "name": m.name, "category": m.category, "value": m.value,
                    "threshold": m.threshold, "unit": m.unit, "breach": m.breach,
                    "warehouse_scope": m.warehouse_scope,
                    "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                }
                for m in self.monitor_metrics
            ],
        }


@dataclass
class RollbackImpactReport:
    release_id: str
    rollback_id: str
    trigger_type: str
    trigger_metric: Optional[str]
    trigger_value: Optional[float]
    target_version: str
    affected_warehouses: List[Dict]
    affected_documents: Dict
    gsp_impact: Dict
    finance_impact: Dict
    root_cause_analysis: str
    corrective_actions: List[str]
    rollback_duration_seconds: float
    operator: Optional[str]
    is_drill: bool = False
    generated_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "release_id": self.release_id,
            "rollback_id": self.rollback_id,
            "trigger_type": self.trigger_type,
            "trigger_metric": self.trigger_metric,
            "trigger_value": self.trigger_value,
            "target_version": self.target_version,
            "affected_warehouses": self.affected_warehouses,
            "affected_documents": self.affected_documents,
            "gsp_impact": self.gsp_impact,
            "finance_impact": self.finance_impact,
            "root_cause_analysis": self.root_cause_analysis,
            "corrective_actions": self.corrective_actions,
            "rollback_duration_seconds": round(self.rollback_duration_seconds, 2),
            "operator": self.operator,
            "is_drill": self.is_drill,
            "generated_at": self.generated_at.isoformat() if self.generated_at else None,
        }
