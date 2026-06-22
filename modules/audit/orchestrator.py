from typing import Dict, Any, Optional
from datetime import datetime
import random

from common.logger import get_logger
from .rollback_drill import rollback_drill_engine
from .report_generator import report_generator
from .compliance_audit import compliance_auditor

logger = get_logger("audit.orchestrator")


class AuditOrchestrator:
    def __init__(self):
        self.drill = rollback_drill_engine
        self.report = report_generator
        self.audit = compliance_auditor

    def run_drill(self, scenario_id: Optional[str] = None, operator: Optional[str] = None,
                  drill_id: Optional[str] = None, use_existing_release: bool = False) -> Dict[str, Any]:
        return self.drill.execute_drill(
            drill_id=drill_id, scenario_id=scenario_id, operator=operator,
            use_existing_release=use_existing_release,
        )

    def schedule_monthly_drill(self) -> Optional[str]:
        return self.drill.schedule_monthly_drill()

    def list_drill_scenarios(self):
        return self.drill.list_scenarios()

    def generate_weekly_operation_report(self, week_end: Optional[datetime] = None) -> Dict[str, Any]:
        return self.report.generate_weekly_report(week_end)

    def generate_compliance_audit(self, period_days: int = 90) -> Dict[str, Any]:
        return self.audit.generate_compliance_report(period_days)


audit_orchestrator = AuditOrchestrator()
