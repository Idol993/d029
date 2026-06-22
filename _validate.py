import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

print("=" * 50)
print("  医药ERP发布回滚平台 - 模块导入验证")
print("=" * 50)
print()

# 1. 核心配置模块
from config.settings import settings
print("[1/7] 配置模块加载: OK")
print("      APP_NAME =", settings.APP_NAME)
print("      仓库分级: %d 类" % len(settings.WAREHOUSE_TYPES))
print("      审批矩阵: 常规%d级 / Hotfix%d级" % (
    len(settings.APPROVAL_MATRIX['regular']),
    len(settings.APPROVAL_MATRIX['hotfix']),
))
print("      灰度阶段: %d 级" % len(settings.canary.stages))
print()

# 2. 工具与日志
from common.utils import generate_id
print("[2/7] 工具模块加载: OK")
print("      generate_id() =", generate_id('TEST')[:24] + "...")
print()

from common.logger import get_logger
print("[3/7] 日志模块加载: OK")
print("      Logger name =", get_logger('test').name)
print()

# 3. 数据库模块
from common.db import init_db
init_db()
print("[4/7] 数据库模块加载: OK")
print("      SQLite数据库已自动创建于 data/")
print()

# 4. 通知与API
from common.notifier import notifier
print("[5/7] 通知模块加载: OK")
print("      企微:", settings.notification.wecom_enabled,
      "| 钉钉:", settings.notification.dingtalk_enabled,
      "| 邮件:", settings.notification.email_enabled)
print()

# 5. 核心业务模块枚举
from modules.pre_check.models import CheckStatus, CheckSeverity
from modules.approval.models import ApprovalStatus, ApprovalType
from modules.canary.models import CanaryStageStatus, RollbackTriggerType
print("[6/7] 核心业务状态枚举加载: OK")
print("      前置校验状态:", [e.value for e in CheckStatus])
print("      审批状态:", [e.value for e in ApprovalStatus])
print("      灰度状态:", [e.value for e in list(CanaryStageStatus)[:4]], "...")
print()

# 6. 审计与报表
from modules.audit.compliance_audit import compliance_auditor
from modules.audit.rollback_drill import rollback_drill_engine
print("[7/7] 审计与报表模块加载: OK")
print("      合规控制点:", len(compliance_auditor.all_requirements), "个")
print("      演练场景:", len(rollback_drill_engine.SCENARIOS), "个")
for s in rollback_drill_engine.SCENARIOS:
    print("        -", s['id'], ":", s['name'])
print()

print("=" * 50)
print("  ✅ 全部模块导入验证通过！")
print("=" * 50)
print()
print("您现在可以运行以下命令开始使用:")
print()
print("  运行完整演示  -> python main.py demo --fast")
print("  查看CLI帮助  -> python main.py --help")
print("  查看子命令帮助-> python main.py submit --help")
print("                    python main.py approval --help")
print("                    python main.py report --help")
print()
