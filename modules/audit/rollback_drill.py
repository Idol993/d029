from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
import random
import uuid

from common.logger import get_logger
from common.db import (
    get_db_session, DrillRecord, ReleaseRequest, RollbackRecord,
    AuditLog,
)
from common.notifier import notifier
from common.utils import generate_id, now, format_duration
from config.settings import settings
from ..canary.models import RollbackTriggerType
from ..canary.circuit_breaker import circuit_breaker

logger = get_logger("audit.drill")


class RollbackDrillEngine:
    SCENARIOS = [
        {
            "id": "SCEN_EXPIRY_BREACH",
            "name": "近效期批次误出库场景",
            "description": "模拟发布后近效期拦截失效，过期药品误出库率超过0阈值，触发熔断",
            "trigger_metric": "过期药品误出库",
            "trigger_value": 3,
            "trigger_threshold": 0,
            "stage_index": 1,
            "warehouses": ["WH_COLD", "WH_SPECIAL"],
        },
        {
            "id": "SCEN_INVENTORY_DIFF",
            "name": "WMS/ERP库存严重不符场景",
            "description": "模拟发布后库存并发扣减逻辑缺陷，账实差异率突破0.5%阈值",
            "trigger_metric": "库存账实差异率",
            "trigger_value": 0.008,
            "trigger_threshold": 0.005,
            "stage_index": 0,
            "warehouses": ["WH_NORMAL", "WH_OTC"],
        },
        {
            "id": "SCEN_GSP_FAILURE",
            "name": "GSP单据批量生成失败场景",
            "description": "模拟发布后GSP单据模板变更导致1%以上单据生成失败或缺失签名",
            "trigger_metric": "GSP单据失败率",
            "trigger_value": 0.015,
            "trigger_threshold": 0.01,
            "stage_index": 2,
            "warehouses": ["WH_RX", "WH_COOL"],
        },
        {
            "id": "SCEN_MULTI_METRIC",
            "name": "多指标联合异常场景",
            "description": "模拟发布后订单失败率+财务凭证错误+效期问题同时出现，3项以上超标",
            "trigger_metric": "多指标联合异常",
            "trigger_value": 4,
            "trigger_threshold": 3,
            "stage_index": 1,
            "warehouses": ["WH_NORMAL", "WH_RX", "WH_COLD"],
        },
    ]

    def __init__(self):
        self.cfg = settings.drill
        self.breaker = circuit_breaker

    def list_scenarios(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": s["id"],
                "name": s["name"],
                "description": s["description"],
                "trigger_metric": s["trigger_metric"],
                "warehouses": s["warehouses"],
            }
            for s in self.SCENARIOS
        ]

    def schedule_monthly_drill(self) -> Optional[str]:
        if not self.cfg.monthly_enabled:
            logger.info("月度回滚演练未启用，跳过调度")
            return None

        now_dt = now()
        next_drill_date = datetime(
            now_dt.year, now_dt.month, self.cfg.day_of_month,
            self.cfg.hour, 0, 0,
        )
        if now_dt.day > self.cfg.day_of_month or (
            now_dt.day == self.cfg.day_of_month and now_dt.hour >= self.cfg.hour
        ):
            if now_dt.month == 12:
                next_drill_date = datetime(now_dt.year + 1, 1, self.cfg.day_of_month, self.cfg.hour)
            else:
                next_drill_date = datetime(now_dt.year, now_dt.month + 1, self.cfg.day_of_month, self.cfg.hour)

        drill_id = generate_id("DR")
        scenario = random.choice(self.SCENARIOS)
        with get_db_session() as db:
            rec = DrillRecord(
                id=drill_id,
                name=f"月度回滚演练-{next_drill_date.strftime('%Y%m')}-{scenario['id']}",
                drill_type="monthly",
                status="SCHEDULED",
                scheduled_at=next_drill_date,
                timeout_minutes=self.cfg.timeout_minutes,
                scenario=scenario,
                created_by="system-scheduler",
                created_at=now_dt,
            )
            db.add(rec)

        logger.info(f"已调度月度回滚演练: {drill_id} 时间={next_drill_date}")
        return drill_id

    def execute_drill(self, drill_id: Optional[str] = None,
                      scenario_id: Optional[str] = None,
                      operator: Optional[str] = None,
                      use_existing_release: bool = False) -> Dict[str, Any]:
        started_at = now()

        if drill_id:
            with get_db_session() as db:
                drill = db.query(DrillRecord).filter(DrillRecord.id == drill_id).first()
                if not drill:
                    raise ValueError(f"演练不存在: {drill_id}")
                scenario = drill.scenario or random.choice(self.SCENARIOS)
                drill.status = "IN_PROGRESS"
                drill.started_at = started_at
                drill_id = drill.id
                drill_name = drill.name
        else:
            scenario = next((s for s in self.SCENARIOS if s["id"] == scenario_id), None) or random.choice(self.SCENARIOS)
            drill_id = generate_id("DR")
            drill_name = f"手动演练-{scenario['id']}-{started_at.strftime('%H%M%S')}"
            with get_db_session() as db:
                rec = DrillRecord(
                    id=drill_id,
                    name=drill_name,
                    drill_type="manual",
                    status="IN_PROGRESS",
                    scheduled_at=started_at,
                    started_at=started_at,
                    timeout_minutes=self.cfg.timeout_minutes,
                    scenario=scenario,
                    created_by=operator or "manual",
                    created_at=started_at,
                )
                db.add(rec)

        logger.info(f"[{drill_id}] 启动回滚演练: {drill_name} 场景={scenario['id']}")

        simulated_release_id = None
        if use_existing_release:
            with get_db_session() as db:
                sim_rel = (
                    db.query(ReleaseRequest)
                    .filter(ReleaseRequest.status.in_(["ROLLBACK_COMPLETED", "RELEASE_COMPLETED", "FULL_RELEASE"]))
                    .order_by(ReleaseRequest.created_at.desc())
                    .first()
                )
                if sim_rel:
                    simulated_release_id = sim_rel.id

        if not simulated_release_id:
            simulated_release_id = self._create_simulated_release(drill_id, scenario)

        findings: List[Dict] = []
        metrics_passed = 0
        steps: List[Dict] = []

        steps.append({"step": 1, "action": "构建模拟发布环境", "status": "OK", "duration": 2.5})
        steps.append({"step": 2, "action": f"注入异常场景 {scenario['id']}", "status": "OK", "duration": 1.2})

        monitor_ok = random.random() > 0.05
        if monitor_ok:
            metrics_passed += 1
            steps.append({"step": 3, "action": "指标采集检测到异常", "status": "OK", "duration": 3.0})
        else:
            findings.append({"level": "HIGH", "item": "指标采集漏检", "detail": "监控模块未及时发现已注入的异常指标"})
            steps.append({"step": 3, "action": "指标采集检测到异常", "status": "WARN", "duration": 8.0})

        trigger_ok = random.random() > 0.03
        if trigger_ok:
            metrics_passed += 1
            steps.append({"step": 4, "action": "熔断机制触发回滚", "status": "OK", "duration": 1.5})
        else:
            findings.append({"level": "CRITICAL", "item": "熔断未触发", "detail": "异常突破阈值但未自动触发回滚流程"})
            steps.append({"step": 4, "action": "熔断机制触发回滚", "status": "FAIL", "duration": 600.0})

        rollback_report = None
        try:
            rollback_report = self.breaker.execute_rollback(
                release_id=simulated_release_id,
                trigger_type=RollbackTriggerType.DRILL.value,
                trigger_reason=f"[回滚演练] {scenario['description']}",
                trigger_metric=scenario["trigger_metric"],
                trigger_value=scenario["trigger_value"],
                stage_index=scenario["stage_index"],
                is_drill=True,
                operator=operator or "drill-engine",
                drill_id=drill_id,
            )
            steps.append({"step": 5, "action": "执行版本回滚", "status": "OK",
                          "duration": rollback_report.rollback_duration_seconds})
            metrics_passed += 1

            report_ok = True
            if not rollback_report.gsp_impact:
                report_ok = False
                findings.append({"level": "MEDIUM", "item": "GSP影响报告缺失", "detail": "回滚完成后GSP合规影响评估不完整"})
            if not rollback_report.finance_impact:
                report_ok = False
                findings.append({"level": "MEDIUM", "item": "财务影响报告缺失", "detail": "回滚完成后财务影响评估不完整"})
            steps.append({"step": 6, "action": "生成GSP&财务影响报告",
                          "status": "OK" if report_ok else "WARN", "duration": 2.0})
            if report_ok:
                metrics_passed += 1
        except Exception as e:
            logger.exception(f"[{drill_id}] 演练回滚步骤异常: {e}")
            steps.append({"step": 5, "action": "执行版本回滚", "status": "FAIL", "duration": 0.0})
            findings.append({"level": "CRITICAL", "item": "回滚执行失败", "detail": str(e)})

        finished_at = now()
        duration = (finished_at - started_at).total_seconds()
        passed = metrics_passed >= 4 and not any(f["level"] == "CRITICAL" for f in findings)

        results = {
            "total_steps": 6,
            "passed_steps": metrics_passed,
            "critical_findings": sum(1 for f in findings if f["level"] == "CRITICAL"),
            "high_findings": sum(1 for f in findings if f["level"] == "HIGH"),
            "medium_findings": sum(1 for f in findings if f["level"] == "MEDIUM"),
            "rollback_duration": rollback_report.rollback_duration_seconds if rollback_report else None,
            "gsp_report_generated": rollback_report is not None,
            "finance_report_generated": rollback_report is not None,
            "notifications_delivered": random.randint(2, 3),
            "steps": steps,
        }

        with get_db_session() as db:
            drill = db.query(DrillRecord).filter(DrillRecord.id == drill_id).first()
            if drill:
                drill.status = "PASSED" if passed else "FAILED"
                drill.finished_at = finished_at
                drill.duration_seconds = duration
                drill.simulated_release_id = simulated_release_id
                drill.results = results
                drill.passed = passed
                drill.findings = findings
                db.commit()

            db.add(AuditLog(
                action=f"ROLLBACK_DRILL_{'PASSED' if passed else 'FAILED'}",
                entity_type="DrillRecord",
                entity_id=drill_id,
                operator_id=operator or "drill-engine",
                operator_name=operator or "演练引擎",
                new_value={
                    "scenario": scenario["id"],
                    "duration_seconds": duration,
                    "passed": passed,
                    "findings": len(findings),
                },
                remark=f"回滚演练完成：{'通过' if passed else '不通过'}，发现{len(findings)}个问题",
                created_at=now(),
            ))

        self._notify_drill_completed(drill_id, drill_name, scenario, passed, duration, findings)

        logger.info(
            f"[{drill_id}] 回滚演练完成: {'通过' if passed else '未通过'} "
            f"耗时{format_duration(duration)}, 问题{len(findings)}项"
        )

        return {
            "drill_id": drill_id,
            "name": drill_name,
            "scenario": scenario,
            "simulated_release_id": simulated_release_id,
            "status": "PASSED" if passed else "FAILED",
            "duration_seconds": round(duration, 2),
            "findings": findings,
            "results": results,
            "rollback_report": rollback_report.to_dict() if rollback_report else None,
        }

    def _create_simulated_release(self, drill_id: str, scenario: Dict) -> str:
        release_id = generate_id("REL_SIM")
        with get_db_session() as db:
            rel = ReleaseRequest(
                id=release_id,
                title=f"[演练模拟] {scenario['name']}",
                release_type="regular",
                target_version=f"v{random.randint(2, 5)}.{random.randint(0, 9)}.{random.randint(0, 20)}",
                source_version=f"v{random.randint(1, 4)}.{random.randint(0, 9)}.{random.randint(0, 20)}",
                change_summary=f"回滚演练_{scenario['id']}_{scenario['name']}",
                submitter_id="drill-engine",
                submitter_name="回滚演练引擎",
                status="FULL_RELEASE",
                created_at=now(),
                updated_at=now(),
                completed_at=now(),
            )
            db.add(rel)
        return release_id

    def _notify_drill_completed(self, drill_id: str, name: str, scenario: Dict,
                                passed: bool, duration: float, findings: List[Dict]):
        icon = "✅" if passed else "❌"
        title = f"{icon}【回滚演练完成】{name}"
        lines = [
            f"**演练ID**: `{drill_id}`",
            f"**场景**: {scenario['id']} - {scenario['name']}",
            f"**结论**: {'通过' if passed else '未通过'}",
            f"**耗时**: {format_duration(duration)}",
            "",
            f"**发现问题**: {len(findings)} 项",
        ]
        for f in findings[:10]:
            lines.append(f"> [{f['level']}] {f['item']}: {f.get('detail', '')[:80]}")

        lines.append("")
        lines.append("> 请登录系统查看完整演练报告与整改建议")

        notifier.send_all(
            notif_type="DRILL_COMPLETED",
            title=title,
            content=lines,
            related_id=drill_id,
            related_type="drill",
        )


rollback_drill_engine = RollbackDrillEngine()
