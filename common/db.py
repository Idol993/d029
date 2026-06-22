from contextlib import contextmanager
from typing import Generator, Optional
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Float, Boolean, JSON, BigInteger, ForeignKey, Index
from sqlalchemy.orm import sessionmaker, Session, declarative_base, relationship
from sqlalchemy.pool import QueuePool
from datetime import datetime

from config.settings import settings
from common.logger import get_logger
from common.utils import generate_id

logger = get_logger("db")

engine = create_engine(
    settings.db.connection_url,
    poolclass=QueuePool,
    pool_size=settings.db.pool_size,
    max_overflow=settings.db.max_overflow,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class ReleaseRequest(Base):
    __tablename__ = "release_requests"
    __table_args__ = (
        Index("idx_release_version", "target_version"),
        Index("idx_release_status", "status"),
        Index("idx_release_created", "created_at"),
    )

    id = Column(String(64), primary_key=True)
    title = Column(String(256), nullable=False)
    release_type = Column(String(32), nullable=False, default="regular")
    target_version = Column(String(64), nullable=False)
    source_version = Column(String(64), nullable=False)
    change_summary = Column(Text, nullable=True)
    submitter_id = Column(String(64), nullable=False)
    submitter_name = Column(String(128), nullable=False)
    status = Column(String(64), nullable=False, default="CREATED")
    emergency_reason = Column(Text, nullable=True)
    deviation_report = Column(Text, nullable=True)
    pre_check_result = Column(JSON, nullable=True)
    canary_config = Column(JSON, nullable=True)
    rollback_snapshot = Column(JSON, nullable=True)
    meta_data = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)
    completed_at = Column(DateTime, nullable=True)

    approval_records = relationship("ApprovalRecord", back_populates="release", cascade="all, delete-orphan")
    canary_stages = relationship("CanaryStageRecord", back_populates="release", cascade="all, delete-orphan")
    monitor_records = relationship("MonitorRecord", back_populates="release", cascade="all, delete-orphan")
    rollback_records = relationship("RollbackRecord", back_populates="release", cascade="all, delete-orphan")


