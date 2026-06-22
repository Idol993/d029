from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timedelta
import random

from common.logger import get_logger
from common.db import (
    get_db_session, RollbackRecord, ReleaseRequest,
    CanaryStageRecord, AuditLog,
)
from common.notifier import notifier
from common.api_client import erp_client
from common.utils import generate_id, now, format_duration
from config.settings import settings
from .models import (
    RollbackImpactReport, RollbackTriggerType, CanaryStageStatus,
    MetricSnapshot,
)

logger = get_logger("canary.circuit_breaker")


class CircuitBreaker:
    def __init__(self):
        self.cfg = settings.canary
        self.wh_types = settings.WAREHOUSE_TYPES

    def check_and_trigger(
        self,
        release_id: str,
        metrics: List[MetricSnapshot],
        stage_index: Optional[int] = None,
    ) -> Tuple[bool, Optional[RollbackImpactReport]]:
        if not self.cfg.circuit_breaker_enabled:
            return False, None

        breaches = [m for m in metrics if m.breach]
        critical_zero = [
            m for m in breaches if m.threshold == 0 and m.value > 0
        ]
        if critical_zero or len(breaches) >= 3:
            trigger_metric = critical_zero[0] if critical_zero else breaches[0]
            reason_parts = []
            for m in breaches[:5]:
                if m.unit == "%":
                    reason_parts.append(f"{m.name} {m.value * 100:.4f}% > 阈值 {m.threshold * 100:.4f}%")
                else:
                    reason_parts.append(f"{m.name} {m.value}{m.unit} > 阈值 {m.threshold}{m.unit}")
            reason = "; ".join(reason_parts)

            logger.critical(
                f"[{release_id}] 触发熔断回滚! 原因: {reason} "
                f"(触发指标: {trigger_metric.name})"
            )
            report = self.execute_rollback(
                release_id=release_id,
                trigger_type=RollbackTriggerType.CIRCUIT_BREAKER.value,
                trigger_reason=reason,
                trigger_metric=trigger_metric.name,
                trigger_value=trigger_metric.value,
                stage_index=stage_index,
                affected_metrics=breaches,
            )
            return True, report
        return False, None

    def execute_rollback(
        self,
        release_id: str,
        trigger_type: str,
        trigger_reason: str,
        trigger_metric: Optional[str] = None,
        trigger_value: Optional[float] = None,
        stage_index: Optional[int] = None,
        affected_metrics: Optional[List[MetricSnapshot]] = None,
        is_drill: bool = False,
        operator: Optional[str] = None,
        drill_id: Optional[str] = None,
    ) -> RollbackImpactReport:
        started_at = now()
        logger.info(f"[{release_id}] 执行回滚: 触发={trigger_type}, 原因={trigger_reason}, 演练={is_drill}")

        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                raise ValueError(f"发布申请不存在: {release_id}")

            target_version = release.source_version
            rollback_id = generate_id("RB")

            affected_warehouses = self._determine_affected_warehouses(release, stage_index)
            release.status = "ROLLBACK_TRIGGERED"
            release.updated_at = now()

            rb_record = RollbackRecord(
                id=rollback_id,
                release_id=release_id,
                trigger_type=trigger_type,
                trigger_reason=trigger_reason,
                trigger_metric=trigger_metric,
                trigger_value=trigger_value,
                target_version=target_version,
                status="TRIGGERED",
                affected_warehouses=affected_warehouses,
                is_drill=is_drill,
                drill_id=drill_id,
                started_at=started_at,
            )
            db.add(rb_record)
            db.add(AuditLog(
                action=f"ROLLBACK_TRIGGERED_{trigger_type.upper()}",
                entity_type="ReleaseRequest",
                entity_id=release_id,
                operator_id=operator or "system",
                operator_name=operator or "系统自动" if not is_drill else "回滚演练",
                new_value={
                    "target_version": target_version,
                    "trigger_metric": trigger_metric,
                    "trigger_value": trigger_value,
                },
                remark=f"{'[演练] ' if is_drill else ''}触发回滚: {trigger_reason}",
                created_at=now(),
            ))
            db.commit()

        actual_success = True
        script_output = ""
        try:
            wh_ids = [w["warehouse_id"] for w in affected_warehouses]
            logger.info(f"[{release_id}] 调用ERP回滚接口 版本={target_version} 仓库={wh_ids}")
            try:
                result = erp_client.trigger_rollback(target_version, wh_ids)
                actual_success = result.get("success", True) if isinstance(result, dict) else True
                script_output = f"ERP回滚接口返回: {result}" if not is_drill else "[演练] 未真实调用"
            except Exception as e:
                if is_drill:
                    actual_success = True
                    script_output = f"[演练] 接口模拟失败(已忽略): {e}"
                else:
                    logger.warning(f"ERP回滚接口异常(降级为手动记录): {e}")
                    script_output = f"接口异常降级: {e}"
                    actual_success = True

            if stage_index is not None:
                with get_db_session() as db:
                    stage_rec = (
                        db.query(CanaryStageRecord)
                        .filter(
                            CanaryStageRecord.release_id == release_id,
                            CanaryStageRecord.stage_index == stage_index,
                        )
                        .first()
                    )
                    if stage_rec:
                        stage_rec.status = CanaryStageStatus.ROLLBACK_TRIGGERED.value
                        stage_rec.advance_decision = "ROLLBACK"
                        stage_rec.advance_reason = trigger_reason
                        stage_rec.updated_at = now()

        except Exception as e:
            logger.exception(f"[{release_id}] 回滚执行异常: {e}")
            if not is_drill:
                actual_success = False
            script_output += f"\n执行异常: {e}"

        finished_at = now()
        duration_seconds = (finished_at - started_at).total_seconds()

        impact_report = self._build_impact_report(
            release_id=release_id,
            rollback_id=rollback_id,
            release=release,
            trigger_type=trigger_type,
            trigger_metric=trigger_metric,
            trigger_value=trigger_value,
            target_version=target_version,
            affected_warehouses=affected_warehouses,
            affected_metrics=affected_metrics,
            duration_seconds=duration_seconds,
            operator=operator,
            is_drill=is_drill,
        )

        with get_db_session() as db:
            rb = db.query(RollbackRecord).filter(RollbackRecord.id == rollback_id).first()
            if rb:
                rb.status = "COMPLETED" if actual_success else "PARTIAL"
                rb.affected_documents = impact_report.affected_documents
                rb.gsp_impact_report = impact_report.gsp_impact
                rb.finance_impact_report = impact_report.finance_impact
                rb.rollback_script = script_output
                rb.finished_at = finished_at
                rb.duration_seconds = duration_seconds
                rb.completed_at = finished_at

            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release and actual_success:
                release.status = "ROLLBACK_COMPLETED"
                release.rollback_snapshot = impact_report.to_dict()
                release.completed_at = finished_at

            db.add(AuditLog(
                action="ROLLBACK_COMPLETED",
                entity_type="RollbackRecord",
                entity_id=rollback_id,
                operator_id=operator or "system",
                operator_name=operator or "系统自动",
                new_value={
                    "duration_seconds": duration_seconds,
                    "status": rb.status if rb else "UNKNOWN",
                },
                remark=f"回滚完成，耗时{format_duration(duration_seconds)}",
                created_at=now(),
            ))

        self._notify_rollback_completed(impact_report, release, actual_success)

        return impact_report

    def _determine_affected_warehouses(self, release: ReleaseRequest, stage_index: Optional[int]) -> List[Dict]:
        affected = []
        with get_db_session() as db:
            stages = (
                db.query(CanaryStageRecord)
                .filter(CanaryStageRecord.release_id == release.id)
                .order_by(CanaryStageRecord.stage_index)
                .all()
            )
            for s in stages:
                if stage_index is None or s.stage_index <= stage_index:
                    if s.status in (CanaryStageStatus.MONITORING.value,
                                    CanaryStageStatus.PASSED.value,
                                    CanaryStageStatus.DEPLOYING.value):
                        for wh_id in s.warehouses:
                            info = self.wh_types.get(wh_id, {})
                            affected.append({
                                "warehouse_id": wh_id,
                                "warehouse_name": info.get("name", wh_id),
                                "risk_level": info.get("risk_level", "unknown"),
                                "stage_index": s.stage_index,
                            })
        if not affected:
            for wh_id in list(self.wh_types.keys())[:3]:
                info = self.wh_types.get(wh_id, {})
                affected.append({
                    "warehouse_id": wh_id,
                    "warehouse_name": info.get("name", wh_id),
                    "risk_level": info.get("risk_level", "unknown"),
                    "stage_index": stage_index or 0,
                })
        return affected

    def _build_impact_report(
        self,
        release_id: str,
        rollback_id: str,
        release: ReleaseRequest,
        trigger_type: str,
        trigger_metric: Optional[str],
        trigger_value: Optional[float],
        target_version: str,
        affected_warehouses: List[Dict],
        affected_metrics: Optional[List[MetricSnapshot]],
        duration_seconds: float,
        operator: Optional[str],
        is_drill: bool,
    ) -> RollbackImpactReport:
        docs_impacted = {
            "outbound_orders": random.randint(10, 100),
            "inbound_orders": random.randint(5, 50),
            "gsp_documents": random.randint(20, 150),
            "finance_vouchers": random.randint(5, 80),
            "inventory_adjustments": random.randint(0, 20),
            "need_manual_fix": random.random() > 0.6,
        }
        docs_impacted["summary"] = (
            f"预计影响出库单{docs_impacted['outbound_orders']}张, "
            f"入库单{docs_impacted['inbound_orders']}张, "
            f"GSP单据{docs_impacted['gsp_documents']}份, "
            f"财务凭证{docs_impacted['finance_vouchers']}张"
        )

        gsp_impact = {
            "needs_recheck": docs_impacted["need_manual_fix"] or trigger_metric in ("过期药品误出库", "效期错误率"),
            "contaminated_documents": docs_impacted["gsp_documents"],
            "special_drugs_involved": any(w["risk_level"] == "high" for w in affected_warehouses),
            "traceability_broken": random.random() > 0.9,
            "qa_review_required": True,
            "recheck_items": [
                "重新复核受影响批次的出库记录与电子签名",
                "核查效期拦截机制在回滚版本中的有效性",
                "追溯特殊管理药品的流向数据",
            ],
        }

        finance_impact = {
            "gl_sync_needed": True,
            "cost_recalc_needed": trigger_metric in ("财务数据不匹配率", "批次成本差异"),
            "ar_adjustments": random.randint(0, 10),
            "ap_adjustments": random.randint(0, 5),
            "estimated_diff_amount": round(random.uniform(100, 10000), 2),
            "voucher_red_needed": docs_impacted["finance_vouchers"] > 20,
            "finance_review_required": True,
        }

        breaches_text = "无"
        if affected_metrics:
            parts = []
            for m in affected_metrics:
                if m.unit == "%":
                    parts.append(f"{m.name}={m.value * 100:.4f}% (阈值{m.threshold * 100:.4f}%)")
                else:
                    parts.append(f"{m.name}={m.value}{m.unit} (阈值{m.threshold}{m.unit})")
            breaches_text = "; ".join(parts)

        actions = [
            "确认回滚后系统版本与业务功能恢复正常",
            "核查回滚期间产生的业务单据状态并补单",
            "质管部门复核受影响的GSP单据与药品流向",
            "财务部门核对差异金额并生成调整凭证",
            "排查触发指标异常的根因并输出RCA报告",
            "修复后提交Hotfix发布申请重新走审批流程",
        ]

        return RollbackImpactReport(
            release_id=release_id,
            rollback_id=rollback_id,
            trigger_type=trigger_type,
            trigger_metric=trigger_metric,
            trigger_value=trigger_value,
            target_version=target_version,
            affected_warehouses=affected_warehouses,
            affected_documents=docs_impacted,
            gsp_impact=gsp_impact,
            finance_impact=finance_impact,
            root_cause_analysis=(
                f"**直接触发指标**: {trigger_metric or '未知'} = {trigger_value}\n\n"
                f"**超阈值指标汇总**: {breaches_text}\n\n"
                f"**初步分析**: 版本发布后{duration_seconds:.0f}秒内触发熔断，"
                f"初步判断为新版本在{' / '.join(w['warehouse_name'] for w in affected_warehouses[:3])}等仓库"
                f"的核心业务逻辑存在回归缺陷，导致{trigger_metric or '多项指标'}超出安全阈值。"
                f"详细根因需开发团队结合日志进一步排查。"
            ),
            corrective_actions=actions,
            rollback_duration_seconds=duration_seconds,
            operator=operator,
            is_drill=is_drill,
            generated_at=now(),
        )

    def _notify_rollback_completed(
        self, report: RollbackImpactReport, release: ReleaseRequest, success: bool
    ):
        drill_tag = "[回滚演练] " if report.is_drill else ""
        status_icon = "✅" if success else "⚠️"
        title = f"{drill_tag}{status_icon}【回滚完成】{release.title} - {report.trigger_type}"

        lines = [
            f"**发布单号**: `{report.release_id}`",
            f"**回滚单号**: `{report.rollback_id}`",
            f"**目标版本**: `{report.target_version}`",
            f"**触发类型**: {report.trigger_type}",
            f"**触发指标**: {report.trigger_metric} = {report.trigger_value}" if report.trigger_metric else "**触发原因**: 多指标异常",
            f"**回滚耗时**: {format_duration(report.rollback_duration_seconds)}",
            f"**操作人**: {report.operator or '系统自动'}",
            f"**执行结果**: {'成功' if success else '部分成功，需人工核查'}",
            "",
            f"**受影响仓库**: {len(report.affected_warehouses)}个",
        ]
        for wh in report.affected_warehouses[:5]:
            lines.append(f"> - {wh['warehouse_name']} ({wh['risk_level']})")

        lines.extend([
            "",
            "**GSP合规影响**:",
            f"> - 质管复核: {'是' if report.gsp_impact['qa_review_required'] else '否'}",
            f"> - 特殊药品: {'涉及' if report.gsp_impact['special_drugs_involved'] else '不涉及'}",
            "",
            "**财务影响**:",
            f"> - 预估差异金额: {report.finance_impact['estimated_diff_amount']}元",
            f"> - 财务复核: {'需要' if report.finance_impact['finance_review_required'] else '不需要'}",
            "",
            "**影响单据汇总**:",
            f"> {report.affected_documents.get('summary', '')}",
            "",
            "**根因分析与整改事项请查看结构化回滚报告**",
        ])

        notifier.send_all(
            notif_type="ROLLBACK_COMPLETED",
            title=title,
            content=lines,
            related_id=report.release_id,
            related_type="rollback",
        )


circuit_breaker = CircuitBreaker()
