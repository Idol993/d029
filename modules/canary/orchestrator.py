from typing import Dict, Any, List, Optional
from datetime import datetime
import time

from common.logger import get_logger
from common.db import get_db_session, ReleaseRequest, CanaryStageRecord
from common.utils import now, format_duration
from .models import (
    CanaryRunResult, CanaryStageStatus, MetricSnapshot, AdvanceDecision,
    RollbackImpactReport,
)
from .canary_strategy import canary_strategy
from .business_monitor import business_monitor
from .circuit_breaker import circuit_breaker
from config.settings import settings

logger = get_logger("canary.orchestrator")


class CanaryOrchestrator:
    def __init__(self):
        self.strategy = canary_strategy
        self.monitor = business_monitor
        self.breaker = circuit_breaker
        self.cfg = settings.canary

    def start_canary_release(self, release_id: str, fast_mode: bool = False) -> Dict[str, Any]:
        logger.info(f"[{release_id}] 启动灰度发布流程 (fast_mode={fast_mode})")
        stage_configs = self.strategy.build_stage_configs()
        self.strategy.create_stage_records(release_id, stage_configs)

        result = self._run_full_pipeline(release_id, stage_configs, fast_mode=fast_mode)
        return result.to_dict()

    def _run_full_pipeline(self, release_id: str, stage_configs: list,
                           fast_mode: bool = False) -> CanaryRunResult:
        overall = CanaryRunResult(
            release_id=release_id,
            overall_status=CanaryStageStatus.RUNNING,
            total_stages=len(stage_configs),
            started_at=now(),
        )

        rollback_reported = False
        rollback_report: Optional[RollbackImpactReport] = None

        for idx, cfg in enumerate(stage_configs):
            stage_info = {
                "index": cfg.stage_index,
                "name": cfg.stage_name,
                "warehouses": cfg.warehouses,
                "status": CanaryStageStatus.PENDING.value,
            }
            overall.stages.append(stage_info)

            if rollback_reported:
                stage_info["status"] = CanaryStageStatus.SKIPPED.value
                continue

            logger.info(f"[{release_id}] 开始执行阶段 {idx + 1}/{len(stage_configs)}: {cfg.stage_name}")

            deploy_ok = self.strategy.deploy_stage(release_id, cfg.stage_index)
            if not deploy_ok:
                stage_info["status"] = CanaryStageStatus.FAILED.value
                overall.failed_stages += 1
                overall.overall_status = CanaryStageStatus.FAILED
                overall.rollback_triggered = True
                overall.rollback_stage = cfg.stage_index
                overall.rollback_reason = "部署阶段失败，触发自动回滚"
                rollback_report = self.breaker.execute_rollback(
                    release_id=release_id,
                    trigger_type="deploy_failed",
                    trigger_reason="灰度部署失败",
                    stage_index=cfg.stage_index,
                )
                rollback_reported = True
                continue

            stage_info["status"] = CanaryStageStatus.MONITORING.value

            with get_db_session() as db:
                stage_rec = (
                    db.query(CanaryStageRecord)
                    .filter(
                        CanaryStageRecord.release_id == release_id,
                        CanaryStageRecord.stage_index == cfg.stage_index,
                    )
                    .first()
                )
                canary_stage_id = stage_rec.id if stage_rec else None

            monitor_start = now()
            duration_secs = cfg.duration_minutes * 60
            interval_secs = self.cfg.monitor_interval_seconds
            stage_breach_count = 0

            if fast_mode:
                metrics = self.monitor.collect_metrics(
                    release_id, cfg.warehouses, canary_stage_id
                )
                overall.monitor_metrics.extend(metrics)

                triggered, rb = self.breaker.check_and_trigger(
                    release_id, metrics, cfg.stage_index
                )
                if triggered and rb:
                    stage_info["status"] = CanaryStageStatus.ROLLBACK_TRIGGERED.value
                    overall.failed_stages += 1
                    overall.overall_status = CanaryStageStatus.FAILED
                    overall.rollback_triggered = True
                    overall.rollback_stage = cfg.stage_index
                    overall.rollback_reason = rb.trigger_metric or "指标异常"
                    rollback_report = rb
                    rollback_reported = True
                    logger.critical(
                        f"[{release_id}] 阶段{cfg.stage_index}熔断! "
                        f"{rb.trigger_metric}={rb.trigger_value}"
                    )
                else:
                    healthy, _, reason = self.monitor.evaluate_stage_health(metrics)
                    if healthy and cfg.auto_advance:
                        self.strategy.complete_stage(
                            release_id, cfg.stage_index,
                            AdvanceDecision.ADVANCE.value, reason,
                        )
                        stage_info["status"] = CanaryStageStatus.PASSED.value
                        overall.completed_stages += 1
                    else:
                        self.strategy.complete_stage(
                            release_id, cfg.stage_index,
                            AdvanceDecision.ADVANCE.value, "快速模式自动推进",
                        )
                        stage_info["status"] = CanaryStageStatus.PASSED.value
                        overall.completed_stages += 1
            else:
                while True:
                    elapsed = (now() - monitor_start).total_seconds()
                    metrics = self.monitor.collect_metrics(
                        release_id, cfg.warehouses, canary_stage_id
                    )
                    overall.monitor_metrics.extend(metrics)

                    triggered, rb = self.breaker.check_and_trigger(
                        release_id, metrics, cfg.stage_index
                    )
                    if triggered and rb:
                        stage_info["status"] = CanaryStageStatus.ROLLBACK_TRIGGERED.value
                        overall.failed_stages += 1
                        overall.overall_status = CanaryStageStatus.FAILED
                        overall.rollback_triggered = True
                        overall.rollback_stage = cfg.stage_index
                        overall.rollback_reason = rb.trigger_metric or "指标异常"
                        rollback_report = rb
                        rollback_reported = True
                        logger.critical(
                            f"[{release_id}] 阶段{cfg.stage_index}熔断! "
                            f"{rb.trigger_metric}={rb.trigger_value}"
                        )
                        break

                    breaches = [m for m in metrics if m.breach]
                    if breaches:
                        stage_breach_count += 1

                    if elapsed >= duration_secs:
                        healthy, _, reason = self.monitor.evaluate_stage_health(metrics)
                        if healthy and cfg.auto_advance:
                            self.strategy.complete_stage(
                                release_id, cfg.stage_index,
                                AdvanceDecision.ADVANCE.value, reason,
                            )
                            stage_info["status"] = CanaryStageStatus.PASSED.value
                            overall.completed_stages += 1
                            stage_info["monitor_stats"] = {
                                "metrics_collected": len(metrics),
                                "breach_count": stage_breach_count,
                                "duration_minutes": round(elapsed / 60, 2),
                            }
                            logger.info(
                                f"[{release_id}] 阶段{cfg.stage_index}通过，推进下一阶段 "
                                f"(原因: {reason})"
                            )
                        else:
                            self.strategy.complete_stage(
                                release_id, cfg.stage_index,
                                AdvanceDecision.HOLD.value, reason,
                            )
                            stage_info["status"] = CanaryStageStatus.PAUSED.value
                            overall.overall_status = CanaryStageStatus.PAUSED
                            logger.warning(
                                f"[{release_id}] 阶段{cfg.stage_index}暂停: {reason}"
                            )
                            rollback_reported = True
                        break

                    time.sleep(min(interval_secs, max(1, duration_secs - elapsed)))

        if not rollback_reported and overall.completed_stages == len(stage_configs):
            overall.overall_status = CanaryStageStatus.PASSED
            with get_db_session() as db:
                release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
                if release:
                    release.status = "FULL_RELEASE"
                    release.completed_at = now()

        overall.finished_at = now()
        if overall.started_at:
            overall.duration_minutes = round(
                (overall.finished_at - overall.started_at).total_seconds() / 60, 2
            )

        logger.info(
            f"[{release_id}] 灰度流程完成: {overall.overall_status.value} "
            f"(通过{overall.completed_stages}/{overall.total_stages}, "
            f"失败{overall.failed_stages}, "
            f"回滚={'是' if overall.rollback_triggered else '否'}, "
            f"耗时{overall.duration_minutes}分钟)"
        )
        return overall

    def manual_rollback(self, release_id: str, reason: str, operator_id: str,
                        operator_name: str) -> Dict[str, Any]:
        logger.info(f"[{release_id}] 人工触发回滚: {reason} by {operator_name}")
        report = self.breaker.execute_rollback(
            release_id=release_id,
            trigger_type="manual",
            trigger_reason=reason,
            operator=f"{operator_name}({operator_id})",
        )
        return report.to_dict()

    def manual_advance_stage(self, release_id: str, stage_index: int,
                             decision: str, reason: str, operator_name: str) -> bool:
        logger.info(f"[{release_id}] 人工推进阶段{stage_index}: {decision} by {operator_name}")
        return self.strategy.complete_stage(release_id, stage_index, decision, reason)

    def get_current_status(self, release_id: str) -> Dict[str, Any]:
        result = CanaryRunResult(
            release_id=release_id,
            overall_status=CanaryStageStatus.PENDING,
            total_stages=0,
        )
        with get_db_session() as db:
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release and release.status == "FULL_RELEASE":
                result.overall_status = CanaryStageStatus.PASSED
            stages = (
                db.query(CanaryStageRecord)
                .filter(CanaryStageRecord.release_id == release_id)
                .order_by(CanaryStageRecord.stage_index)
                .all()
            )
            result.total_stages = len(stages)
            for s in stages:
                if s.status == CanaryStageStatus.PASSED.value:
                    result.completed_stages += 1
                elif s.status in (CanaryStageStatus.FAILED.value,
                                  CanaryStageStatus.ROLLBACK_TRIGGERED.value):
                    result.failed_stages += 1
                result.stages.append({
                    "index": s.stage_index,
                    "name": s.stage_name,
                    "warehouses": s.warehouses,
                    "status": s.status,
                    "started_at": s.started_at.isoformat() if s.started_at else None,
                    "finished_at": s.finished_at.isoformat() if s.finished_at else None,
                })
        return result.to_dict()


canary_orchestrator = CanaryOrchestrator()