class ApprovalRecord(Base):
    __tablename__ = "approval_records"
    __table_args__ = (
        Index("idx_approval_release", "release_id"),
        Index("idx_approval_stage", "stage"),
        Index("idx_approval_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    release_id = Column(String(64), ForeignKey("release_requests.id"), nullable=False)
    stage = Column(String(64), nullable=False)
    stage_name = Column(String(128), nullable=False)
    stage_order = Column(Integer, nullable=False, default=0)
    approver_role = Column(String(64), nullable=False)
    approver_id = Column(String(64), nullable=True)
    approver_name = Column(String(128), nullable=True)
    status = Column(String(32), nullable=False, default="PENDING")
    comment = Column(Text, nullable=True)
    is_parallel = Column(Boolean, nullable=False, default=False)
    assigned_at = Column(DateTime, nullable=True)
    due_at = Column(DateTime, nullable=True)
    approved_at = Column(DateTime, nullable=True)
    timeout_hours = Column(Integer, nullable=False, default=48)
    meta_data = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    release = relationship("ReleaseRequest", back_populates="approval_records")


class PreCheckRecord(Base):
    __tablename__ = "pre_check_records"
    __table_args__ = (
        Index("idx_precheck_release", "release_id"),
        Index("idx_precheck_category", "category"),
        Index("idx_precheck_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    release_id = Column(String(64), nullable=False)
    category = Column(String(64), nullable=False)
    check_name = Column(String(256), nullable=False)
    status = Column(String(32), nullable=False, default="RUNNING")
    severity = Column(String(16), nullable=False, default="high")
    actual_value = Column(JSON, nullable=True)
    threshold_value = Column(JSON, nullable=True)
    pass_rate = Column(Float, nullable=True)
    result_summary = Column(Text, nullable=True)
    fix_suggestion = Column(Text, nullable=True)
    details = Column(JSON, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class CanaryStageRecord(Base):
    __tablename__ = "canary_stage_records"
    __table_args__ = (
        Index("idx_canary_release", "release_id"),
        Index("idx_canary_stage", "stage_index"),
        Index("idx_canary_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    release_id = Column(String(64), ForeignKey("release_requests.id"), nullable=False)
    stage_index = Column(Integer, nullable=False)
    stage_name = Column(String(128), nullable=False)
    warehouses = Column(JSON, nullable=False)
    status = Column(String(32), nullable=False, default="PENDING")
    started_at = Column(DateTime, nullable=True)
    scheduled_end_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    duration_minutes = Column(Float, nullable=True)
    monitor_stats = Column(JSON, nullable=True)
    advance_decision = Column(String(32), nullable=True)
    advance_reason = Column(Text, nullable=True)
    meta_data = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)

    release = relationship("ReleaseRequest", back_populates="canary_stages")


class MonitorRecord(Base):
    __tablename__ = "monitor_records"
    __table_args__ = (
        Index("idx_monitor_release", "release_id"),
        Index("idx_monitor_time", "recorded_at"),
        Index("idx_monitor_stage", "canary_stage_id"),
    )

    id = Column(String(64), primary_key=True)
    release_id = Column(String(64), ForeignKey("release_requests.id"), nullable=False)
    canary_stage_id = Column(String(64), nullable=True)
    metric_name = Column(String(128), nullable=False)
    metric_category = Column(String(64), nullable=False)
    metric_value = Column(Float, nullable=False)
    threshold_value = Column(Float, nullable=True)
    breach = Column(Boolean, nullable=False, default=False)
    unit = Column(String(32), nullable=True)
    warehouse_scope = Column(JSON, nullable=True)
    raw_data = Column(JSON, nullable=True)
    recorded_at = Column(DateTime, nullable=False, default=datetime.now)

    release = relationship("ReleaseRequest", back_populates="monitor_records")


class RollbackRecord(Base):
    __tablename__ = "rollback_records"
    __table_args__ = (
        Index("idx_rollback_release", "release_id"),
        Index("idx_rollback_trigger", "trigger_type"),
        Index("idx_rollback_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    release_id = Column(String(64), ForeignKey("release_requests.id"), nullable=False)
    trigger_type = Column(String(64), nullable=False)
    trigger_reason = Column(Text, nullable=False)
    trigger_metric = Column(String(128), nullable=True)
    trigger_value = Column(Float, nullable=True)
    target_version = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="TRIGGERED")
    affected_warehouses = Column(JSON, nullable=True)
    affected_documents = Column(JSON, nullable=True)
    gsp_impact_report = Column(JSON, nullable=True)
    finance_impact_report = Column(JSON, nullable=True)
    rollback_script = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=False, default=datetime.now)
    finished_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    operator_id = Column(String(64), nullable=True)
    is_drill = Column(Boolean, nullable=False, default=False)
    drill_id = Column(String(64), nullable=True)
    meta_data = Column("metadata", JSON, nullable=True)
    completed_at = Column(DateTime, nullable=True)

    release = relationship("ReleaseRequest", back_populates="rollback_records")


class DrillRecord(Base):
    __tablename__ = "drill_records"
    __table_args__ = (
        Index("idx_drill_date", "scheduled_at"),
        Index("idx_drill_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    name = Column(String(256), nullable=False)
    drill_type = Column(String(64), nullable=False, default="monthly")
    status = Column(String(32), nullable=False, default="SCHEDULED")
    scheduled_at = Column(DateTime, nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    timeout_minutes = Column(Integer, nullable=False, default=60)
    simulated_release_id = Column(String(64), nullable=True)
    scenario = Column(JSON, nullable=True)
    results = Column(JSON, nullable=True)
    passed = Column(Boolean, nullable=True)
    findings = Column(JSON, nullable=True)
    created_by = Column(String(64), nullable=True)
    meta_data = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class NotificationLog(Base):
    __tablename__ = "notification_logs"
    __table_args__ = (
        Index("idx_notif_channel", "channel"),
        Index("idx_notif_time", "created_at"),
        Index("idx_notif_rel", "related_id"),
    )

    id = Column(String(64), primary_key=True, default=lambda: generate_id("NL"))
    channel = Column(String(32), nullable=False)
    notification_type = Column(String(64), nullable=False)
    title = Column(String(512), nullable=False)
    content = Column(Text, nullable=True)
    recipients = Column(JSON, nullable=True)
    status = Column(String(32), nullable=False, default="PENDING")
    error_message = Column(Text, nullable=True)
    related_id = Column(String(64), nullable=True)
    related_type = Column(String(64), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_action", "action"),
        Index("idx_audit_entity", "entity_type", "entity_id"),
        Index("idx_audit_time", "created_at"),
        Index("idx_audit_user", "operator_id"),
    )

    id = Column(String(64), primary_key=True, default=lambda: generate_id("AL"))
    action = Column(String(128), nullable=False)
    entity_type = Column(String(64), nullable=True)
    entity_id = Column(String(64), nullable=True)
    operator_id = Column(String(64), nullable=True)
    operator_name = Column(String(128), nullable=True)
    old_value = Column(JSON, nullable=True)
    new_value = Column(JSON, nullable=True)
    ip_address = Column(String(64), nullable=True)
    user_agent = Column(String(256), nullable=True)
    trace_id = Column(String(64), nullable=True)
    remark = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception as e:
        session.rollback()
        logger.error(f"数据库事务异常: {e}")
        raise
    finally:
        session.close()


def init_db():
    logger.info("初始化数据库表结构...")
    Base.metadata.create_all(bind=engine)
    logger.info("数据库表结构初始化完成")
