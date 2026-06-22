-- ================================================================
-- 医药商业 ERP 进销存系统 版本发布与智能回滚自动化平台
-- 数据库表结构设计 (MySQL 8.0+ / PostgreSQL 12+)
-- 字符集: utf8mb4
-- ================================================================

-- -------------------------------------------------------------
-- 1. 发布申请表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS release_requests (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    title               VARCHAR(256)  NOT NULL COMMENT '发布标题',
    release_type        VARCHAR(32)   NOT NULL DEFAULT 'regular' COMMENT 'regular=常规迭代 hotfix=紧急热修复',
    target_version      VARCHAR(64)   NOT NULL COMMENT '目标版本号',
    source_version      VARCHAR(64)   NOT NULL COMMENT '当前/回退版本号',
    change_summary      TEXT          NULL COMMENT '变更摘要',
    submitter_id        VARCHAR(64)   NOT NULL COMMENT '提交人ID',
    submitter_name      VARCHAR(128)  NOT NULL COMMENT '提交人姓名',
    status              VARCHAR(64)   NOT NULL DEFAULT 'CREATED' COMMENT '发布状态枚举',
    emergency_reason    TEXT          NULL COMMENT '紧急发布原因',
    deviation_report    TEXT          NULL COMMENT '偏差报告(Hotfix事后补签)',
    pre_check_result    JSON          NULL COMMENT '前置校验汇总结果',
    canary_config       JSON          NULL COMMENT '灰度发布配置',
    rollback_snapshot   JSON          NULL COMMENT '回滚影响报告快照',
    metadata            JSON          NULL COMMENT '扩展元数据',
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    completed_at        DATETIME      NULL COMMENT '结束时间',
    INDEX idx_release_version (target_version),
    INDEX idx_release_status (status),
    INDEX idx_release_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='发布申请主表';

-- -------------------------------------------------------------
-- 2. 审批记录表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS approval_records (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    release_id          VARCHAR(64)   NOT NULL COMMENT '关联发布单',
    stage               VARCHAR(64)   NOT NULL COMMENT '审批阶段标识 business/qa/finance/it',
    stage_name          VARCHAR(128)  NOT NULL COMMENT '审批阶段名称',
    stage_order         INT           NOT NULL DEFAULT 0 COMMENT '顺序号',
    approver_role       VARCHAR(64)   NOT NULL COMMENT '审批角色',
    approver_id         VARCHAR(64)   NULL COMMENT '审批人ID',
    approver_name       VARCHAR(128)  NULL COMMENT '审批人姓名',
    status              VARCHAR(32)   NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/ASSIGNED/APPROVED/REJECTED/POST_APPROVED/TIMEOUT',
    comment             TEXT          NULL COMMENT '审批意见',
    is_parallel         TINYINT(1)    NOT NULL DEFAULT 0 COMMENT '是否并行审批组',
    assigned_at         DATETIME      NULL COMMENT '分配时间',
    due_at              DATETIME      NULL COMMENT '审批截止时间',
    approved_at         DATETIME      NULL COMMENT '审批完成时间',
    timeout_hours       INT           NOT NULL DEFAULT 48 COMMENT '审批超时(小时)',
    metadata            JSON          NULL COMMENT '扩展信息',
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_approval_release (release_id),
    INDEX idx_approval_stage (stage),
    INDEX idx_approval_status (status),
    CONSTRAINT fk_appr_release FOREIGN KEY (release_id) REFERENCES release_requests(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='审批流程记录';

-- -------------------------------------------------------------
-- 3. 前置校验明细表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pre_check_records (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    release_id          VARCHAR(64)   NOT NULL COMMENT '关联发布单',
    category            VARCHAR(64)   NOT NULL COMMENT 'batch_expiry/inventory_consistency/gsp_compliance/finance_integration',
    check_name          VARCHAR(256)  NOT NULL COMMENT '校验项名称',
    status              VARCHAR(32)   NOT NULL DEFAULT 'RUNNING' COMMENT 'RUNNING/PASSED/FAILED/WARNING/ERROR/SKIPPED',
    severity            VARCHAR(16)   NOT NULL DEFAULT 'high' COMMENT 'critical/high/medium/low',
    actual_value        JSON          NULL COMMENT '实际值',
    threshold_value     JSON          NULL COMMENT '阈值',
    pass_rate           DOUBLE        NULL COMMENT '单项通过率 0~1',
    result_summary      TEXT          NULL COMMENT '结果摘要',
    fix_suggestion      TEXT          NULL COMMENT '修复建议',
    details             JSON          NULL COMMENT '详细明细',
    started_at          DATETIME      NULL,
    finished_at         DATETIME      NULL,
    duration_seconds    DOUBLE        NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_precheck_release (release_id),
    INDEX idx_precheck_category (category),
    INDEX idx_precheck_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='发布前置校验明细';

-- -------------------------------------------------------------
-- 4. 灰度发布阶段表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS canary_stage_records (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    release_id          VARCHAR(64)   NOT NULL,
    stage_index         INT           NOT NULL COMMENT '阶段序号 0/1/2',
    stage_name          VARCHAR(128)  NOT NULL COMMENT '阶段名称',
    warehouses          JSON          NOT NULL COMMENT '包含的仓库ID列表',
    status              VARCHAR(32)   NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/DEPLOYING/MONITORING/PASSED/PAUSED/FAILED/ROLLBACK_TRIGGERED',
    started_at          DATETIME      NULL,
    scheduled_end_at    DATETIME      NULL COMMENT '预计结束时间',
    finished_at         DATETIME      NULL,
    duration_minutes    DOUBLE        NULL COMMENT '实际耗时(分钟)',
    monitor_stats       JSON          NULL COMMENT '监控汇总数据',
    advance_decision    VARCHAR(32)   NULL COMMENT 'ADVANCE/HOLD/EXTEND/ROLLBACK',
    advance_reason      TEXT          NULL,
    metadata            JSON          NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_canary_release (release_id),
    INDEX idx_canary_stage (stage_index),
    INDEX idx_canary_status (status),
    CONSTRAINT fk_canary_release FOREIGN KEY (release_id) REFERENCES release_requests(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='灰度发布阶段记录';

-- -------------------------------------------------------------
-- 5. 业务监控指标表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS monitor_records (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    release_id          VARCHAR(64)   NOT NULL,
    canary_stage_id     VARCHAR(64)   NULL,
    metric_name         VARCHAR(128)  NOT NULL COMMENT '指标名称',
    metric_category     VARCHAR(64)   NOT NULL COMMENT 'inventory/expiry/gsp_document/finance/order/system',
    metric_value        DOUBLE        NOT NULL COMMENT '指标数值',
    threshold_value     DOUBLE        NULL COMMENT '安全阈值',
    breach              TINYINT(1)    NOT NULL DEFAULT 0 COMMENT '是否突破阈值',
    unit                VARCHAR(32)   NULL COMMENT '单位 %/次/笔',
    warehouse_scope     JSON          NULL COMMENT '监控仓库范围',
    raw_data            JSON          NULL COMMENT '原始采集数据',
    recorded_at         DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '采集时间',
    INDEX idx_monitor_release (release_id),
    INDEX idx_monitor_time (recorded_at),
    INDEX idx_monitor_stage (canary_stage_id),
    CONSTRAINT fk_monitor_release FOREIGN KEY (release_id) REFERENCES release_requests(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='灰度发布期间业务监控指标';

-- -------------------------------------------------------------
-- 6. 回滚记录表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rollback_records (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    release_id          VARCHAR(64)   NOT NULL,
    trigger_type        VARCHAR(64)   NOT NULL COMMENT 'circuit_breaker/manual/monitor_alert/deploy_failed/drill',
    trigger_reason      TEXT          NOT NULL COMMENT '触发原因描述',
    trigger_metric      VARCHAR(128)  NULL COMMENT '触发的关键指标',
    trigger_value       DOUBLE        NULL COMMENT '触发值',
    target_version      VARCHAR(64)   NOT NULL COMMENT '回退目标版本',
    status              VARCHAR(32)   NOT NULL DEFAULT 'TRIGGERED' COMMENT 'TRIGGERED/RUNNING/COMPLETED/PARTIAL/FAILED',
    affected_warehouses JSON          NULL COMMENT '受影响仓库清单',
    affected_documents  JSON          NULL COMMENT '受影响单据汇总',
    gsp_impact_report   JSON          NULL COMMENT 'GSP合规影响评估',
    finance_impact_report JSON        NULL COMMENT '财务数据影响评估',
    rollback_script     MEDIUMTEXT    NULL COMMENT '回滚脚本/执行日志',
    started_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at         DATETIME      NULL,
    duration_seconds    DOUBLE        NULL,
    operator_id         VARCHAR(64)   NULL COMMENT '操作人',
    is_drill            TINYINT(1)    NOT NULL DEFAULT 0 COMMENT '是否为演练',
    drill_id            VARCHAR(64)   NULL COMMENT '关联演练ID',
    metadata            JSON          NULL,
    completed_at        DATETIME      NULL,
    INDEX idx_rollback_release (release_id),
    INDEX idx_rollback_trigger (trigger_type),
    INDEX idx_rollback_status (status),
    CONSTRAINT fk_rb_release FOREIGN KEY (release_id) REFERENCES release_requests(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='版本回滚记录与影响评估';

-- -------------------------------------------------------------
-- 7. 回滚演练记录表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS drill_records (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    name                VARCHAR(256)  NOT NULL COMMENT '演练名称',
    drill_type          VARCHAR(64)   NOT NULL DEFAULT 'monthly' COMMENT 'monthly/manual/on_demand',
    status              VARCHAR(32)   NOT NULL DEFAULT 'SCHEDULED' COMMENT 'SCHEDULED/IN_PROGRESS/PASSED/FAILED/TIMEOUT',
    scheduled_at        DATETIME      NOT NULL COMMENT '计划时间',
    started_at          DATETIME      NULL,
    finished_at         DATETIME      NULL,
    duration_seconds    DOUBLE        NULL,
    timeout_minutes     INT           NOT NULL DEFAULT 60,
    simulated_release_id VARCHAR(64)  NULL COMMENT '模拟的发布单号',
    scenario            JSON          NULL COMMENT '演练场景配置',
    results             JSON          NULL COMMENT '执行结果',
    passed              TINYINT(1)    NULL COMMENT '演练是否通过',
    findings            JSON          NULL COMMENT '演练发现的问题',
    created_by          VARCHAR(64)   NULL,
    metadata            JSON          NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_drill_date (scheduled_at),
    INDEX idx_drill_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='回滚演练记录';

-- -------------------------------------------------------------
-- 8. 通知日志表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS notification_logs (
    id                  VARCHAR(64)   NOT NULL PRIMARY KEY,
    channel             VARCHAR(32)   NOT NULL COMMENT 'wecom/dingtalk/email/sms',
    notification_type   VARCHAR(64)   NOT NULL COMMENT '通知类型',
    title               VARCHAR(512)  NOT NULL,
    content             MEDIUMTEXT    NULL,
    recipients          JSON          NULL,
    status              VARCHAR(32)   NOT NULL DEFAULT 'PENDING' COMMENT 'PENDING/SENT/FAILED',
    error_message       TEXT          NULL,
    related_id          VARCHAR(64)   NULL COMMENT '关联业务ID',
    related_type        VARCHAR(64)   NULL COMMENT 'release/rollback/drill',
    sent_at             DATETIME      NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_notif_channel (channel),
    INDEX idx_notif_time (created_at),
    INDEX idx_notif_rel (related_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='通知发送日志';

-- -------------------------------------------------------------
-- 9. 审计日志表
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    id                  BIGINT        NOT NULL AUTO_INCREMENT PRIMARY KEY,
    action              VARCHAR(128)  NOT NULL COMMENT '动作标识如 RELEASE_SUBMITTED',
    entity_type         VARCHAR(64)   NULL COMMENT '实体类型',
    entity_id           VARCHAR(64)   NULL COMMENT '实体ID',
    operator_id         VARCHAR(64)   NULL,
    operator_name       VARCHAR(128)  NULL,
    old_value           JSON          NULL,
    new_value           JSON          NULL,
    ip_address          VARCHAR(64)   NULL,
    user_agent          VARCHAR(256)  NULL,
    trace_id            VARCHAR(64)   NULL,
    remark              TEXT          NULL,
    created_at          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_audit_action (action),
    INDEX idx_audit_entity (entity_type, entity_id),
    INDEX idx_audit_time (created_at),
    INDEX idx_audit_user (operator_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='全链路审计日志';

-- ================================================================
-- 示例初始化数据 (Sample Data)
-- ================================================================

-- 示例: 模拟已完成的发布申请
INSERT IGNORE INTO release_requests
(id, title, release_type, target_version, source_version, change_summary,
 submitter_id, submitter_name, status,
 created_at, updated_at, completed_at)
VALUES
('REL20250601100000ABC1', 'ERP进销存模块V2.5.0常规迭代', 'regular',  'v2.5.0', 'v2.4.3',
 '优化批次效期FEFO策略，增加GSP单据电子签名校验',
 'U_DEV_001', '开发工程师小王', 'RELEASE_COMPLETED',
 '2025-06-01 10:00:00', '2025-06-01 18:30:00', '2025-06-01 18:30:00'),

('REL20250610140000DEF2', '冷链药品库存并发扣减问题Hotfix', 'hotfix', 'v2.5.1-hotfix1', 'v2.5.0',
 '修复冷藏库批次并发扣减导致库存负数问题',
 'U_DEV_002', '开发工程师小李', 'RELEASE_COMPLETED',
 '2025-06-10 14:00:00', '2025-06-10 16:00:00', '2025-06-10 16:00:00'),

('REL20250615090000GHI3', '财务总账对账接口升级', 'regular', 'v2.6.0', 'v2.5.1-hotfix1',
 '批次成本核算算法升级，总账接口切换为实时推送',
 'U_DEV_003', '开发工程师小张', 'ROLLBACK_COMPLETED',
 '2025-06-15 09:00:00', '2025-06-15 12:45:00', '2025-06-15 12:45:00');
