from typing import Dict, Any, Optional, List
from datetime import datetime
from enum import Enum

from common.logger import get_logger
from common.db import get_db_session, ReleaseRequest, AuditLog
from common.notifier import notifier
from common.utils import generate_id, now, format_duration
from config.settings import settings

from modules.pre_check.engine import precheck_engine, PreCheckSummary, CheckStatus
from modules.approval.orchestrator import approval_orchestrator
from modules.canary.orchestrator import canary_orchestrator

logger = get_logger("release.pipeline")


class PipelineStage(str, Enum):
    SUBMITTED = "SUBMITTED"
    PRE_CHECK = "PRE_CHECK"
    APPROVAL = "APPROVAL"
    CANARY = "CANARY"
    COMPLETED = "COMPLETED"
    ROLLBACK = "ROLLBACK"
    FAILED = "FAILED"


class ReleasePipelineOrchestrator:
    def __init__(self):
        self.precheck = precheck_engine
        self.approval = approval_orchestrator
        self.canary = canary_orchestrator

    def submit_release(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        required = ["title", "target_version", "source_version",
                    "submitter_id", "submitter_name"]
        missing = [k for k in required if not payload.get(k)]
        if missing:
            raise ValueError(f"缺少必填字段: {', '.join(missing)}")

        release_id = generate_id("REL")
        release_type = payload.get("release_type", "regular")
        change_summary = payload.get("change_summary", "")
        emergency_reason = payload.get("emergency_reason")
        deviation_report = payload.get("deviation_report")

        with get_db_session() as db:
            release = ReleaseRequest(
                id=release_id,
                title=payload["title"],
                release_type=release_type,
                target_version=payload["target_version"],
                source_version=payload["source_version"],
                change_summary=change_summary,
                submitter_id=payload["submitter_id"],
                submitter_name=payload["submitter_name"],
                status="CREATED",
                emergency_reason=emergency_reason,
                deviation_report=deviation_report,
                meta_data=payload.get("metadata"),
                created_at=now(),
                updated_at=now(),
            )
            db.add(release)
            db.add(AuditLog(
                action="RELEASE_SUBMITTED",
                entity_type="ReleaseRequest",
                entity_id=release_id,
                operator_id=payload["submitter_id"],
                operator_name=payload["submitter_name"],
                new_value={
                    "target_version": payload["target_version"],
                    "release_type": release_type,
                },
                remark=f"提交发布申请: {payload['title']}",
                created_at=now(),
            ))

        type_label = "紧急热修复" if release_type == "hotfix" else "常规迭代"
        title = f"【新发布申请】{type_label} - {payload['title']}"
        lines = [
            f"**发布单号**: `{release_id}`",
            f"**发布类型**: {type_label}",
            f"**版本变更**: `{payload['source_version']}` → `{payload['target_version']}`",
            f"**提交人**: {payload['submitter_name']}",
            f"**变更说明**: {change_summary or '无'}",
            "",
            f"**紧急原因**: {emergency_reason or '无'}",
            "",
            "> 即将执行发布前置校验，通过后将自动进入审批流程",
        ]
        notifier.send_all(
            notif_type="RELEASE_SUBMITTED",
            title=title,
            content=lines,
            related_id=release_id,
            related_type="release",
        )

        logger.info(f"发布申请已提交: {release_id} {payload['title']}")
        return {"release_id": release_id, "status": "CREATED"}

    def run_pipeline(self, release_id: str,
                     wait_approval: bool = False,
                     block_until_done: bool = False,
                     fast_mode: bool = False) -> Dict[str, Any]:
        logger.info(f"[{release_id}] 启动发布流水线 (wait_approval={wait_approval}, fast_mode={fast_mode})")

        result: Dict[str, Any] = {
            "release_id": release_id,
            "stages": [],
            "final_status": "RUNNING",
            "started_at": now().isoformat(),
        }

        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                raise ValueError(f"发布申请不存在: {release_id}")
            current_status = release.status

        stage = self._determine_current_stage(current_status)
        logger.info(f"[{release_id}] 当前状态={current_status}, 从阶段 {stage} 继续执行")

        # ========== 阶段1: 前置校验 ==========
        if stage in ("SUBMITTED", "PRE_CHECK"):
            precheck_summary_dict = self._run_stage_precheck(release_id)
            result["stages"].append({
                "stage": PipelineStage.PRE_CHECK.value,
                "result": precheck_summary_dict["overall_status"],
                "details": {
                    "passed": precheck_summary_dict["passed"],
                    "total": precheck_summary_dict["total_checks"],
                    "failed": precheck_summary_dict["failed"],
                },
            })

            if precheck_summary_dict["is_blocking"] or precheck_summary_dict["overall_status"] == "FAILED":
                logger.warning(f"[{release_id}] 前置校验不通过，流水线终止")
                result["final_status"] = "PRE_CHECK_FAILED"
                self._update_release_status(release_id, "PRE_CHECK_FAILED")
                self._notify_pipeline_result(release_id, "前置校验失败", precheck_summary_dict)
                return result

            stage = "APPROVAL"

        # ========== 阶段2: 审批流程 ==========
        if stage == "APPROVAL":
            approval_result = self._run_stage_approval(release_id, wait_approval)
            result["stages"].append({
                "stage": PipelineStage.APPROVAL.value,
                "result": approval_result["overall_status"],
                "details": {
                    "approved": approval_result["approved_count"],
                    "total": approval_result["total_stages"],
                },
            })

            if approval_result["overall_status"] == "REJECTED":
                logger.warning(f"[{release_id}] 审批被拒绝，流水线终止")
                result["final_status"] = "APPROVAL_REJECTED"
                self._update_release_status(release_id, "APPROVAL_REJECTED")
                self._notify_pipeline_result(release_id, "审批被拒绝", approval_result)
                return result

            if approval_result["overall_status"] not in ("APPROVED", "POST_APPROVED"):
                result["final_status"] = "WAITING_APPROVAL"
                logger.info(f"[{release_id}] 等待审批中 (status={approval_result['overall_status']}), "
                            f"请人工审批后再次执行 run-pipeline 继续")
                self._update_release_status(release_id, "APPROVAL_IN_PROGRESS")
                return result

            stage = "CANARY"

        # ========== 阶段3: 灰度发布 ==========
        if stage in ("CANARY", "COMPLETED", "ROLLBACK"):
            canary_result = self._run_stage_canary(release_id, fast_mode=fast_mode)
            result["stages"].append({
                "stage": PipelineStage.CANARY.value,
                "result": canary_result["overall_status"],
                "details": {
                    "completed_stages": canary_result["completed_stages"],
                    "total_stages": canary_result["total_stages"],
                    "rollback_triggered": canary_result.get("rollback_triggered", False),
                },
            })

            if canary_result.get("rollback_triggered"):
                result["final_status"] = "ROLLBACK_COMPLETED"
                self._update_release_status(release_id, "ROLLBACK_COMPLETED")
            elif canary_result["overall_status"] == "PASSED":
                result["final_status"] = "RELEASE_COMPLETED"
                self._update_release_status(release_id, "RELEASE_COMPLETED")
            else:
                result["final_status"] = f"CANARY_{canary_result['overall_status']}"

            result["finished_at"] = now().isoformat()
            self._notify_pipeline_result(release_id, result["final_status"], canary_result)

            logger.info(f"[{release_id}] 流水线结束: {result['final_status']}")
            return result

        result["final_status"] = current_status
        return result

    def _determine_current_stage(self, status: str) -> str:
        if status in ("CREATED", "SUBMITTED"):
            return "SUBMITTED"
        if status in ("PRE_CHECK_RUNNING", "PRE_CHECK_PASSED", "PRE_CHECK_FAILED"):
            return "PRE_CHECK" if status != "PRE_CHECK_FAILED" else "PRE_CHECK"
        if status in ("APPROVAL_PENDING", "APPROVAL_IN_PROGRESS", "APPROVAL_PASSED",
                      "APPROVAL_REJECTED", "WAITING_APPROVAL"):
            return "APPROVAL"
        if status in ("CANARY_RUNNING", "FULL_RELEASE", "CANARY_FAILED",
                      "ROLLBACK_TRIGGERED", "ROLLBACK_COMPLETED"):
            return "CANARY"
        if status in ("RELEASE_COMPLETED",):
            return "COMPLETED"
        return "SUBMITTED"

    def _run_stage_precheck(self, release_id: str) -> Dict[str, Any]:
        logger.info(f"[{release_id}] 执行阶段: 发布前置校验")

        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release and release.pre_check_result and release.status == "PRE_CHECK_PASSED":
                logger.info(f"[{release_id}] 前置校验已通过，直接复用历史结果")
                return release.pre_check_result

        result = self.precheck.run(release_id)
        return result.to_dict()

    def _run_stage_approval(self, release_id: str, wait: bool) -> Dict[str, Any]:
        logger.info(f"[{release_id}] 执行阶段: 分级审批流程")

        with get_db_session() as db:
            from common.db import ApprovalRecord
            existing = db.query(ApprovalRecord).filter(
                ApprovalRecord.release_id == release_id
            ).first()
            if existing:
                logger.info(f"[{release_id}] 审批流程已启动，直接查询当前状态")
                return self.approval.get_status(release_id)

        result = self.approval.start_approval(release_id)
        if wait:
            logger.warning(f"[{release_id}] 同步等待审批暂不支持，已启动异步通知 (请人工审批后继续)")
        return result

    def _run_stage_canary(self, release_id: str, fast_mode: bool = False) -> Dict[str, Any]:
        logger.info(f"[{release_id}] 执行阶段: 仓库灰度发布与监控熔断 (fast_mode={fast_mode})")

        with get_db_session() as db:
            from common.db import CanaryStageRecord
            existing = db.query(CanaryStageRecord).filter(
                CanaryStageRecord.release_id == release_id
            ).first()
            if existing:
                logger.info(f"[{release_id}] 灰度流程已存在，查询当前状态")
                return self.canary.get_current_status(release_id)

        result = self.canary.start_canary_release(release_id, fast_mode=fast_mode)
        return result

    def _update_release_status(self, release_id: str, status: str):
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release:
                release.status = status
                if status in ("RELEASE_COMPLETED", "ROLLBACK_COMPLETED",
                              "PRE_CHECK_FAILED", "APPROVAL_REJECTED", "RELEASE_ABORTED"):
                    release.completed_at = now()
                release.updated_at = now()

    def _notify_pipeline_result(self, release_id: str, outcome: str, details: Dict):
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                return
            type_label = "紧急热修复" if release.release_type == "hotfix" else "常规迭代"

        emoji = {
            "RELEASE_COMPLETED": "✅",
            "ROLLBACK_COMPLETED": "🔄",
            "PRE_CHECK_FAILED": "🔴",
            "APPROVAL_REJECTED": "❌",
            "WAITING_APPROVAL": "⏳",
        }.get(outcome, "⚠️")

        title = f"{emoji}【发布结果】{outcome} - {type_label} {release.title}"
        lines = [
            f"**发布单号**: `{release_id}`",
            f"**版本**: `{release.source_version}` → `{release.target_version}`",
            f"**提交人**: {release.submitter_name}",
            f"**最终结果**: {outcome}",
            "",
        ]
        if isinstance(details, dict):
            if "rollback_triggered" in details and details["rollback_triggered"]:
                lines.extend([
                    f"> 🔴 **触发回滚**: 阶段{details.get('rollback_stage')} "
                    f"原因: {details.get('rollback_reason', '指标异常')}",
                    "",
                ])
            if "passed" in details and "total_checks" in details:
                lines.append(
                    f"> 前置校验: {details['passed']}/{details['total_checks']} 通过, "
                    f"失败{details.get('failed', 0)}, 告警{details.get('warnings', 0)}"
                )
            if "approved_count" in details:
                lines.append(
                    f"> 审批进度: {details['approved_count']}/{details['total_stages']} 通过"
                )
            if "completed_stages" in details:
                lines.append(
                    f"> 灰度阶段: {details['completed_stages']}/{details['total_stages']} 通过"
                )
        notifier.send_all(
            notif_type="RELEASE_RESULT",
            title=title,
            content=lines,
            related_id=release_id,
            related_type="release",
        )

    def manual_rollback(self, release_id: str, reason: str,
                        operator_id: str, operator_name: str) -> Dict[str, Any]:
        logger.warning(f"[{release_id}] 人工触发回滚: {operator_name}({operator_id}) - {reason}")
        return self.canary.manual_rollback(release_id, reason, operator_id, operator_name)

    def get_release_status(self, release_id: str) -> Dict[str, Any]:
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                raise ValueError(f"发布不存在: {release_id}")
            precheck = release.pre_check_result or {}
            return {
                "release_id": release.id,
                "title": release.title,
                "release_type": release.release_type,
                "status": release.status,
                "target_version": release.target_version,
                "source_version": release.source_version,
                "submitter": release.submitter_name,
                "precheck_overall": precheck.get("overall_status"),
                "precheck_passed": precheck.get("passed"),
                "precheck_total": precheck.get("total_checks"),
                "approval": self.approval.get_status(release_id),
                "canary": self.canary.get_current_status(release_id),
                "created_at": release.created_at.isoformat() if release.created_at else None,
                "completed_at": release.completed_at.isoformat() if release.completed_at else None,
            }


release_pipeline = ReleasePipelineOrchestrator()
