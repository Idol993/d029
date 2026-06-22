import os
from pathlib import Path
from typing import Dict, List, Any
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


class DatabaseConfig(BaseModel):
    type: str = Field(default_factory=lambda: os.getenv("DB_TYPE", "sqlite"))
    host: str = Field(default_factory=lambda: os.getenv("DB_HOST", "127.0.0.1"))
    port: int = Field(default_factory=lambda: int(os.getenv("DB_PORT", "3306")))
    name: str = Field(default_factory=lambda: os.getenv("DB_NAME", "pharma_erp_release"))
    user: str = Field(default_factory=lambda: os.getenv("DB_USER", "root"))
    password: str = Field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))
    pool_size: int = Field(default_factory=lambda: int(os.getenv("DB_POOL_SIZE", "10")))
    max_overflow: int = Field(default_factory=lambda: int(os.getenv("DB_MAX_OVERFLOW", "20")))

    @property
    def connection_url(self) -> str:
        if self.type == "mysql":
            return (
                f"mysql+mysqlconnector://{self.user}:{self.password}"
                f"@{self.host}:{self.port}/{self.name}?charset=utf8mb4"
            )
        elif self.type == "postgresql":
            return (
                f"postgresql+psycopg2://{self.user}:{self.password}"
                f"@{self.host}:{self.port}/{self.name}"
            )
        return f"sqlite:///{BASE_DIR / 'data' / 'app.db'}"


class APIConfig(BaseModel):
    base_url: str
    timeout: int = 30
    user: str = ""
    password: str = ""


class NotificationConfig(BaseModel):
    wecom_enabled: bool = Field(default_factory=lambda: os.getenv("WECOM_ENABLED", "true").lower() == "true")
    wecom_webhook: str = Field(default_factory=lambda: os.getenv("WECOM_WEBHOOK_URL", ""))
    dingtalk_enabled: bool = Field(default_factory=lambda: os.getenv("DINGTALK_ENABLED", "false").lower() == "true")
    dingtalk_webhook: str = Field(default_factory=lambda: os.getenv("DINGTALK_WEBHOOK_URL", ""))
    dingtalk_secret: str = Field(default_factory=lambda: os.getenv("DINGTALK_SECRET", ""))
    email_enabled: bool = Field(default_factory=lambda: os.getenv("EMAIL_ENABLED", "true").lower() == "true")
    smtp_host: str = Field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_port: int = Field(default_factory=lambda: int(os.getenv("SMTP_PORT", "465")))
    smtp_user: str = Field(default_factory=lambda: os.getenv("SMTP_USER", ""))
    smtp_password: str = Field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""))
    smtp_use_ssl: bool = Field(default_factory=lambda: os.getenv("SMTP_USE_SSL", "true").lower() == "true")
    email_recipients: List[str] = Field(
        default_factory=lambda: [
            e.strip() for e in os.getenv("EMAIL_RECIPIENTS", "").split(",") if e.strip()
        ]
    )


class ThresholdConfig(BaseModel):
    inventory_diff_rate: float = Field(
        default_factory=lambda: float(os.getenv("THRESHOLD_INVENTORY_DIFF_RATE", "0.005"))
    )
    expiry_error_rate: float = Field(
        default_factory=lambda: float(os.getenv("THRESHOLD_EXPIRY_ERROR_RATE", "0.001"))
    )
    gsp_doc_failure_rate: float = Field(
        default_factory=lambda: float(os.getenv("THRESHOLD_GSP_DOC_FAILURE_RATE", "0.01"))
    )
    finance_mismatch_rate: float = Field(
        default_factory=lambda: float(os.getenv("THRESHOLD_FINANCE_DATA_MISMATCH_RATE", "0.005"))
    )
    order_fail_rate: float = Field(
        default_factory=lambda: float(os.getenv("THRESHOLD_ORDER_FAIL_RATE", "0.02"))
    )
    monitor_max_failures: int = Field(
        default_factory=lambda: int(os.getenv("MONITOR_MAX_FAILURES", "3"))
    )


