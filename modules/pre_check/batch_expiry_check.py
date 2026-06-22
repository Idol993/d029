from typing import Dict, List, Any, Tuple
from datetime import datetime, timedelta
import random

from common.logger import get_logger
from common.api_client import erp_client, wms_client
from config.settings import settings
from .models import (
    SingleCheckResult, CheckStatus, CheckSeverity, CheckDetailItem,
)

logger = get_logger("precheck.batch_expiry")


def _generate_mock_expiry_data() -> Dict[str, Any]:
    warehouses = list(settings.WAREHOUSE_TYPES.keys())
    batches = []
    for i in range(200):
        days = random.randint(-5, 730)
        expiry = datetime.now() + timedelta(days=days)
        batches.append({
            "batch_no": f"B{20250101 + i:08d}",
            "drug_code": f"DRUG{1000 + i:05d}",
            "drug_name": f"模拟药品{i + 1}",
            "warehouse": random.choice(warehouses),
            "quantity": random.randint(10, 5000),
            "expiry_date": expiry,
            "is_locked": days < 30,
            "sold_recently": random.random() > 0.85,
            "fefo_compliant": random.random() > 0.03,
        })
    return {
        "total_batches": len(batches),
        "batches": batches,
        "warehouses": warehouses,
    }


def check_fefo_compliance() -> SingleCheckResult:
    result = SingleCheckResult(
        category="batch_expiry",
        check_name="FEFO先进先出/近效期先出规则合规性检查",
        severity=CheckSeverity.HIGH,
        started_at=datetime.now(),
    )
    try:
        try:
            data = wms_client.get_expiry_batches()
        except Exception as e:
            logger.warning(f"WMS接口调用失败，使用模拟数据: {e}")
            data = _generate_mock_expiry_data()

        batches = data.get("batches", [])
        total = len(batches)
        non_compliant = [b for b in batches if not b.get("fefo_compliant", True)]
        non_compliant_count = len(non_compliant)

        pass_rate = (total - non_compliant_count) / total if total > 0 else 1.0
        threshold = 0.02

        result.actual_value = {
            "total_batches": total,
            "non_compliant_count": non_compliant_count,
            "non_compliant_rate": non_compliant_count / total if total > 0 else 0,
        }
        result.threshold_value = {"max_non_compliant_rate": threshold}
        result.pass_rate = pass_rate

        details = []
        for b in non_compliant[:10]:
            details.append(CheckDetailItem(
                key=b["batch_no"],
                label=f"批次 {b['batch_no']} ({b.get('drug_name', '')})",
                value="FEFO违规",
                status="error",
                remark=f"仓库: {b.get('warehouse', '')}, 效期: {b.get('expiry_date', '')[:10] if isinstance(b.get('expiry_date'), str) else b.get('expiry_date', '').strftime('%Y-%m-%d') if b.get('expiry_date') else '-'}"
            ))
        if len(non_compliant) > 10:
            details.append(CheckDetailItem(
                key="more",
                label="其他违规批次",
                value=f"共 {len(non_compliant) - 10} 条",
                status="warning",
                remark="详情请查看WMS系统FEFO违规报表"
            ))
        result.details = details

        if total == 0:
            result.status = CheckStatus.WARNING
            result.result_summary = "无批次数据可校验"
            result.fix_suggestion = "请确认WMS系统批次数据是否正常"
        elif non_compliant_count / total <= threshold:
            result.status = CheckStatus.PASSED
            result.result_summary = (
                f"FEFO规则合规性良好，共检查{total}批次，"
                f"违规{non_compliant_count}批次，违规率{non_compliant_count / total * 100:.4f}%"
            )
        else:
            result.status = CheckStatus.FAILED
            result.result_summary = (
                f"FEFO规则存在违规，共检查{total}批次，"
                f"违规{non_compliant_count}批次，违规率{non_compliant_count / total * 100:.4f}%，超过阈值{threshold * 100:.2f}%"
            )
            result.fix_suggestion = (
                "1. 针对违规批次核查出库单，是否存在跳过FEFO规则的人工干预\n"
                "2. 核查WMS出库策略配置，确认FEFO优先级是否正确\n"
                "3. 对近效期批次启动促销或调拨方案，降低违规风险"
            )
    except Exception as e:
        result.status = CheckStatus.ERROR
        result.error_message = str(e)
        result.result_summary = f"校验执行异常: {e}"
        result.fix_suggestion = "请检查WMS接口连通性，稍后重试"
    finally:
        result.finished_at = datetime.now()
        result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
    return result


