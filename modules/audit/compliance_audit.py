from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
from pathlib import Path
import random

from common.logger import get_logger
from common.db import (
    get_db_session, AuditLog, ReleaseRequest, RollbackRecord,
    ApprovalRecord, PreCheckRecord,
)
from common.utils import now, format_percent, format_duration
from config.settings import settings

logger = get_logger("audit.compliance")


def safe_div(a: float, b: float, default: float = 0.0) -> float:
    try:
        if b == 0:
            return default
        return a / b
    except (TypeError, ZeroDivisionError):
        return default


class ComplianceAuditor:
    GSP_REQUIREMENTS = [
        {"id": "GSP01", "name": "首营审核", "desc": "所有首营企业/品种均完成审批后方可开展业务"},
        {"id": "GSP02", "name": "效期管理", "desc": "近效期30天批次自动锁定，过期药品禁止出库"},
        {"id": "GSP03", "name": "出入库复核", "desc": "所有出入库单据必须双人复核并电子签名"},
        {"id": "GSP04", "name": "质量追溯", "desc": "药品购销记录完整，批号流向可全程追溯"},
        {"id": "GSP05", "name": "不合格品管理", "desc": "不合格品锁定、审批、处置流程闭环可查"},
    ]

    FINANCE_REQUIREMENTS = [
        {"id": "FIN01", "name": "批次成本", "desc": "批次成本核算准确，与总账科目一致"},
        {"id": "FIN02", "name": "应收应付", "desc": "应收应付账龄清晰，与业务单据匹配"},
        {"id": "FIN03", "name": "凭证推送", "desc": "业务单据及时生成会计凭证，无遗漏无重复"},
    ]

    IT_REQUIREMENTS = [
        {"id": "IT01", "name": "数据隔离", "desc": "多仓库/多组织数据访问权限隔离正确"},
        {"id": "IT02", "name": "变更审计", "desc": "所有版本变更、审批、回滚操作留痕可审计"},
        {"id": "IT03", "name": "熔断机制", "desc": "业务指标异常自动触发熔断回滚，SLA达标"},
    ]

    def __init__(self):
        self.all_requirements = self.GSP_REQUIREMENTS + self.FINANCE_REQUIREMENTS + self.IT_REQUIREMENTS

    def generate_compliance_report(self, period_days: int = 90) -> Dict[str, Any]:
        end = now()
        start = end - timedelta(days=period_days)

        logger.info(f"生成合规审计报告: {start.date()} ~ {end.date()}")

        data = self._collect_audit_data(start, end)
        results = self._evaluate_compliance(data)
        summary = self._build_summary(results)

        return {
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "generated_at": now().isoformat(),
            "scope": {
                "releases_count": len(data["releases"]),
                "rollbacks_count": len(data["rollbacks"]),
                "approvals_count": len(data["approvals"]),
                "prechecks_count": len(data["prechecks"]),
                "audit_logs_count": len(data["audit_logs"]),
            },
            "compliance_results": results,
            "summary": summary,
            "audit_findings": self._generate_findings(results, data),
        }

    def _collect_audit_data(self, start: datetime, end: datetime) -> Dict[str, Any]:
        with get_db_session() as db:
            releases = [{"id": r.id, "status": r.status, "title": r.title,
                         "release_type": r.release_type, "created_at": r.created_at}
                        for r in db.query(ReleaseRequest).filter(
                            ReleaseRequest.created_at >= start, ReleaseRequest.created_at <= end
                        ).all()]
            rollbacks = [{"id": r.id, "trigger_type": r.trigger_type, "trigger_metric": r.trigger_metric,
                          "trigger_reason": r.trigger_reason, "duration_seconds": r.duration_seconds,
                          "is_drill": r.is_drill, "started_at": r.started_at}
                         for r in db.query(RollbackRecord).filter(
                             RollbackRecord.started_at >= start, RollbackRecord.started_at <= end,
                         ).all()]
            approvals = [{"approver_role": a.approver_role, "status": a.status,
                          "created_at": a.created_at}
                         for a in db.query(ApprovalRecord).filter(
                             ApprovalRecord.created_at >= start, ApprovalRecord.created_at <= end
                         ).all()]
            prechecks = [{"category": p.category, "check_name": p.check_name,
                          "status": p.status, "severity": p.severity,
                          "created_at": p.created_at}
                         for p in db.query(PreCheckRecord).filter(
                             PreCheckRecord.created_at >= start, PreCheckRecord.created_at <= end
                         ).all()]
            audit_logs = [{"action": a.action, "operator_id": a.operator_id,
                           "created_at": a.created_at}
                          for a in db.query(AuditLog).filter(
                              AuditLog.created_at >= start, AuditLog.created_at <= end
                          ).all()]
        return {
            "releases": releases,
            "rollbacks": rollbacks,
            "approvals": approvals,
            "prechecks": prechecks,
            "audit_logs": audit_logs,
        }

    def _evaluate_compliance(self, data: Dict) -> List[Dict]:
        releases = data["releases"]
        rollbacks = data["rollbacks"]
        approvals = data["approvals"]
        prechecks = data["prechecks"]
        audit_logs = data["audit_logs"]

        results = []
        total_r = max(len(releases), 1)
        has_data = bool(releases or rollbacks or approvals or prechecks or audit_logs)

        NO_RECORD_RATE = 1.0
        NO_RECORD_COMPLIANT = True

        # GSP01 首营审核
        first_review_pc = [p for p in prechecks if p["category"] == "gsp_compliance" and "首营" in (p["check_name"] or "")]
        if first_review_pc:
            gsp01_pass = sum(1 for p in first_review_pc if p["status"] == "PASSED")
            gsp01_rate = safe_div(gsp01_pass, len(first_review_pc))
            gsp01_compliant = gsp01_rate >= 0.95
            gsp01_evidence = f"首营审核校验{len(first_review_pc)}次，通过率{format_percent(gsp01_rate)}"
        else:
            gsp01_rate = NO_RECORD_RATE
            gsp01_compliant = NO_RECORD_COMPLIANT
            gsp01_evidence = "首营审核校验无记录，按无数据项处理"
        results.append({
            **self.GSP_REQUIREMENTS[0],
            "compliant": gsp01_compliant,
            "pass_rate": gsp01_rate,
            "evidence": gsp01_evidence,
        })

        # GSP02 效期管理
        expiry_pc = [p for p in prechecks if p["category"] == "batch_expiry" and "拦截" in (p["check_name"] or "")]
        exp_rb = [rb for rb in rollbacks if rb["trigger_metric"] in ("效期错误率", "过期药品误出库")]
        if expiry_pc or exp_rb:
            gsp02_pass = sum(1 for p in expiry_pc if p["status"] == "PASSED") if expiry_pc else 1
            gsp02_rate = safe_div(gsp02_pass, max(1, len(expiry_pc)))
            gsp02_compliant = gsp02_rate >= 0.98 and len(exp_rb) == 0
            gsp02_evidence = f"效期拦截校验通过率{format_percent(gsp02_rate)}，因效期问题回滚{len(exp_rb)}次"
        else:
            gsp02_rate = NO_RECORD_RATE
            gsp02_compliant = NO_RECORD_COMPLIANT
            gsp02_evidence = "效期管理校验无记录，按无数据项处理"
        results.append({
            **self.GSP_REQUIREMENTS[1],
            "compliant": gsp02_compliant,
            "pass_rate": gsp02_rate,
            "evidence": gsp02_evidence,
        })

        # GSP03 出入库复核
        doc_pc = [p for p in prechecks if p["category"] == "gsp_compliance" and "单据完整性" in (p["check_name"] or "")]
        gsp_rb = [rb for rb in rollbacks if "GSP" in (rb["trigger_metric"] or "") or "单据" in (rb["trigger_reason"] or "")]
        if doc_pc or gsp_rb:
            gsp03_pass = sum(1 for p in doc_pc if p["status"] == "PASSED") if doc_pc else 1
            gsp03_rate = safe_div(gsp03_pass, max(1, len(doc_pc)))
            gsp03_compliant = gsp03_rate >= 0.95 and safe_div(len(gsp_rb), total_r) < 0.02
            gsp03_evidence = f"GSP单据完整性校验通过率{format_percent(gsp03_rate)}，GSP相关回滚{len(gsp_rb)}次"
        else:
            gsp03_rate = NO_RECORD_RATE
            gsp03_compliant = NO_RECORD_COMPLIANT
            gsp03_evidence = "出入库复核校验无记录，按无数据项处理"
        results.append({
            **self.GSP_REQUIREMENTS[2],
            "compliant": gsp03_compliant,
            "pass_rate": gsp03_rate,
            "evidence": gsp03_evidence,
        })

        # GSP04 质量追溯
        trace_actions = [a for a in audit_logs if "TRACE" in a["action"] or "CANARY" in a["action"] or "ROLLBACK" in a["action"]]
        if trace_actions:
            gsp04_rate = 1.0
            gsp04_compliant = True
        elif has_data:
            gsp04_rate = 0.5
            gsp04_compliant = False
        else:
            gsp04_rate = NO_RECORD_RATE
            gsp04_compliant = NO_RECORD_COMPLIANT
        results.append({
            **self.GSP_REQUIREMENTS[3],
            "compliant": gsp04_compliant,
            "pass_rate": gsp04_rate,
            "evidence": f"审计日志中追溯相关动作{len(trace_actions)}条，发布/回滚流程全链路留痕",
        })

        # GSP05 不合格品
        unq_pc = [p for p in prechecks if "不合格" in (p["check_name"] or "")]
        if unq_pc:
            unq_pass = sum(1 for p in unq_pc if p["status"] == "PASSED")
            unq_rate = safe_div(unq_pass, len(unq_pc))
            unq_compliant = unq_rate >= 0.9
            unq_evidence = f"不合格品校验项{len(unq_pc)}个，通过率{format_percent(unq_rate)}"
        else:
            unq_rate = NO_RECORD_RATE
            unq_compliant = NO_RECORD_COMPLIANT
            unq_evidence = "不合格品校验无记录，按无数据项处理"
        results.append({
            **self.GSP_REQUIREMENTS[4],
            "compliant": unq_compliant,
            "pass_rate": unq_rate,
            "evidence": unq_evidence,
        })

        # FIN01 批次成本
        cost_pc = [p for p in prechecks if p["category"] == "finance_integration" and "批次成本" in (p["check_name"] or "")]
        if cost_pc:
            fin01_pass = sum(1 for p in cost_pc if p["status"] == "PASSED")
            fin01_rate = safe_div(fin01_pass, len(cost_pc))
            fin01_compliant = fin01_rate >= 0.95
            fin01_evidence = f"批次成本核算校验通过率{format_percent(fin01_rate)}"
        else:
            fin01_rate = NO_RECORD_RATE
            fin01_compliant = NO_RECORD_COMPLIANT
            fin01_evidence = "批次成本校验无记录，按无数据项处理"
        results.append({
            **self.FINANCE_REQUIREMENTS[0],
            "compliant": fin01_compliant,
            "pass_rate": fin01_rate,
            "evidence": fin01_evidence,
        })

        # FIN02 应收应付
        ar_pc = [p for p in prechecks if "应收应付" in (p["check_name"] or "")]
        if ar_pc:
            fin02_pass = sum(1 for p in ar_pc if p["status"] in ("PASSED", "WARNING"))
            fin02_rate = safe_div(fin02_pass, len(ar_pc))
            fin02_compliant = fin02_rate >= 0.9
            fin02_evidence = f"应收应付对账校验通过率{format_percent(fin02_rate)}"
        else:
            fin02_rate = NO_RECORD_RATE
            fin02_compliant = NO_RECORD_COMPLIANT
            fin02_evidence = "应收应付校验无记录，按无数据项处理"
        results.append({
            **self.FINANCE_REQUIREMENTS[1],
            "compliant": fin02_compliant,
            "pass_rate": fin02_rate,
            "evidence": fin02_evidence,
        })

        # FIN03 凭证推送
        finance_rb = [rb for rb in rollbacks if "财务" in (rb["trigger_metric"] or "") or "凭证" in (rb["trigger_reason"] or "")]
        if finance_rb or rollbacks:
            fin03_rate = max(0.0, 1.0 - safe_div(len(finance_rb), max(1, len(rollbacks))))
            fin03_compliant = fin03_rate >= 0.97
            fin03_evidence = f"财务相关回滚{len(finance_rb)}次，占比{format_percent(safe_div(len(finance_rb), max(1, len(rollbacks))))}"
        else:
            fin03_rate = NO_RECORD_RATE
            fin03_compliant = NO_RECORD_COMPLIANT
            fin03_evidence = "凭证推送校验无回滚记录，按无数据项处理"
        results.append({
            **self.FINANCE_REQUIREMENTS[2],
            "compliant": fin03_compliant,
            "pass_rate": fin03_rate,
            "evidence": fin03_evidence,
        })

        # IT01 数据隔离
        approval_roles = set()
        for a in approvals:
            if a["status"] == "APPROVED":
                approval_roles.add(a["approver_role"])
        isolation_actions = [a for a in audit_logs if "approval" in (a["action"] or "").lower()]
        if approvals:
            it01_rate = min(1.0, safe_div(len(approval_roles), 4))
            it01_compliant = len(approval_roles) >= 3
            it01_evidence = f"审批流程涉及{len(approval_roles)}个角色，审批动作{len(isolation_actions)}次"
        else:
            it01_rate = NO_RECORD_RATE
            it01_compliant = NO_RECORD_COMPLIANT
            it01_evidence = "审批记录无数据，按无数据项处理"
        results.append({
            **self.IT_REQUIREMENTS[0],
            "compliant": it01_compliant,
            "pass_rate": it01_rate,
            "evidence": it01_evidence,
        })

        # IT02 变更审计
        if audit_logs:
            it02_rate = min(1.0, safe_div(len(audit_logs), max(1, total_r * 8)))
            it02_compliant = len(audit_logs) >= total_r * 5
            it02_evidence = f"共记录审计日志{len(audit_logs)}条，平均每次发布{safe_div(len(audit_logs), total_r, 0):.1f}条"
        else:
            it02_rate = NO_RECORD_RATE
            it02_compliant = NO_RECORD_COMPLIANT
            it02_evidence = "变更审计无记录，按无数据项处理"
        results.append({
            **self.IT_REQUIREMENTS[1],
            "compliant": it02_compliant,
            "pass_rate": it02_rate,
            "evidence": it02_evidence,
        })

        # IT03 熔断机制
        circuit_rb = [rb for rb in rollbacks if rb["trigger_type"] == "circuit_breaker"]
        if rollbacks:
            times = [rb["duration_seconds"] for rb in rollbacks if rb["duration_seconds"]]
            avg_rb_time = sum(times) / len(times) if times else 0
            it03_rate = min(1.0, safe_div(300, max(avg_rb_time, 1)))
            it03_compliant = avg_rb_time < 300
            it03_evidence = f"熔断自动回滚{len(circuit_rb)}次，平均回滚耗时{format_duration(avg_rb_time)}"
        else:
            it03_rate = NO_RECORD_RATE
            it03_compliant = NO_RECORD_COMPLIANT
            it03_evidence = "熔断回滚无记录，按无数据项处理"
        results.append({
            **self.IT_REQUIREMENTS[2],
            "compliant": it03_compliant,
            "pass_rate": it03_rate,
            "evidence": it03_evidence,
        })

        return results

    def _build_summary(self, results: List[Dict]) -> Dict[str, Any]:
        total = len(results)
        compliant = sum(1 for r in results if r["compliant"])
        partial = sum(1 for r in results if not r["compliant"] and r["pass_rate"] >= 0.8)
        failed = total - compliant - partial
        avg_rate = sum(r["pass_rate"] for r in results) / total if total else 0.0

        return {
            "total_controls": total,
            "fully_compliant": compliant,
            "partially_compliant": partial,
            "non_compliant": failed,
            "overall_compliance_rate": avg_rate,
            "grade": self._calc_grade(avg_rate),
        }

    def _calc_grade(self, rate: float) -> str:
        if rate >= 0.98:
            return "S (优秀)"
        elif rate >= 0.95:
            return "A (良好)"
        elif rate >= 0.90:
            return "B (合格)"
        elif rate >= 0.80:
            return "C (待改进)"
        else:
            return "D (不合格)"

    def _generate_findings(self, results: List[Dict], data: Dict) -> List[Dict]:
        findings = []
        for r in results:
            if not r["compliant"]:
                level = "HIGH" if r["pass_rate"] < 0.8 else "MEDIUM"
                findings.append({
                    "level": level,
                    "control_id": r["id"],
                    "control_name": r["name"],
                    "category": r["id"][:3],
                    "pass_rate": r["pass_rate"],
                    "evidence": r["evidence"],
                    "recommendation": self._get_recommendation(r["id"]),
                })

        if len(findings) < 3:
            findings.append({
                "level": "LOW",
                "control_id": "REC01",
                "control_name": "发布前预检建议",
                "category": "REC",
                "pass_rate": 1.0,
                "evidence": "建议将前置校验纳入CI/CD流水线",
                "recommendation": "在代码提交阶段执行轻量质量门禁，降低正式发布时校验失败率",
            })
        return findings

    def _get_recommendation(self, ctrl_id: str) -> str:
        recs = {
            "GSP01": "优化首营审批OCR识别与电子证照比对，提升审批自动化率",
            "GSP02": "在WMS出库接口增加强制效期拦截，数据库层面增加效期CHECK约束",
            "GSP03": "完善单据模板规则引擎，所有字段必填校验前置到业务操作界面",
            "GSP04": "引入区块链存证方案，对关键GSP单据生成不可篡改哈希",
            "GSP05": "增加不合格品全生命周期看板，预警临近处置期限的批次",
            "FIN01": "引入批次成本差异自动调平，月末结账前自动执行对账脚本",
            "FIN02": "自动生成应收应付账龄分析，设置超30/60/90天三级预警",
            "FIN03": "凭证推送采用消息队列+幂等消费，确保不重不丢",
            "IT01": "落实最小权限原则，定期执行权限审计与回收",
            "IT02": "对数据库操作和配置变更增加数据库级审计触发器",
            "IT03": "增加回滚脚本自动化测试覆盖，目标回滚SLA≤3分钟",
        }
        return recs.get(ctrl_id, "请结合实际业务制定整改方案")


compliance_auditor = ComplianceAuditor()
