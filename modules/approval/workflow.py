from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta

from common.logger import get_logger
from common.db import get_db_session, ApprovalRecord, ReleaseRequest, AuditLog
from common.notifier import notifier
from common.utils import generate_id, now, add_time
from config.settings import settings
from .models import (
    ApprovalResult, ApprovalStatus, ApprovalType, ApprovalAction,
    ApprovalContext, ApprovalActionLog, ApprovalStageDef,
)
from .approval_matrix import approval_matrix

logger = get_logger("approval.workflow")


class ApprovalWorkflowEngine:
    def __init__(self):
        self.matrix = approval_matrix

    def _create_approval_records(self, release_id: str, ctx: ApprovalContext) -> List[ApprovalRecord]:
        stage_defs = self.matrix.get_stage_definitions(ctx.release_type)
        assigned_at = now()
        records = []

        with get_db_session() as db:
            for def_ in stage_defs:
                due_at = add_time(assigned_at, hours=def_.timeout_hours)
                suggested = self.matrix.suggest_approvers_for_role(def_.role)
                approver = suggested[0] if suggested else {}

                rec = ApprovalRecord(
                    id=generate_id("AR"),
                    release_id=release_id,
                    stage=def_.stage,
                    stage_name=def_.name,
                    stage_order=def_.stage_order,
                    approver_role=def_.role,
                    approver_id=approver.get("id"),
                    approver_name=approver.get("name"),
                    status=ApprovalStatus.PENDING.value,
                    is_parallel=def_.parallel,
                    assigned_at=assigned_at,
                    due_at=due_at,
                    timeout_hours=def_.timeout_hours,
                    meta_data={
                        "description": def_.description,
                        "parallel": def_.parallel,
                        "suggested_approvers": suggested,
                    },
                    created_at=now(),
                    updated_at=now(),
                )
                db.add(rec)
                records.append(rec)
                logger.info(f"[{release_id}] 创建审批节点 [{def_.stage}]{def_.name} -> "
                            f"{approver.get('name', '未指定')} (截止{due_at.strftime('%m-%d %H:%M')})")

        return records

    def init_approval_flow(self, ctx: ApprovalContext) -> ApprovalResult:
        logger.info(f"[{ctx.release_id}] 初始化审批流程 (类型={ctx.release_type.value})")

        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == ctx.release_id).first()
            if release:
                release.status = "APPROVAL_PENDING"
                release.updated_at = now()
            db.add(AuditLog(
                action="APPROVAL_FLOW_INIT",
                entity_type="ReleaseRequest",
                entity_id=ctx.release_id,
                operator_id="system",
                operator_name="系统自动",
                new_value={"type": ctx.release_type.value},
                remark=f"审批流程启动：{ctx.release_type.value}",
                created_at=now(),
            ))

        self._create_approval_records(ctx.release_id, ctx)
        self._assign_current_stages(ctx.release_id, ctx)

        return self._build_result(ctx)

    def _assign_current_stages(self, release_id: str, ctx: ApprovalContext):
        parallel_groups = self.matrix.get_parallel_groups(ctx.release_type)
        if not parallel_groups:
            return

        first_group = parallel_groups[0]
        assigned_at = now()

        with get_db_session() as db:
            records = (
                db.query(ApprovalRecord)
                .filter(ApprovalRecord.release_id == release_id)
                .order_by(ApprovalRecord.stage_order)
                .all()
            )
            for idx in first_group:
                if idx < len(records):
                    rec = records[idx]
                    rec.status = ApprovalStatus.ASSIGNED.value
                    rec.assigned_at = assigned_at
                    due_at = add_time(assigned_at, hours=rec.timeout_hours)
                    rec.due_at = due_at
                    rec.updated_at = now()

                    release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
                    if release and release.status == "APPROVAL_PENDING":
                        release.status = "APPROVAL_IN_PROGRESS"

                    self._send_approval_notification(ctx, rec, "new_assignment")
                    db.add(AuditLog(
                        action="APPROVAL_ASSIGNED",
                        entity_type="ApprovalRecord",
                        entity_id=rec.id,
                        operator_id="system",
                        operator_name="系统自动",
                        new_value={
                            "stage": rec.stage,
                            "approver": rec.approver_name,
                            "due_at": due_at.isoformat(),
                        },
                        remark=f"审批任务分配: {rec.stage_name} -> {rec.approver_name}",
                        created_at=now(),
                    ))

    def _send_approval_notification(self, ctx: ApprovalContext, rec: ApprovalRecord, event: str):
        type_label = "紧急热修复" if ctx.release_type == ApprovalType.HOTFIX else "常规迭代"
        if event == "new_assignment":
            title = f"【待审批】{type_label}发布申请 - {ctx.release_title}"
            lines = [
                f"**发布单号**: `{ctx.release_id}`",
                f"**目标版本**: `{ctx.target_version}`",
                f"**审批阶段**: {rec.stage_name}",
                f"**审批角色**: {rec.approver_role}",
                f"**审批人**: {rec.approver_name or '待指派'}",
                f"**提交人**: {ctx.submitter_name}",
                f"**截止时间**: {rec.due_at.strftime('%Y-%m-%d %H:%M') if rec.due_at else '-'}",
                "",
                f"**审批要点**: {rec.meta_data.get('description', '') if rec.meta_data else ''}",
                "",
                "> 请在OA系统或审批页面处理：[点击处理](https://erp-release.example.com/approval/{ctx.release_id})",
            ]
            if ctx.release_type == ApprovalType.HOTFIX and ctx.emergency_reason:
                lines.insert(3, f"**紧急原因**: {ctx.emergency_reason}")

            emails = []
            if rec.meta_data and rec.meta_data.get("suggested_approvers"):
                emails = [a.get("email") for a in rec.meta_data["suggested_approvers"] if a.get("email")]
            notifier.send_all(
                notif_type="APPROVAL_ASSIGN",
                title=title,
                content=lines,
                email_recipients=emails or None,
                related_id=ctx.release_id,
                related_type="release",
            )
        elif event == "approved":
            pass
        elif event == "rejected":
            title = f"【审批被拒】{type_label}发布申请 - {ctx.release_title}"
            lines = [
                f"**发布单号**: `{ctx.release_id}`",
                f"**目标版本**: `{ctx.target_version}`",
                f"**拒绝阶段**: {rec.stage_name}",
                f"**审批人**: {rec.approver_name}",
                f"**拒绝理由**: {rec.comment or '未填写'}",
                "",
                "> 请根据审批意见修改后重新提交",
            ]
            notifier.send_all(
                notif_type="APPROVAL_REJECTED",
                title=title,
                content=lines,
                email_recipients=[ctx.submitter_id] if "@" in str(ctx.submitter_id) else None,
                related_id=ctx.release_id,
                related_type="release",
            )

    def process_action(
        self,
        ctx: ApprovalContext,
        stage: str,
        action: ApprovalAction,
        operator_id: str,
        operator_name: str,
        comment: Optional[str] = None,
    ) -> ApprovalResult:
        logger.info(f"[{ctx.release_id}] 审批操作: stage={stage}, action={action.value}, "
                    f"operator={operator_name}")

        with get_db_session() as db:
            rec = (
                db.query(ApprovalRecord)
                .filter(ApprovalRecord.release_id == ctx.release_id, ApprovalRecord.stage == stage)
                .first()
            )
            if not rec:
                raise ValueError(f"审批阶段不存在: {stage}")

            if rec.status in (ApprovalStatus.APPROVED.value, ApprovalStatus.POST_APPROVED.value):
                raise ValueError(f"审批阶段 [{rec.stage_name}] 已通过，无需重复操作")

            if rec.status == ApprovalStatus.REJECTED.value:
                raise ValueError(f"审批阶段 [{rec.stage_name}] 已被拒绝，无法继续操作")

            if rec.status in (ApprovalStatus.PENDING.value,):
                current_active = self._get_current_active_stage(ctx.release_id, ctx)
                if current_active and current_active != stage:
                    raise ValueError(
                        f"当前不可审批 [{rec.stage_name}]，请先完成 "
                        f"[{current_active}] 阶段的审批"
                    )

            timestamp = now()
            if action == ApprovalAction.APPROVE:
                rec.status = ApprovalStatus.APPROVED.value
                rec.approver_id = operator_id
                rec.approver_name = operator_name
                rec.comment = comment
                rec.approved_at = timestamp
            elif action == ApprovalAction.REJECT:
                rec.status = ApprovalStatus.REJECTED.value
                rec.approver_id = operator_id
                rec.approver_name = operator_name
                rec.comment = comment
                rec.approved_at = timestamp
            elif action == ApprovalAction.POST_APPROVE:
                rec.status = ApprovalStatus.POST_APPROVED.value
                rec.approver_id = operator_id
                rec.approver_name = operator_name
                rec.comment = comment + "(事后补签)" if comment else "事后补签"
                rec.approved_at = timestamp
            elif action == ApprovalAction.DELEGATE:
                pass

            rec.updated_at = now()

            action_log = ApprovalActionLog(
                stage=stage, action=action,
                operator_id=operator_id, operator_name=operator_name,
                comment=comment, timestamp=timestamp,
            )
            db.add(AuditLog(
                action=f"APPROVAL_{action.value}",
                entity_type="ApprovalRecord",
                entity_id=rec.id,
                operator_id=operator_id,
                operator_name=operator_name,
                new_value={"status": rec.status, "comment": comment},
                remark=f"{rec.stage_name} {action.value}: {comment or ''}",
                created_at=now(),
            ))

        result = self._build_result(ctx)
        if result.is_rejected:
            self._send_approval_notification(ctx, rec, "rejected")
            with get_db_session() as db:
                release = db.query(ReleaseRequest).filter(ReleaseRequest.id == ctx.release_id).first()
                if release:
                    release.status = "APPROVAL_REJECTED"
                    release.updated_at = now()
            return result

        self._advance_to_next_group_if_needed(ctx)
        return self._build_result(ctx)

    def _get_current_active_stage(self, release_id: str, ctx: ApprovalContext) -> Optional[str]:
        parallel_groups = self.matrix.get_parallel_groups(ctx.release_type)
        with get_db_session() as db:
            records = (
                db.query(ApprovalRecord)
                .filter(ApprovalRecord.release_id == release_id)
                .order_by(ApprovalRecord.stage_order)
                .all()
            )
            if not records:
                return None
            for group in parallel_groups:
                for idx in group:
                    if idx < len(records):
                        r = records[idx]
                        if r.status in (ApprovalStatus.ASSIGNED.value, ApprovalStatus.IN_PROGRESS.value):
                            return r.stage
                all_approved = all(
                    records[i].status in (ApprovalStatus.APPROVED.value, ApprovalStatus.POST_APPROVED.value)
                    for i in group if i < len(records)
                )
                if not all_approved:
                    if group and group[0] < len(records):
                        return records[group[0]].stage
                    return None
            return None

    def _advance_to_next_group_if_needed(self, ctx: ApprovalContext):
        parallel_groups = self.matrix.get_parallel_groups(ctx.release_type)
        with get_db_session() as db:
            records = (
                db.query(ApprovalRecord)
                .filter(ApprovalRecord.release_id == ctx.release_id)
                .order_by(ApprovalRecord.stage_order)
                .all()
            )
            if not records:
                return

            for gi, group in enumerate(parallel_groups):
                stages_in_group = [records[i] for i in group if i < len(records)]
                all_approved = all(
                    r.status in (ApprovalStatus.APPROVED.value, ApprovalStatus.POST_APPROVED.value)
                    for r in stages_in_group
                )
                if not all_approved:
                    return

                if gi == len(parallel_groups) - 1:
                    release = db.query(ReleaseRequest).filter(ReleaseRequest.id == ctx.release_id).first()
                    if release:
                        release.status = "APPROVAL_PASSED"
                        release.updated_at = now()
                    db.add(AuditLog(
                        action="APPROVAL_ALL_PASSED",
                        entity_type="ReleaseRequest",
                        entity_id=ctx.release_id,
                        operator_id="system",
                        operator_name="系统自动",
                        remark="全部审批通过，进入灰度发布阶段",
                        created_at=now(),
                    ))
                    self._notify_approval_passed(ctx)
                else:
                    next_group = parallel_groups[gi + 1]
                    assigned_at = now()
                    for idx in next_group:
                        if idx < len(records):
                            r = records[idx]
                            if r.status in (ApprovalStatus.APPROVED.value,
                                            ApprovalStatus.POST_APPROVED.value):
                                continue
                            r.status = ApprovalStatus.ASSIGNED.value
                            r.assigned_at = assigned_at
                            r.due_at = add_time(assigned_at, hours=r.timeout_hours)
                            r.updated_at = now()
                            self._send_approval_notification(ctx, r, "new_assignment")
                            db.add(AuditLog(
                                action="APPROVAL_ADVANCED",
                                entity_type="ApprovalRecord",
                                entity_id=r.id,
                                operator_id="system",
                                operator_name="系统自动",
                                remark=f"审批流转至 {r.stage_name}",
                                created_at=now(),
                            ))

    def _notify_approval_passed(self, ctx: ApprovalContext):
        type_label = "紧急热修复" if ctx.release_type == ApprovalType.HOTFIX else "常规迭代"
        title = f"【审批通过】{type_label}发布 - {ctx.release_title}"
        lines = [
            f"**发布单号**: `{ctx.release_id}`",
            f"**目标版本**: `{ctx.target_version}`",
            f"**提交人**: {ctx.submitter_name}",
            f"**审批结论**: ✅ 全部通过",
            "",
            "> 即将进入仓库灰度发布阶段，系统将自动按仓库分级发布并监控业务指标",
        ]
        notifier.send_all(
            notif_type="APPROVAL_PASSED",
            title=title,
            content=lines,
            related_id=ctx.release_id,
            related_type="release",
        )

    def _build_result(self, ctx: ApprovalContext) -> ApprovalResult:
        with get_db_session() as db:
            records = (
                db.query(ApprovalRecord)
                .filter(ApprovalRecord.release_id == ctx.release_id)
                .order_by(ApprovalRecord.stage_order)
                .all()
            )

            approved = sum(1 for r in records if r.status in (
                ApprovalStatus.APPROVED.value, ApprovalStatus.POST_APPROVED.value
            ))
            rejected = sum(1 for r in records if r.status == ApprovalStatus.REJECTED.value)
            in_progress = sum(1 for r in records if r.status in (
                ApprovalStatus.ASSIGNED.value, ApprovalStatus.IN_PROGRESS.value
            ))

            if rejected > 0:
                overall = ApprovalStatus.REJECTED
            elif approved == len(records) and len(records) > 0:
                overall = ApprovalStatus.APPROVED
            elif in_progress > 0 or approved > 0:
                overall = ApprovalStatus.IN_PROGRESS
            else:
                overall = ApprovalStatus.PENDING

            first_assigned = min((r.assigned_at for r in records if r.assigned_at), default=None)
            last_approved = max((r.approved_at for r in records if r.approved_at), default=None)

            result = ApprovalResult(
                release_id=ctx.release_id,
                approval_type=ctx.release_type,
                overall_status=overall,
                current_stage_index=0,
                total_stages=len(records),
                approved_count=approved,
                rejected_count=rejected,
                started_at=first_assigned,
                finished_at=last_approved if overall in (ApprovalStatus.APPROVED, ApprovalStatus.REJECTED) else None,
                stages=[
                    {
                        "id": r.id, "stage": r.stage, "stage_name": r.stage_name,
                        "stage_order": r.stage_order, "role": r.approver_role,
                        "approver": r.approver_name, "status": r.status,
                        "comment": r.comment, "parallel": r.is_parallel,
                        "assigned_at": r.assigned_at.isoformat() if r.assigned_at else None,
                        "due_at": r.due_at.isoformat() if r.due_at else None,
                        "approved_at": r.approved_at.isoformat() if r.approved_at else None,
                        "timeout_hours": r.timeout_hours,
                    }
                    for r in records
                ],
            )
            if result.started_at and result.finished_at:
                result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
            return result

    def auto_check_timeout(self, release_id: str):
        pass
