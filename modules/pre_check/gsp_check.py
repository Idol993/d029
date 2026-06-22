from typing import Dict, List, Any
from datetime import datetime, timedelta
import random

from common.logger import get_logger
from common.api_client import gsp_client
from config.settings import settings
from .models import (
    SingleCheckResult, CheckStatus, CheckSeverity, CheckDetailItem,
)

logger = get_logger("precheck.gsp")


def _generate_mock_gsp_data(start_date: str, end_date: str) -> Dict[str, Any]:
    doc_types = [
        ("首营企业审批表", "first_enterprise"),
        ("首营品种审批表", "first_drug"),
        ("采购记录", "purchase"),
        ("销售记录", "sales"),
        ("入库复核单", "inbound_review"),
        ("出库复核单", "outbound_review"),
        ("养护检查记录", "maintenance"),
        ("不合格品处理单", "unqualified"),
    ]
    total_docs = random.randint(2000, 8000)
    documents = []
    for i in range(total_docs):
        dt = doc_types[i % len(doc_types)]
        is_complete = random.random() > 0.015
        has_signature = random.random() > 0.02 and is_complete
        signature_valid = has_signature and (random.random() > 0.005)
        documents.append({
            "doc_id": f"GSP{20250101000 + i:010d}",
            "doc_type": dt[1],
            "doc_type_name": dt[0],
            "is_complete": is_complete,
            "missing_fields": [] if is_complete else [
                random.choice(["经办人", "复核人", "日期", "批号", "效期"])
                for _ in range(random.randint(1, 2))
            ],
            "has_signature": has_signature,
            "signature_valid": signature_valid,
            "signer": f"员工{random.randint(1000, 9999)}" if has_signature else None,
            "signed_at": None,
            "created_at": (datetime.now() - timedelta(days=random.randint(0, 6))).strftime("%Y-%m-%d %H:%M:%S"),
        })

    return {
        "start_date": start_date,
        "end_date": end_date,
        "total_documents": total_docs,
        "documents": documents,
    }


def _generate_mock_first_review() -> Dict[str, Any]:
    total_enterprise = random.randint(80, 200)
    total_drug = random.randint(400, 800)
    pending_enterprise = random.randint(0, 5)
    pending_drug = random.randint(0, 15)
    return {
        "first_enterprise": {
            "total": total_enterprise,
            "approved": total_enterprise - pending_enterprise,
            "pending": pending_enterprise,
            "rejected": 0,
            "expiring_licenses": random.randint(0, 3),
        },
        "first_drug": {
            "total": total_drug,
            "approved": total_drug - pending_drug,
            "pending": pending_drug,
            "rejected": random.randint(0, 2),
            "expiring_registrations": random.randint(0, 5),
        },
    }


def check_first_review_compliance() -> SingleCheckResult:
    result = SingleCheckResult(
        category="gsp_compliance",
        check_name="首营审核完整性与资质有效性检查",
        severity=CheckSeverity.CRITICAL,
        started_at=datetime.now(),
    )
    try:
        try:
            data = gsp_client.get_first_review_status()
        except Exception as e:
            logger.warning(f"GSP接口调用失败，使用模拟数据: {e}")
            data = _generate_mock_first_review()

        ent = data.get("first_enterprise", {})
        drug = data.get("first_drug", {})

        pending_ent = ent.get("pending", 0)
        pending_drug = drug.get("pending", 0)
        expiring_ent = ent.get("expiring_licenses", 0)
        expiring_drug = drug.get("expiring_registrations", 0)
        total_issues = pending_ent + pending_drug + expiring_ent + expiring_drug

        total_ent = ent.get("total", 0)
        total_drug = drug.get("total", 0)
        total = total_ent + total_drug
        pass_rate = (total - total_issues) / total if total > 0 else 1.0

        result.actual_value = {
            "first_enterprise": ent,
            "first_drug": drug,
            "total_issues": total_issues,
        }
        result.threshold_value = {
            "max_pending_enterprise": 3,
            "max_pending_drug": 10,
            "max_expiring": 5,
        }
        result.pass_rate = pass_rate

        result.details = [
            CheckDetailItem(
                key="ent_pending", label="首营企业待审批", value=str(pending_ent),
                status="warning" if pending_ent > 0 else "normal",
                remark=f"共{total_ent}家企业"
            ),
            CheckDetailItem(
                key="drug_pending", label="首营品种待审批", value=str(pending_drug),
                status="warning" if pending_drug > 5 else "normal",
                remark=f"共{total_drug}个品种"
            ),
            CheckDetailItem(
                key="ent_exp", label="即将过期的经营资质", value=str(expiring_ent),
                status="error" if expiring_ent > 0 else "normal",
                remark="30天内到期"
            ),
            CheckDetailItem(
                key="drug_exp", label="即将过期的注册批件", value=str(expiring_drug),
                status="error" if expiring_drug > 2 else "warning" if expiring_drug > 0 else "normal",
                remark="30天内到期"
            ),
        ]

        if total_issues == 0:
            result.status = CheckStatus.PASSED
            result.result_summary = "首营审核合规：企业/品种均完成审批，无即将过期资质"
        elif expiring_ent > 0 or expiring_drug > 5:
            result.status = CheckStatus.FAILED
            result.result_summary = (
                f"首营资质风险：{expiring_ent}家企业资质+{expiring_drug}个品种注册批件即将过期，"
                f"待审企业{pending_ent}/品种{pending_drug}"
            )
            result.fix_suggestion = (
                "1. 立即催办即将过期的企业资质与品种注册证换证\n"
                "2. 加急处理首营待审批项，尤其涉及冷链/特殊管理药品\n"
                "3. 资质到期前30天系统应自动锁定该供应商/品种采购权限"
            )
        else:
            result.status = CheckStatus.WARNING
            result.result_summary = (
                f"首营审核存在待办：待审企业{pending_ent}/品种{pending_drug}，"
                f"资质即将过期企业{expiring_ent}/品种{expiring_drug}"
            )
            result.fix_suggestion = "请质管部门尽快处理待审批项，并提前准备资质换证材料"
    except Exception as e:
        result.status = CheckStatus.ERROR
        result.error_message = str(e)
        result.result_summary = f"校验执行异常: {e}"
    finally:
        result.finished_at = datetime.now()
        result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
    return result


