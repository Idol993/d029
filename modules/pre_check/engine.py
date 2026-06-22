from typing import Dict, Any
from datetime import datetime
import time

from common.logger import get_logger
from common.db import get_db_session, PreCheckRecord, ReleaseRequest, AuditLog
from common.utils import generate_id, now
from config.settings import settings
from .models import PreCheckSummary, CheckStatus, CheckSeverity
from .batch_expiry_check import run_all_batch_expiry_checks
from .inventory_check import run_all_inventory_checks
from .gsp_check import run_all_gsp_checks
from .finance_check import run_all_finance_checks

logger = get_logger("precheck")


class PreCheckEngine:
    def __init__(self):
        self.check_groups = [
            ("批次效期管控", run_all_batch_expiry_checks),
            ("进销存一致性", run_all_inventory_checks),
            ("GSP单据合规性", run_all_gsp_checks),
            ("财务对接状态", run_all_finance_checks),
        ]

    def run(self, release_id: str) -> PreCheckSummary:
        logger.info(f"[{release_id}] 发布前置校验启动")
        summary = PreCheckSummary(
            release_id=release_id,
            started_at=now(),
        )

        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release:
                release.status = "PRE_CHECK_RUNNING"
                db.add(AuditLog(
                    action="PRE_CHECK_START",
                    entity_type="ReleaseRequest",
                    entity_id=release_id,
                    operator_id="system",
                    operator_name="系统自动",
                    remark="发布前置校验自动启动",
                    created_at=now(),
                ))

        all_results = []
        for group_name, check_fn in self.check_groups:
            logger.info(f"[{release_id}] 执行校验组：{group_name}")
            try:
                results = check_fn()
                all_results.extend(results)
            except Exception as e:
                logger.exception(f"[{release_id}] 校验组 [{group_name}] 执行异常: {e}")
                from .models import SingleCheckResult
                all_results.append(SingleCheckResult(
                    category=group_name,
                    check_name=f"{group_name} - 校验执行异常",
                    status=CheckStatus.ERROR,
                    severity=CheckSeverity.HIGH,
                    error_message=str(e),
                    result_summary=f"{group_name}校验组执行异常: {e}",
                    fix_suggestion="请联系开发人员排查",
                    started_at=now(),
                    finished_at=now(),
                    duration_seconds=0,
                ))

        summary.check_results = all_results
        summary.total_checks = len(all_results)
        summary.passed = sum(1 for r in all_results if r.status == CheckStatus.PASSED)
        summary.failed = sum(1 for r in all_results if r.status == CheckStatus.FAILED)
        summary.warnings = sum(1 for r in all_results if r.status == CheckStatus.WARNING)
        summary.errors = sum(1 for r in all_results if r.status == CheckStatus.ERROR)
        summary.skipped = sum(1 for r in all_results if r.status == CheckStatus.SKIPPED)

        if summary.errors > 0 or any(
            r.status == CheckStatus.FAILED and r.severity in (CheckSeverity.CRITICAL, CheckSeverity.HIGH)
            for r in all_results
        ):
            summary.overall_status = CheckStatus.FAILED
        elif summary.warnings > 0:
            summary.overall_status = CheckStatus.WARNING
        elif summary.passed == summary.total_checks:
            summary.overall_status = CheckStatus.PASSED
        else:
            summary.overall_status = CheckStatus.WARNING

        summary.finished_at = now()
        summary.duration_seconds = (summary.finished_at - summary.started_at).total_seconds()

        self._persist_results(release_id, summary)

        final_status = "PRE_CHECK_PASSED" if summary.overall_status != CheckStatus.FAILED else "PRE_CHECK_FAILED"
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release:
                release.status = final_status
                release.pre_check_result = summary.to_dict()
                release.updated_at = now()
            db.add(AuditLog(
                action=f"PRE_CHECK_{summary.overall_status.value}",
                entity_type="ReleaseRequest",
                entity_id=release_id,
                operator_id="system",
                operator_name="系统自动",
                old_value=None,
                new_value={
                    "overall": summary.overall_status.value,
                    "passed": summary.passed,
                    "total": summary.total_checks,
                    "duration": summary.duration_seconds,
                },
                remark=f"前置校验完成：{summary.passed}/{summary.total_checks}通过，耗时{summary.duration_seconds:.1f}秒",
                created_at=now(),
            ))

        logger.info(
            f"[{release_id}] 发布前置校验完成: "
            f"{summary.overall_status.value} "
            f"({summary.passed}/{summary.total_checks}通过, "
            f"失败{summary.failed}, 告警{summary.warnings}, 异常{summary.errors}) "
            f"耗时{summary.duration_seconds:.1f}秒"
        )
        return summary

    def _persist_results(self, release_id: str, summary: PreCheckSummary):
        try:
            with get_db_session() as db:
                for r in summary.check_results:
                    record = PreCheckRecord(
                        id=generate_id("PC"),
                        release_id=release_id,
                        category=r.category,
                        check_name=r.check_name,
                        status=r.status.value,
                        severity=r.severity.value,
                        actual_value=r.actual_value,
                        threshold_value=r.threshold_value,
                        pass_rate=r.pass_rate,
                        result_summary=r.result_summary,
                        fix_suggestion=r.fix_suggestion,
                        details={
                            "items": [d.__dict__ for d in r.details],
                            "error_message": r.error_message,
                        },
                        started_at=r.started_at,
                        finished_at=r.finished_at,
                        duration_seconds=r.duration_seconds,
                        created_at=now(),
                    )
                    db.add(record)
        except Exception as e:
            logger.error(f"[{release_id}] 保存前置校验明细失败: {e}")


precheck_engine = PreCheckEngine()


def run_precheck(release_id: str) -> Dict[str, Any]:
    return precheck_engine.run(release_id).to_dict()
