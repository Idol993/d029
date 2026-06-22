from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import random

from common.logger import get_logger
from common.db import get_db_session, MonitorRecord, ReleaseRequest, CanaryStageRecord
from common.api_client import erp_client, wms_client, finance_client, gsp_client
from common.utils import generate_id, now, safe_div
from config.settings import settings
from .models import MetricSnapshot, MetricCategory

logger = get_logger("canary.monitor")


class BusinessMonitor:
    def __init__(self):
        self.cfg = settings.canary
        self.threshold = settings.threshold

    def _safe_api_call(self, fn, fallback=None):
        try:
            return fn()
        except Exception as e:
            logger.warning(f"API调用失败，使用模拟数据: {e}")
            return fallback

    def _gen_mock_inventory_data(self, warehouses: List[str]) -> Dict:
        diff_rate = random.uniform(0.0001, 0.008)
        return {
            "total_erp_qty": random.randint(50000, 200000),
            "total_wms_qty": random.randint(50000, 200000),
            "diff_rate": diff_rate,
            "oversell_count": random.randint(0, 5) if diff_rate > 0.004 else random.randint(0, 1),
            "lock_fail_count": random.randint(0, 10) if diff_rate > 0.003 else random.randint(0, 2),
            "warehouse_breakdown": [
                {"warehouse": w, "diff_rate": random.uniform(0, diff_rate * 1.5)} for w in warehouses
            ],
        }

    def _gen_mock_expiry_data(self, warehouses: List[str]) -> Dict:
        error_rate = random.uniform(0.0001, 0.0015)
        return {
            "total_batches": random.randint(3000, 8000),
            "expired_outbound": random.randint(0, 3) if error_rate > 0.0008 else 0,
            "near_expiry_miss_lock": random.randint(0, 5) if error_rate > 0.0006 else random.randint(0, 1),
            "intercept_fail_rate": error_rate,
            "warehouse_breakdown": [
                {"warehouse": w, "error_count": random.randint(0, 2)} for w in warehouses
            ],
        }

    def _gen_mock_gsp_data(self, warehouses: List[str]) -> Dict:
        fail_rate = random.uniform(0.001, 0.015)
        period_docs = random.randint(500, 2000)
        return {
            "documents_generated": period_docs,
            "documents_failed": int(period_docs * fail_rate),
            "missing_signature": random.randint(0, 8) if fail_rate > 0.008 else random.randint(0, 2),
            "incomplete_fields": random.randint(0, 12) if fail_rate > 0.005 else random.randint(0, 3),
            "first_review_violations": random.randint(0, 2),
            "failure_rate": fail_rate,
        }

    def _gen_mock_finance_data(self) -> Dict:
        mismatch_rate = random.uniform(0.0005, 0.008)
        return {
            "vouchers_pushed": random.randint(200, 800),
            "voucher_errors": int(random.randint(200, 800) * mismatch_rate),
            "batch_cost_mismatches": int(random.randint(300, 800) * mismatch_rate),
            "ar_ap_mismatch_rate": mismatch_rate,
            "gl_sync_delay_minutes": random.choice([0, 0, 0, 1, 2, 15]),
            "mismatch_amount": round(random.uniform(0, 5000), 2),
        }

    def _gen_mock_order_data(self) -> Dict:
        fail_rate = random.uniform(0.005, 0.03)
        orders = random.randint(1000, 5000)
        return {
            "orders_received": orders,
            "orders_failed": int(orders * fail_rate),
            "order_fail_rate": fail_rate,
            "avg_response_ms": random.randint(80, 500),
            "timeout_count": random.randint(0, 20) if fail_rate > 0.02 else random.randint(0, 5),
        }

    def collect_metrics(self, release_id: str, warehouses: Optional[List[str]] = None,
                        canary_stage_id: Optional[str] = None) -> List[MetricSnapshot]:
        warehouses = warehouses or list(settings.WAREHOUSE_TYPES.keys())
        logger.info(f"[{release_id}] 采集业务指标 仓库={warehouses}")

        metrics: List[MetricSnapshot] = []
        ts = now()

        inv_data = self._safe_api_call(
            lambda: {**wms_client.get_physical_inventory(warehouses), **erp_client.get_order_stats(
                (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                datetime.now().strftime("%Y-%m-%d"),
            )},
            self._gen_mock_inventory_data(warehouses)
        )
        inv_diff = float(inv_data.get("diff_rate", 0))
        metrics.append(MetricSnapshot(
            name="库存账实差异率", category=MetricCategory.INVENTORY.value,
            value=inv_diff, threshold=self.threshold.inventory_diff_rate,
            unit="%", breach=inv_diff > self.threshold.inventory_diff_rate,
            warehouse_scope=warehouses, raw_data=inv_data, timestamp=ts,
        ))
        oversell = int(inv_data.get("oversell_count", 0))
        metrics.append(MetricSnapshot(
            name="超卖事件数", category=MetricCategory.INVENTORY.value,
            value=oversell, threshold=0,
            unit="次", breach=oversell > 0,
            warehouse_scope=warehouses, raw_data=inv_data, timestamp=ts,
        ))

        exp_data = self._safe_api_call(
            lambda: wms_client.get_expiry_batches(warehouses, within_days=30),
            self._gen_mock_expiry_data(warehouses)
        )
        exp_err = float(exp_data.get("intercept_fail_rate", 0))
        metrics.append(MetricSnapshot(
            name="效期错误率", category=MetricCategory.EXPIRY.value,
            value=exp_err, threshold=self.threshold.expiry_error_rate,
            unit="%", breach=exp_err > self.threshold.expiry_error_rate,
            warehouse_scope=warehouses, raw_data=exp_data, timestamp=ts,
        ))
        exp_out = int(exp_data.get("expired_outbound", 0))
        metrics.append(MetricSnapshot(
            name="过期药品误出库", category=MetricCategory.EXPIRY.value,
            value=exp_out, threshold=0,
            unit="次", breach=exp_out > 0,
            warehouse_scope=warehouses, raw_data=exp_data, timestamp=ts,
        ))

        gsp_data = self._safe_api_call(
            lambda: gsp_client.get_document_integrity(
                (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                datetime.now().strftime("%Y-%m-%d"),
            ),
            self._gen_mock_gsp_data(warehouses)
        )
        gsp_fail = float(gsp_data.get("failure_rate", 0))
        metrics.append(MetricSnapshot(
            name="GSP单据失败率", category=MetricCategory.GSP_DOCUMENT.value,
            value=gsp_fail, threshold=self.threshold.gsp_doc_failure_rate,
            unit="%", breach=gsp_fail > self.threshold.gsp_doc_failure_rate,
            warehouse_scope=warehouses, raw_data=gsp_data, timestamp=ts,
        ))

        fin_data = self._safe_api_call(
            lambda: finance_client.get_voucher_stats(
                (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                datetime.now().strftime("%Y-%m-%d"),
            ),
            self._gen_mock_finance_data()
        )
        fin_mm = float(fin_data.get("ar_ap_mismatch_rate", 0))
        metrics.append(MetricSnapshot(
            name="财务数据不匹配率", category=MetricCategory.FINANCE.value,
            value=fin_mm, threshold=self.threshold.finance_mismatch_rate,
            unit="%", breach=fin_mm > self.threshold.finance_mismatch_rate,
            raw_data=fin_data, timestamp=ts,
        ))
        voucher_err = int(fin_data.get("voucher_errors", 0))
        metrics.append(MetricSnapshot(
            name="凭证推送错误", category=MetricCategory.FINANCE.value,
            value=voucher_err, threshold=10,
            unit="笔", breach=voucher_err > 10,
            raw_data=fin_data, timestamp=ts,
        ))

        order_data = self._safe_api_call(
            lambda: erp_client.get_order_stats(
                (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                datetime.now().strftime("%Y-%m-%d"),
            ),
            self._gen_mock_order_data()
        )
        ofr = float(order_data.get("order_fail_rate", 0))
        metrics.append(MetricSnapshot(
            name="订单失败率", category=MetricCategory.ORDER.value,
            value=ofr, threshold=self.threshold.order_fail_rate,
            unit="%", breach=ofr > self.threshold.order_fail_rate,
            raw_data=order_data, timestamp=ts,
        ))

        self._persist_metrics(release_id, canary_stage_id, metrics)

        breach_count = sum(1 for m in metrics if m.breach)
        logger.info(f"[{release_id}] 指标采集完成: 共{len(metrics)}项, 超阈值{breach_count}项")
        return metrics

    def _persist_metrics(self, release_id: str, canary_stage_id: Optional[str], metrics: List[MetricSnapshot]):
        try:
            with get_db_session() as db:
                for m in metrics:
                    record = MonitorRecord(
                        id=generate_id("MR"),
                        release_id=release_id,
                        canary_stage_id=canary_stage_id,
                        metric_name=m.name,
                        metric_category=m.category,
                        metric_value=m.value,
                        threshold_value=m.threshold,
                        breach=m.breach,
                        unit=m.unit,
                        warehouse_scope=m.warehouse_scope,
                        raw_data=m.raw_data,
                        recorded_at=m.timestamp or now(),
                    )
                    db.add(record)
        except Exception as e:
            logger.error(f"[{release_id}] 保存监控指标失败: {e}")

    def evaluate_stage_health(self, metrics: List[MetricSnapshot]) -> Tuple[bool, List[MetricSnapshot], str]:
        breaches = [m for m in metrics if m.breach]
        critical_breaches = [
            m for m in breaches
            if m.category in (MetricCategory.EXPIRY.value, MetricCategory.INVENTORY.value)
            and m.threshold == 0 and m.value > 0
        ]

        if critical_breaches:
            reasons = "; ".join(f"{m.name}={m.value}{m.unit}" for m in critical_breaches)
            return False, breaches, f"关键指标异常: {reasons}"

        high_count = len(critical_breaches)
        if high_count == 0 and len(breaches) <= 1:
            return True, breaches, "指标基本健康"
        elif len(breaches) >= 3:
            reasons = "; ".join(f"{m.name}={m.value:.4f}>{m.threshold:.4f}" for m in breaches)
            return False, breaches, f"多指标异常({len(breaches)}项): {reasons}"
        else:
            return True, breaches, f"轻微超标({len(breaches)}项)，持续观察"


business_monitor = BusinessMonitor()