class CanaryConfig(BaseModel):
    stages: List[List[str]] = Field(
        default_factory=lambda: [
            [w.strip() for w in os.getenv("CANARY_STAGE1_WAREHOUSES", "WH_NORMAL,WH_OTC").split(",") if w.strip()],
            [w.strip() for w in os.getenv("CANARY_STAGE2_WAREHOUSES", "WH_COOL,WH_RX").split(",") if w.strip()],
            [w.strip() for w in os.getenv("CANARY_STAGE3_WAREHOUSES", "WH_COLD,WH_SPECIAL").split(",") if w.strip()],
        ]
    )
    stage_duration_minutes: int = Field(
        default_factory=lambda: int(os.getenv("CANARY_STAGE_DURATION_MINUTES", "60"))
    )
    auto_advance: bool = Field(
        default_factory=lambda: os.getenv("CANARY_AUTO_ADVANCE", "true").lower() == "true"
    )
    monitor_interval_seconds: int = Field(
        default_factory=lambda: int(os.getenv("MONITOR_INTERVAL_SECONDS", "300"))
    )
    circuit_breaker_enabled: bool = Field(
        default_factory=lambda: os.getenv("CIRCUIT_BREAKER_ENABLED", "true").lower() == "true"
    )


class ReportConfig(BaseModel):
    output_dir: Path = Field(
        default_factory=lambda: Path(os.getenv("REPORT_OUTPUT_DIR", str(BASE_DIR / "reports")))
    )
    automatic_weekly: bool = Field(
        default_factory=lambda: os.getenv("REPORT_AUTOMATIC_WEEKLY", "true").lower() == "true"
    )
    day_of_week: int = Field(default_factory=lambda: int(os.getenv("REPORT_DAY_OF_WEEK", "0")))
    formats: List[str] = Field(
        default_factory=lambda: [
            f.strip().lower() for f in os.getenv("REPORT_FORMAT", "pdf,excel").split(",") if f.strip()
        ]
    )


class DrillConfig(BaseModel):
    monthly_enabled: bool = Field(
        default_factory=lambda: os.getenv("DRILL_MONTHLY_ENABLED", "true").lower() == "true"
    )
    day_of_month: int = Field(default_factory=lambda: int(os.getenv("DRILL_DAY_OF_MONTH", "1")))
    hour: int = Field(default_factory=lambda: int(os.getenv("DRILL_HOUR", "2")))
    timeout_minutes: int = Field(
        default_factory=lambda: int(os.getenv("DRILL_TIMEOUT_MINUTES", "60"))
    )


class LogConfig(BaseModel):
    level: str = Field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    dir: Path = Field(
        default_factory=lambda: Path(os.getenv("LOG_DIR", str(BASE_DIR / "logs")))
    )
    max_bytes: int = Field(
        default_factory=lambda: int(os.getenv("LOG_FILE_MAX_BYTES", "10485760"))
    )
    backup_count: int = Field(
        default_factory=lambda: int(os.getenv("LOG_FILE_BACKUP_COUNT", "30"))
    )


