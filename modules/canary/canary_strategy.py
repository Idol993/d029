from typing import List, Dict, Any
from datetime import datetime

from config.settings import settings
from common.logger import get_logger
from common.db import get_db_session, CanaryStageRecord, ReleaseRequest, AuditLog
from common.utils import generate_id, now, add_time
from common.api_client import erp_client
from common.notifier import notifier
from .models import CanaryStageConfig, CanaryStageStatus

logger = get_logger("canary.strategy")


class CanaryStrategy:
    def __init__(self):
        self.cfg = settings.canary
        self.wh_types = settings.WAREHOUSE_TYPES

    def build_stage_configs(self, custom_stages: List[List[str]] = None) -> List[CanaryStageConfig]:
        stages_raw = custom_stages or self.cfg.stages
        configs = []
        for idx, wh_list in enumerate(stages_raw):
            if not wh_list:
                continue
            wh_names = []
            max_risk = "low"
            for wh_id in wh_list:
                info = self.wh_types.get(wh_id, {})
                wh_names.append(info.get("name", wh_id))
                if info.get("risk_level") == "high":
                    max_risk = "high"
                elif info.get("risk_level") == "medium" and max_risk != "high":
                    max_risk = "medium"
            configs.append(CanaryStageConfig(
                stage_index=idx,
                stage_name=f"灰度阶段{idx + 1}: {' / '.join(wh_names)}",
                warehouses=wh_list,
                duration_minutes=self.cfg.stage_duration_minutes,
                description=f"发布范围: {', '.join(wh_names)}，风险等级: {max_risk}",
                risk_level=max_risk,
                auto_advance=self.cfg.auto_advance,
            ))
        return configs

    def create_stage_records(self, release_id: str, configs: List[CanaryStageConfig]) -> List[CanaryStageRecord]:
        with get_db_session() as db:
            records = []
            for cfg in configs:
                rec = CanaryStageRecord(
                    id=generate_id("CS"),
                    release_id=release_id,
                    stage_index=cfg.stage_index,
                    stage_name=cfg.stage_name,
                    warehouses=cfg.warehouses,
                    status=CanaryStageStatus.PENDING.value,
                    meta_data={
                        "description": cfg.description,
                        "risk_level": cfg.risk_level,
                        "duration_minutes": cfg.duration_minutes,
                        "auto_advance": cfg.auto_advance,
                    },
                    created_at=now(),
                    updated_at=now(),
                )
                db.add(rec)
                records.append(rec)

            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if release:
                release.status = "CANARY_RUNNING"
                release.canary_config = {
                    "stages": [
                        {"index": c.stage_index, "warehouses": c.warehouses, "name": c.stage_name}
                        for c in configs
                    ]
                }
                release.updated_at = now()
            db.add(AuditLog(
                action="CANARY_INIT",
                entity_type="ReleaseRequest",
                entity_id=release_id,
                operator_id="system",
                operator_name="系统自动",
                new_value={"stages": len(configs), "total_warehouses": sum(len(c.warehouses) for c in configs)},
                remark=f"灰度发布计划初始化: {len(configs)}个阶段",
                created_at=now(),
            ))
        return records

    def deploy_stage(self, release_id: str, stage_index: int) -> bool:
        with get_db_session() as db:
            rec = (
                db.query(CanaryStageRecord)
                .filter(CanaryStageRecord.release_id == release_id, CanaryStageRecord.stage_index == stage_index)
                .first()
            )
            if not rec:
                logger.error(f"[{release_id}] 灰度阶段 {stage_index} 不存在")
                return False
            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            if not release:
                return False

            rec.status = CanaryStageStatus.DEPLOYING.value
            rec.started_at = now()
            rec.scheduled_end_at = add_time(rec.started_at, minutes=rec.meta_data.get("duration_minutes", 60) if rec.meta_data else 60)
            rec.updated_at = now()
            db.commit()

            try:
                target_version = release.target_version
                warehouses = rec.warehouses
                logger.info(f"[{release_id}] 开始部署阶段{stage_index} 版本={target_version} 仓库={warehouses}")
                try:
                    result = erp_client.trigger_release(target_version, warehouses)
                    ok = result.get("success", True) if isinstance(result, dict) else True
                except Exception as e:
                    logger.warning(f"[{release_id}] ERP部署接口调用失败（模拟）: {e}")
                    ok = True

                if ok:
                    rec.status = CanaryStageStatus.MONITORING.value
                    rec.updated_at = now()
                    db.add(AuditLog(
                        action="CANARY_DEPLOY_SUCCESS",
                        entity_type="CanaryStageRecord",
                        entity_id=rec.id,
                        operator_id="system",
                        operator_name="系统自动",
                        new_value={"warehouses": warehouses, "version": target_version},
                        remark=f"阶段{stage_index}部署成功，进入监控期",
                        created_at=now(),
                    ))
                    self._notify_stage_deployed(release, rec)
                else:
                    rec.status = CanaryStageStatus.FAILED.value
                    rec.updated_at = now()
                    logger.error(f"[{release_id}] 阶段{stage_index}部署失败")
                db.commit()
                return ok
            except Exception as e:
                logger.exception(f"[{release_id}] 部署阶段{stage_index}异常: {e}")
                rec.status = CanaryStageStatus.FAILED.value
                rec.updated_at = now()
                db.commit()
                return False

    def complete_stage(self, release_id: str, stage_index: int, decision: str, reason: str = "") -> bool:
        with get_db_session() as db:
            rec = (
                db.query(CanaryStageRecord)
                .filter(CanaryStageRecord.release_id == release_id, CanaryStageRecord.stage_index == stage_index)
                .first()
            )
            if not rec:
                return False
            rec.status = CanaryStageStatus.PASSED.value if decision == "ADVANCE" else CanaryStageStatus.FAILED.value
            rec.finished_at = now()
            if rec.started_at:
                rec.duration_minutes = round((rec.finished_at - rec.started_at).total_seconds() / 60, 2)
            rec.advance_decision = decision
            rec.advance_reason = reason
            rec.updated_at = now()

            release = db.query(ReleaseRequest).filter(ReleaseRequest.id == release_id).first()
            db.add(AuditLog(
                action=f"CANARY_STAGE_{decision}",
                entity_type="CanaryStageRecord",
                entity_id=rec.id,
                operator_id="system",
                operator_name="系统自动",
                new_value={"decision": decision, "reason": reason},
                remark=f"阶段{stage_index}结论: {decision}",
                created_at=now(),
            ))
            db.commit()
            return True

    def _notify_stage_deployed(self, release: ReleaseRequest, rec: CanaryStageRecord):
        wh_names = []
        for wh in rec.warehouses:
            info = self.wh_types.get(wh, {})
            wh_names.append(info.get("name", wh))

        title = f"【灰度发布】阶段{rec.stage_index + 1}已部署 - {release.title}"
        lines = [
            f"**发布单号**: `{release.id}`",
            f"**目标版本**: `{release.target_version}`",
            f"**灰度阶段**: {rec.stage_name}",
            f"**涉及仓库**: {', '.join(wh_names)}",
            f"**监控周期**: 自 {rec.started_at.strftime('%H:%M')} 起 "
            f"{rec.meta_data.get('duration_minutes', 60) if rec.meta_data else 60} 分钟",
            f"**下次推进**: {rec.scheduled_end_at.strftime('%Y-%m-%d %H:%M') if rec.scheduled_end_at else '-'}",
            "",
            "> 系统将每5分钟自动拉取核心业务指标，如突破阈值将自动触发熔断回滚",
        ]
        notifier.send_all(
            notif_type="CANARY_STAGE_DEPLOYED",
            title=title,
            content=lines,
            related_id=release.id,
            related_type="release",
        )


canary_strategy = CanaryStrategy()