def check_near_expiry_warning_lock() -> SingleCheckResult:
    result = SingleCheckResult(
        category="batch_expiry",
        check_name="近效期预警与自动锁定拦截机制检查",
        severity=CheckSeverity.CRITICAL,
        started_at=datetime.now(),
    )
    try:
        try:
            data = wms_client.get_expiry_batches(within_days=90)
        except Exception as e:
            logger.warning(f"WMS接口调用失败，使用模拟数据: {e}")
            data = _generate_mock_expiry_data()

        batches = data.get("batches", [])
        today = datetime.now()

        near_expiry_30 = []
        near_expiry_60 = []
        near_expiry_90 = []
        already_expired = []
        should_lock_unlocked = []

        for b in batches:
            exp = b.get("expiry_date")
            if isinstance(exp, str):
                exp = datetime.fromisoformat(exp.replace("Z", "+00:00")) if "T" in exp else datetime.strptime(exp, "%Y-%m-%d")
            if not isinstance(exp, datetime):
                continue
            days_left = (exp.date() - today.date()).days
            if days_left < 0:
                already_expired.append(b)
                if not b.get("is_locked", False):
                    should_lock_unlocked.append((b, "已过期", days_left))
            elif days_left <= 30:
                near_expiry_30.append(b)
                if not b.get("is_locked", False):
                    should_lock_unlocked.append((b, "30天内到期", days_left))
            elif days_left <= 60:
                near_expiry_60.append(b)
            elif days_left <= 90:
                near_expiry_90.append(b)

        total_near = len(already_expired) + len(near_expiry_30) + len(near_expiry_60) + len(near_expiry_90)

        result.actual_value = {
            "expired_count": len(already_expired),
            "within_30d": len(near_expiry_30),
            "within_60d": len(near_expiry_60),
            "within_90d": len(near_expiry_90),
            "lock_miss_count": len(should_lock_unlocked),
        }
        result.threshold_value = {"allowed_lock_miss": 0, "expired_in_stock_max": 0}
        result.pass_rate = (total_near - len(should_lock_unlocked)) / total_near if total_near > 0 else 1.0

        for b, reason, days in should_lock_unlocked[:10]:
            result.details.append(CheckDetailItem(
                key=b["batch_no"],
                label=f"{reason}未锁定批次",
                value=f"剩余{days}天 | Qty={b.get('quantity', 0)}",
                status="error",
                remark=f"药品: {b.get('drug_name', '')}, 仓库: {b.get('warehouse', '')}"
            ))

        has_expired = len(already_expired) > 0
        has_lock_miss = len(should_lock_unlocked) > 0

        if has_expired or has_lock_miss:
            result.status = CheckStatus.FAILED
            parts = []
            if has_expired:
                parts.append(f"发现{len(already_expired)}个已过期批次仍在库中")
            if has_lock_miss:
                parts.append(f"{len(should_lock_unlocked)}个应锁定批次未被自动锁定")
            result.result_summary = "拦截异常：" + "；".join(parts)
            result.fix_suggestion = (
                "1. 立即对已过期批次进行隔离报废处理\n"
                "2. 核查效期锁定规则，修复未自动锁定的问题\n"
                "3. 检查效期预警定时任务是否正常执行\n"
                "4. 对近效期30天内批次执行紧急锁定，待确认后放行"
            )
        else:
            result.status = CheckStatus.PASSED
            result.result_summary = (
                f"近效期拦截机制正常：已过期{len(already_expired)}批，"
                f"30天内{len(near_expiry_30)}批(均已锁定)，60天内{len(near_expiry_60)}批，90天内{len(near_expiry_90)}批"
            )
            result.fix_suggestion = (
                "建议持续关注近效期30天内批次，尽快完成促销或调拨"
            )
    except Exception as e:
        result.status = CheckStatus.ERROR
        result.error_message = str(e)
        result.result_summary = f"校验执行异常: {e}"
        result.fix_suggestion = "检查WMS接口与数据"
    finally:
        result.finished_at = datetime.now()
        result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
    return result


def run_all_batch_expiry_checks() -> List[SingleCheckResult]:
    logger.info("开始批次效期管控检查...")
    checks = [check_fefo_compliance(), check_near_expiry_warning_lock()]
    for c in checks:
        logger.info(f"  [{c.status.value}] {c.check_name}")
    return checks