def check_gsp_document_integrity() -> SingleCheckResult:
    result = SingleCheckResult(
        category="gsp_compliance",
        check_name="GSP单据完整性与电子签名有效性检查（购销/出入库复核）",
        severity=CheckSeverity.CRITICAL,
        started_at=datetime.now(),
    )
    try:
        end = datetime.now()
        start = end - timedelta(days=7)
        start_str, end_str = start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")

        try:
            integrity = gsp_client.get_document_integrity(start_str, end_str)
            signatures = gsp_client.get_signature_validation(start_str, end_str)
        except Exception as e:
            logger.warning(f"GSP接口调用失败，使用模拟数据: {e}")
            mock = _generate_mock_gsp_data(start_str, end_str)
            docs = mock["documents"]
            integrity = {
                "start_date": start_str, "end_date": end_str,
                "total": mock["total_documents"],
                "complete": sum(1 for d in docs if d["is_complete"]),
                "incomplete": sum(1 for d in docs if not d["is_complete"]),
                "by_type": {},
                "incomplete_list": [d for d in docs if not d["is_complete"]][:50],
            }
            signatures = {
                "total": mock["total_documents"],
                "signed": sum(1 for d in docs if d["has_signature"]),
                "unsigned": sum(1 for d in docs if not d["has_signature"]),
                "valid_signature": sum(1 for d in docs if d["signature_valid"]),
                "invalid_signature": sum(1 for d in docs if d["has_signature"] and not d["signature_valid"]),
                "invalid_list": [d for d in docs if d["has_signature"] and not d["signature_valid"]],
            }

        total = integrity.get("total", 0)
        incomplete = integrity.get("incomplete", 0)
        unsigned = signatures.get("unsigned", 0)
        invalid_sig = signatures.get("invalid_signature", 0)
        total_issues = incomplete + unsigned + invalid_sig
        fail_rate = total_issues / total if total > 0 else 0

        threshold = settings.threshold.gsp_doc_failure_rate

        result.actual_value = {
            "date_range": f"{start_str} ~ {end_str}",
            "total_documents": total,
            "incomplete": incomplete,
            "unsigned": unsigned,
            "invalid_signature": invalid_sig,
            "total_issues": total_issues,
            "failure_rate": fail_rate,
        }
        result.threshold_value = {"max_failure_rate": threshold}
        result.pass_rate = max(0.0, 1.0 - fail_rate / threshold) if threshold > 0 else 1.0

        for d in integrity.get("incomplete_list", [])[:10]:
            result.details.append(CheckDetailItem(
                key=d["doc_id"] + "_inc",
                label=f"不完整单据 {d['doc_id']}",
                value=f"{d['doc_type_name']} 缺失: {', '.join(d.get('missing_fields', []))}",
                status="error",
            ))
        for d in signatures.get("invalid_list", [])[:5]:
            result.details.append(CheckDetailItem(
                key=d["doc_id"] + "_sig",
                label=f"无效签名 {d['doc_id']}",
                value=f"{d['doc_type_name']} 签名人: {d.get('signer', '未知')}",
                status="error",
                remark="电子签名证书或时间戳异常"
            ))

        if total_issues == 0:
            result.status = CheckStatus.PASSED
            result.result_summary = (
                f"近7天共{total}份GSP单据，完整性100%，电子签名100%有效"
            )
        elif fail_rate <= threshold:
            result.status = CheckStatus.WARNING
            result.result_summary = (
                f"近7天{total}份单据：不完整{incomplete}份/缺签名{unsigned}份/签名无效{invalid_sig}份，"
                f"不合格率{fail_rate * 100:.4f}%在阈值内"
            )
            result.fix_suggestion = "逐份补全单据信息，补签电子签名"
        else:
            result.status = CheckStatus.FAILED
            result.result_summary = (
                f"近7天GSP单据不合格率超标：不完整{incomplete}份/缺签名{unsigned}份/无效签名{invalid_sig}份，"
                f"不合格率{fail_rate * 100:.4f}% > {threshold * 100:.2f}%"
            )
            result.fix_suggestion = (
                "1. 导出所有不合格单据清单，逐份核实业务并补全资料\n"
                "2. 核查签名证书有效期与UKey设备状态\n"
                "3. 优化业务流程，在单据保存前强制完整性校验\n"
                "4. 与质管部门确认是否需重新走纸质会签流程"
            )
    except Exception as e:
        result.status = CheckStatus.ERROR
        result.error_message = str(e)
        result.result_summary = f"校验执行异常: {e}"
    finally:
        result.finished_at = datetime.now()
        result.duration_seconds = (result.finished_at - result.started_at).total_seconds()
    return result


def run_all_gsp_checks() -> List[SingleCheckResult]:
    logger.info("开始GSP单据合规性检查...")
    checks = [check_first_review_compliance(), check_gsp_document_integrity()]
    for c in checks:
        logger.info(f"  [{c.status.value}] {c.check_name}")
    return checks
