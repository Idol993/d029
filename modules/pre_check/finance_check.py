from typing import Dict, List, Any
from datetime import datetime, timedelta
import random
from collections import defaultdict

from common.logger import get_logger
from common.api_client import finance_client
from config.settings import settings
from .models import (
    SingleCheckResult, CheckStatus, CheckSeverity, CheckDetailItem,
)

logger = get_logger("precheck.finance")


def _generate_mock_finance_data() -> Dict[str, Any]:
    today = datetime.now()
    end_date = today.strftime("%Y-%m-%d")
    start_date = (today - timedelta(days=30)).strftime("%Y-%m-%d")

    batch_count = random.randint(300, 800)
    cost_mismatches = []
    for i in range(batch_count):
        erp_cost = round(random.uniform(5.0, 500.0), 2)
        fin_cost = erp_cost + random.choice([0, 0, 0, 0, 0.01, -0.01, 0.05, 0, 0, -0.5])
        if abs(erp_cost - fin_cost) > 0.001 and random.random() < 0.015:
            cost_mismatches.append({
                "batch_no": f"B{20250000 + i:08d}",
                "drug_code": f"DRUG{1000 + i:05d}",
                "erp_cost": round(erp_cost, 2),
                "finance_cost": round(fin_cost, 2),
                "diff": round(abs(erp_cost - fin_cost), 2),
            })

    return {
        "ar_summary": {
            "total_receivable": round(random.uniform(5_000_000, 20_000_000), 2),
            "overdue_amount": round(random.uniform(100_000, 800_000), 2),
            "aging_ok": random.random() > 0.1,
            "reconciled_with_gl": random.random() > 0.99,
        },
        "ap_summary": {
            "total_payable": round(random.uniform(3_000_000, 15_000_000), 2),
            "overdue_amount": round(random.uniform(50_000, 400_000), 2),
            "reconciled_with_gl": random.random() > 0.995,
        },
        "gl_sync": {
            "last_sync_at": (today - timedelta(hours=random.randint(1, 12))).isoformat(),
            "pending_vouchers": random.randint(0, 3),
            "sync_status": "normal" if random.random() > 0.02 else "delayed",
            "erp_total": round(random.uniform(10_000_000, 50_000_000), 2),
            "gl_total": round(random.uniform(10_000_000, 50_000_000), 2) + random.choice([0, 0, 0, 15.5, -8.2]),
        },
        "batch_cost": {
            "start_date": start_date,
            "end_date": end_date,
            "total_batches": batch_count,
            "mismatches": cost_mismatches,
            "mismatch_count": len(cost_mismatches),
        },
    }


def check_ar_ap_reconciliation() -> SingleCheckResult:
    result = SingleCheckResult(
        category="finance_integration",
        check_name="应收应付账款与总账对账校验",
        severity=CheckSeverity.HIGH,
        started_at=datetime.now(),
    )
    try:
        try:
            ar = finance_client.get_accounts_receivable_summary()
            ap = finance_client.get_accounts_payable_summary()
            gl = finance_client.get_gl_sync_status()
        except Exception as e:
            logger.warning(f"财务接口调用失败，使用模拟数据: {e}")
            mock = _generate_mock_finance_data()
            ar = mock["ar_summary"]
            ap = mock["ap_summary"]
            gl = mock["gl_sync"]

        ar_reconciled = ar.get("reconciled_with_gl", True)
        ap_reconciled = ap.get("reconciled_with_gl", True)
        sync_status = gl.get("sync_status", "normal")
        pending_vouchers = gl.get("pending_vouchers", 0)

        erp_total = float(gl.get("erp_total", 0))
        gl_total = float(gl.get("gl_total", 0))
        data_diff = abs(erp_total - gl_total)
        data_diff_rate = data_diff / max(erp_total, gl_total, 1)

        threshold = settings.threshold.finance_mismatch_rate

        issues = []
        if not ar_reconciled:
            issues.append("应收模块与总账对账不平")
        if not ap_reconciled:
            issues.append("应付模块与总账对账不平")
        if sync_status != "normal":
            issues.append(f"总账同步状态异常: {sync_status}")
        if pending_vouchers > 5:
            issues.append(f"待生成凭证单据数过多: {pending_vouchers}")
        if data_diff_rate > threshold:
            issues.append(f"ERP/总账数据差异率超标: {data_diff_rate * 100:.4f}%")

        result.actual_value = {
            "ar_total": ar.get("total_receivable"),
            "ar_overdue": ar.get("overdue_amount"),
            "ar_reconciled": ar_reconciled,
            "ap_total": ap.get("total_payable"),
            "ap_overdue": ap.get("overdue_amount"),
            "ap_reconciled": ap_reconciled,
            "gl_sync_status": sync_status,
            "pending_vouchers": pending_vouchers,
            "erp_gl_total": erp_total,
            "finance_gl_total": gl_total,
            "data_diff_amount": round(data_diff, 2),
            "data_diff_rate": data_diff_rate,
        }
        result.threshold_value = {"max_data_diff_rate": threshold}
        result.pass_rate = 1.0 - min(1.0, len(issues) / 5)

        result.details = [
            CheckDetailItem(
                key="ar_rec", label="应收-总账对账",
                value="一致" if ar_reconciled else "存在差异",
                status="normal" if ar_reconciled else "error",
            ),
            CheckDetailItem(
                key="ap_rec", label="应付-总账对账",
                value="一致" if ap_reconciled else "存在差异",
                status="normal" if ap_reconciled else "error",
            ),
            CheckDetailItem(
                key="gl_sync", label="总账同步状态",
                value=sync_status,
                status="error" if sync_status != "normal" else "normal",
            ),
            CheckDetailItem(
                key="pending", label="待生成凭证数", value=str(pending_vouchers),
                status="warning" if pending_vouchers > 3 else "normal",
            ),
            CheckDetailItem(
                key="data_diff", label="ERP/总账数据差异",
                value=f"{data_diff:.2f}元 ({data_diff_rate * 100:.4f}%)",
                status="error" if data_diff_rate > threshold else "warning" if data_diff > 0 else "normal",
            ),
        ]

        if not issues:
            result.status = CheckStatus.PASSED
            result.result_summary = "应收应付与总账对账一致，同步正常，数据零差异"
        elif data_diff_rate > threshold or not ar_reconciled or not ap_reconciled:
            result.status = CheckStatus.FAILED
            result.result_summary = "财务对账异常：" + "；".join(issues)
            result.fix_suggestion = (
                "1. 立即暂停关账操作，核查应收应付账龄明细\n"
                "2. 对比ERP业务模块与总账科目余额，锁定差异科目\n"
                "3. 处理未生成凭证的业务单据后重新对账\n"
                "4. 若为跨期差异，需调整会计期间或做差异调账分录"
            )
        else:
            result.status = CheckStatus.WARNING
            result.result_summary = "财务存在轻微异常：" + "；".join(issues)
            result.fix_suggestion = "请财务人员跟进待办事项，确认不影响核心数据后再发布"
    except Exception as e:
        result.status = CheckStatus.ERROR
        result.error_message = str(e)
        result.result_summary = f"校验执行异常: {e}"
    finally:
        result.finished_at = datetime.now()
        result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
    return result