class Settings:
    APP_ENV: str = os.getenv("APP_ENV", "production")
    APP_NAME: str = os.getenv("APP_NAME", "医药ERP发布回滚自动化平台")
    APP_VERSION: str = os.getenv("APP_VERSION", "1.0.0")

    db: DatabaseConfig = DatabaseConfig()
    notification: NotificationConfig = NotificationConfig()
    threshold: ThresholdConfig = ThresholdConfig()
    canary: CanaryConfig = CanaryConfig()
    report: ReportConfig = ReportConfig()
    drill: DrillConfig = DrillConfig()
    log: LogConfig = LogConfig()

    erp_api: APIConfig = APIConfig(
        base_url=os.getenv("ERP_API_BASE_URL", "https://erp.example.com/api"),
        timeout=int(os.getenv("ERP_API_TIMEOUT", "30")),
        user=os.getenv("ERP_API_USER", ""),
        password=os.getenv("ERP_API_PASSWORD", ""),
    )
    wms_api: APIConfig = APIConfig(
        base_url=os.getenv("WMS_API_BASE_URL", "https://wms.example.com/api"),
        timeout=int(os.getenv("WMS_API_TIMEOUT", "30")),
    )
    finance_api: APIConfig = APIConfig(
        base_url=os.getenv("FINANCE_API_BASE_URL", "https://finance.example.com/api"),
        timeout=int(os.getenv("FINANCE_API_TIMEOUT", "30")),
    )
    gsp_api: APIConfig = APIConfig(
        base_url=os.getenv("GSP_API_BASE_URL", "https://gsp.example.com/api"),
        timeout=int(os.getenv("GSP_API_TIMEOUT", "30")),
    )

    # 审批矩阵配置
    APPROVAL_MATRIX: Dict[str, List[Dict[str, Any]]] = {
        "regular": [
            {
                "stage": "business",
                "name": "业务审批",
                "role": "BUSINESS_MANAGER",
                "description": "采购/销售流转与订单履约评估",
                "timeout_hours": 48,
            },
            {
                "stage": "qa",
                "name": "质管审批",
                "role": "QA_MANAGER",
                "description": "GSP合规、效期管理与质量追溯评估",
                "timeout_hours": 48,
            },
            {
                "stage": "finance",
                "name": "财务审批",
                "role": "FINANCE_MANAGER",
                "description": "批次成本、发票流转与资金结算评估",
                "timeout_hours": 48,
            },
            {
                "stage": "it",
                "name": "IT审批",
                "role": "IT_MANAGER",
                "description": "系统架构、数据隔离与网络安全评估",
                "timeout_hours": 24,
            },
        ],
        "hotfix": [
            {
                "stage": "it",
                "name": "IT快速审批",
                "role": "IT_DIRECTOR",
                "description": "紧急变更风险评估",
                "timeout_hours": 2,
                "parallel": True,
            },
            {
                "stage": "qa",
                "name": "质管紧急审批",
                "role": "QA_DIRECTOR",
                "description": "GSP合规快速评估",
                "timeout_hours": 2,
                "parallel": True,
            },
        ],
    }

    # 仓库类型映射
    WAREHOUSE_TYPES: Dict[str, Dict[str, Any]] = {
        "WH_NORMAL": {"name": "常温库", "priority": 1, "risk_level": "low"},
        "WH_OTC": {"name": "OTC药品库", "priority": 1, "risk_level": "low"},
        "WH_COOL": {"name": "阴凉库", "priority": 2, "risk_level": "medium"},
        "WH_RX": {"name": "处方药库", "priority": 2, "risk_level": "medium"},
        "WH_COLD": {"name": "冷藏库/冷链库", "priority": 3, "risk_level": "high"},
        "WH_SPECIAL": {"name": "特殊管理药品库", "priority": 3, "risk_level": "high"},
    }

    # 发布状态枚举
    RELEASE_STATUS = {
        "CREATED": "已创建",
        "PRE_CHECK_RUNNING": "前置校验中",
        "PRE_CHECK_PASSED": "前置校验通过",
        "PRE_CHECK_FAILED": "前置校验失败",
        "APPROVAL_PENDING": "待审批",
        "APPROVAL_IN_PROGRESS": "审批中",
        "APPROVAL_PASSED": "审批通过",
        "APPROVAL_REJECTED": "审批拒绝",
        "CANARY_RUNNING": "灰度发布中",
        "CANARY_PAUSED": "灰度暂停",
        "FULL_RELEASE": "全量发布",
        "ROLLBACK_TRIGGERED": "已触发回滚",
        "ROLLBACK_COMPLETED": "回滚完成",
        "RELEASE_COMPLETED": "发布完成",
        "RELEASE_ABORTED": "发布中止",
    }

    @classmethod
    def ensure_dirs(cls):
        for d in [cls.log.dir, cls.report.output_dir, BASE_DIR / "data"]:
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
