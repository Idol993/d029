from typing import Dict, List, Optional
import copy

from config.settings import settings
from common.logger import get_logger
from .models import ApprovalStageDef, ApprovalType

logger = get_logger("approval.matrix")


class ApprovalMatrix:
    def __init__(self):
        self.matrix_config = settings.APPROVAL_MATRIX

    def get_stage_definitions(self, release_type: ApprovalType) -> List[ApprovalStageDef]:
        key = release_type.value
        if key not in self.matrix_config:
            logger.warning(f"发布类型 {key} 未配置审批矩阵，使用默认常规发布矩阵")
            key = ApprovalType.REGULAR.value

        stages_raw = self.matrix_config.get(key, [])
        stages = []
        for idx, raw in enumerate(stages_raw):
            stages.append(ApprovalStageDef(
                stage=raw.get("stage", f"stage_{idx}"),
                name=raw.get("name", f"阶段{idx + 1}"),
                role=raw.get("role", "APPROVER"),
                description=raw.get("description", ""),
                timeout_hours=raw.get("timeout_hours", 48),
                stage_order=idx,
                parallel=raw.get("parallel", False),
                default_approvers=raw.get("approvers", []),
            ))
        return stages

    def get_parallel_groups(self, release_type: ApprovalType) -> List[List[int]]:
        stages = self.get_stage_definitions(release_type)
        groups: List[List[int]] = []
        current_parallel: List[int] = []

        for idx, stage in enumerate(stages):
            if stage.parallel:
                current_parallel.append(idx)
            else:
                if current_parallel:
                    groups.append(current_parallel)
                    current_parallel = []
                groups.append([idx])

        if current_parallel:
            groups.append(current_parallel)

        logger.info(f"[{release_type.value}] 审批阶段分为 {len(groups)} 组 (并行组: "
                    f"{sum(1 for g in groups if len(g) > 1)} 个)")
        return groups

    def determine_release_type(
        self,
        has_emergency_tag: bool = False,
        keywords_in_title: Optional[List[str]] = None,
        explicit_type: Optional[str] = None,
        severity_tag: Optional[str] = None,
    ) -> ApprovalType:
        if explicit_type:
            try:
                return ApprovalType(explicit_type.lower())
            except ValueError:
                pass

        if has_emergency_tag:
            return ApprovalType.HOTFIX

        if severity_tag and severity_tag.upper() in ("CRITICAL", "URGENT", "BLOCKER", "SEV1", "P0"):
            return ApprovalType.HOTFIX

        hotfix_keywords = ["紧急", "hotfix", "修复", "故障", "宕机", "线上bug", "事故", "P0", "加急"]
        if keywords_in_title:
            lower_kw = [k.lower() for k in keywords_in_title]
            if any(k in " ".join(lower_kw) for k in hotfix_keywords):
                return ApprovalType.HOTFIX

        return ApprovalType.REGULAR

    def suggest_approvers_for_role(self, role: str) -> List[Dict]:
        role_map: Dict[str, List[Dict]] = {
            "BUSINESS_MANAGER": [
                {"id": "U_BIZ_001", "name": "张经理", "email": "zhang@example.com", "phone": "13800000001"},
                {"id": "U_BIZ_002", "name": "王主管", "email": "wang@example.com", "phone": "13800000002"},
            ],
            "QA_MANAGER": [
                {"id": "U_QA_001", "name": "李质管", "email": "liqa@example.com", "phone": "13800000003"},
                {"id": "U_QA_002", "name": "陈主任", "email": "chen@example.com", "phone": "13800000004"},
            ],
            "FINANCE_MANAGER": [
                {"id": "U_FIN_001", "name": "赵财务", "email": "zhao@example.com", "phone": "13800000005"},
                {"id": "U_FIN_002", "name": "孙总监", "email": "sun@example.com", "phone": "13800000006"},
            ],
            "IT_MANAGER": [
                {"id": "U_IT_001", "name": "周运维", "email": "zhou@example.com", "phone": "13800000007"},
                {"id": "U_IT_002", "name": "吴开发", "email": "wu@example.com", "phone": "13800000008"},
            ],
            "IT_DIRECTOR": [
                {"id": "U_ITD_001", "name": "郑总监", "email": "zheng@example.com", "phone": "13800000009"},
            ],
            "QA_DIRECTOR": [
                {"id": "U_QAD_001", "name": "冯总监", "email": "feng@example.com", "phone": "13800000010"},
            ],
        }
        return copy.deepcopy(role_map.get(role, []))


approval_matrix = ApprovalMatrix()
