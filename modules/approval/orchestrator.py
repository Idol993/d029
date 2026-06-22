from typing import Dict, Any, Optional
from datetime import datetime

from common.logger import get_logger
from common.db import get_db_session, ReleaseRequest, AuditLog
from common.utils import now
from .models import ApprovalContext, ApprovalType, ApprovalAction
from .approval_matrix import approval_matrix
from .workflow import ApprovalWorkflowEngine

logger = get_logger("approval")


class ApprovalOrchestrator:
    def __init__(self):
        self.matrix = approval_matrix
        self.engine = ApprovalWorkflowEngine()

    def start_approval(
        self,
        release_id: str,
        explicit_type: Optional[str] = None,
        has_emergency_tag: bool = False,
        severity_tag: Optional[str] = None,
    ) -> Dict[str, Any]:
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                raise ValueError(f"发布申请不存在: {release_id}")

            title_tokens = [release.title, release.change_summary or ""]
            release_type = self.matrix.determine_release_type(
                has_emergency_tag=has_emergency_tag,
                keywords_in_title=title_tokens,
                explicit_type=explicit_type or release.release_type,
                severity_tag=severity_tag,
            )
            release.release_type = release_type.value
            release.updated_at = now()

            ctx = ApprovalContext(
                release_id=release_id,
                release_type=release_type,
                release_title=release.title,
                target_version=release.target_version,
                submitter_id=release.submitter_id,
                submitter_name=release.submitter_name,
                emergency_reason=release.emergency_reason,
                deviation_report=release.deviation_report,
                created_at=release.created_at,
                metadata=release.meta_data or {},
            )

        result = self.engine.init_approval_flow(ctx)
        logger.info(f"[{release_id}] 审批流已启动: {result.overall_status.value} "
                    f"({result.approved_count}/{result.total_stages})")
        return result.to_dict()

    def approve(self, release_id: str, stage: str, approver_id: str,
                approver_name: str, comment: Optional[str] = None) -> Dict[str, Any]:
        ctx = self._build_context(release_id)
        result = self.engine.process_action(
            ctx, stage, ApprovalAction.APPROVE, approver_id, approver_name, comment,
        )
        logger.info(f"[{release_id}] 阶段 [{stage}] 通过: {approver_name}")
        return result.to_dict()

    def reject(self, release_id: str, stage: str, approver_id: str,
               approver_name: str, comment: Optional[str] = None) -> Dict[str, Any]:
        ctx = self._build_context(release_id)
        result = self.engine.process_action(
            ctx, stage, ApprovalAction.REJECT, approver_id, approver_name, comment,
        )
        logger.info(f"[{release_id}] 阶段 [{stage}] 拒绝: {approver_name} - {comment}")
        return result.to_dict()

    def post_approve(self, release_id: str, stage: str, approver_id: str,
                     approver_name: str, comment: Optional[str] = None) -> Dict[str, Any]:
        ctx = self._build_context(release_id)
        result = self.engine.process_action(
            ctx, stage, ApprovalAction.POST_APPROVE, approver_id, approver_name, comment,
        )
        logger.info(f"[{release_id}] 阶段 [{stage}] 事后补签: {approver_name}")
        return result.to_dict()

    def get_status(self, release_id: str) -> Dict[str, Any]:
        ctx = self._build_context(release_id)
        return self.engine._build_result(ctx).to_dict()

    def _build_context(self, release_id: str) -> ApprovalContext:
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                raise ValueError(f"发布申请不存在: {release_id}")
            return ApprovalContext(
                release_id=release_id,
                release_type=ApprovalType(release.release_type),
                release_title=release.title,
                target_version=release.target_version,
                submitter_id=release.submitter_id,
                submitter_name=release.submitter_name,
                emergency_reason=release.emergency_reason,
                deviation_report=release.deviation_report,
                created_at=release.created_at,
                metadata=release.meta_data or {},
            )


approval_orchestrator = ApprovalOrchestrator()