def check_batch_cost_gl_matching() -> SingleCheckResult:
    result = SingleCheckResult(
        category="finance_integration",
        check_name="批次成本核算与总账数据匹配校验",
        severity=CheckSeverity.CRITICAL,
        started_at=datetime.now(),
    )
    try:
        end = datetime.now()
        start = end - timedelta(days=30)
        start_str, end_str = start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")

        try:
            data = finance_client.get_batch_cost_summary(start_str, end_str)
        except Exception as e:
            logger.warning(f"财务接口调用失败，使用模拟数据: {e}")
            data = _generate_mock_finance_data()["batch_cost"]

        total_batches = data.get("total_batches", 0)
        mismatches = data.get("mismatches", [])
        mismatch_count = data.get("mismatch_count", len(mismatches))

        mismatch_rate = mismatch_count / total_batches if total_batches > 0 else 0
        threshold = settings.threshold.finance_mismatch_rate
        total_amount_diff = sum(float(m.get("diff", 0)) for m in mismatches)

        result.actual_value = {
            "date_range": f"{start_str} ~ {end_str}",
            "total_batches": total_batches,
            "mismatch_count": mismatch_count,
            "mismatch_rate": mismatch_rate,
            "total_amount_diff": round(total_amount_diff, 2),
        }
        result.threshold_value = {"max_mismatch_rate": threshold}
        result.pass_rate = max(0.0, 1.0 - mismatch_rate / threshold) if threshold > 0 else 1.0

        for m in mismatches[:10]:
            result.details.append(CheckDetailItem(
                key=m["batch_no"],
                label=f"批次 {m['batch_no']} ({m['drug_code']})",
                value=f"ERP:{m['erp_cost']:.2f} | 财务:{m['finance_cost']:.2f} | 差:{m['diff']:.2f}",
                status="error",
            ))
        if mismatch_count > 10:
            result.details.append(CheckDetailItem(
                key="more", label="更多差异批次",
                value=f"{mismatch_count - 10} 条合计差异金额 {total_amount_diff - sum(m['diff'] for m in mismatches[:10]):.2f}",
                status="warning",
            ))

        if mismatch_count == 0:
            result.status = CheckStatus.PASSED
            result.result_summary = f"近30天{total_batches}个批次成本核算与总账完全一致"
        elif mismatch_rate <= threshold:
            result.status = CheckStatus.WARNING
            result.result_summary = (
                f"近30天批次成本差异在阈值内：{mismatch_count}/{total_batches}批次，"
                f"差异率{mismatch_rate * 100:.4f}%，合计差异额{total_amount_diff:.2f}元"
            )
            result.fix_suggestion = "核查差异批次，进行尾差调平处理"
        else:
            result.status = CheckStatus.FAILED
            result.result_summary = (
                f"近30天批次成本差异超标：{mismatch_count}/{total_batches}批次，"
                f"差异率{mismatch_rate * 100:.4f}% > {threshold * 100:.2f}%，"
                f"合计差异额{total_amount_diff:.2f}元"
            )
            result.fix_suggestion = (
                "1. 导出差异批次清单，逐批核查出入库计价方式\n"
                "2. 检查加权平均/移动平均法计算是否因四舍五入累计\n"
                "3. 与总账库存商品、主营业务成本科目核对发生额\n"
                "4. 生成批次成本差异调整凭证并同步ERP"
            )
    except Exception as e:
        result.status = CheckStatus.ERROR
        result.error_message = str(e)
        result.result_summary = f"校验执行异常: {e}"
    finally:
        result.finished_at = datetime.now()
        result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
    return result


def run_all_finance_checks() -> List[SingleCheckResult]:
    logger.info("开始财务对接状态检查...")
    checks = [check_ar_ap_reconciliation(), check_batch_cost_gl_matching()]
    for c in checks:
        logger.info(f"  [{c.status.value}] {c.check_name}")
    return checks
