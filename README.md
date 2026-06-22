# 医药商业 ERP 进销存系统
## 版本发布与智能回滚自动化平台

> 面向医药商业企业的 **发布全流程闭环管控平台**，涵盖
> **发布前置校验 → 多级审批流转 → 仓库灰度发布+熔断回滚 → 演练复盘+合规审计**
> 四大核心维度

---

## ✨ 功能亮点

| 模块 | 核心能力 |
|------|---------|
| 🔍 **多维质量门禁** | 批次效期(FEFO/拦截)、进销存对账、GSP单据合规、财务对接4维8项校验，自动阻断放行 |
| 📋 **分级审批矩阵** | 常规迭代(4级串行) / 紧急Hotfix(2级并行+事后补签) 双通道动态路由 |
| 🚦 **灰度熔断引擎** | 常温→阴凉→冷藏/特药 三级放量，每5分钟监控7项指标，超限自动回滚 |
| 📊 **合规影响报告** | 回滚自动生成 GSP+财务 双维度结构化影响分析及CAPA整改建议 |
| 🎯 **常态化演练** | 4场景月度自动演练，SLA验证+问题发现闭环 |
| 📑 **运营周报** | PDF+Excel双格式，含发布成功率、回滚率、审批时长等5张趋势图 |
| 🔔 **三通道通知** | 企业微信/钉钉/邮件全覆盖，关键事件即时触达所有干系人 |
| 📜 **全链路审计** | 9张核心表+1条 audit_log，所有操作留痕可追溯 |

---

## 🗂️ 项目结构

```
d029/
├── config/                     # 配置模块
│   ├── settings.py             # 全局配置 (阈值/审批矩阵/仓库分级)
│   └── __init__.py
├── common/                     # 基础公共模块
│   ├── logger.py               # 多维度彩色日志 (app/error/release/audit)
│   ├── utils.py                # 工具函数与异常类
│   ├── db.py                   # 9张数据库表 ORM 映射
│   ├── notifier.py             # 企微/钉钉/邮件三通道通知 (含重试)
│   ├── api_client.py           # ERP/WMS/财务/GSP API客户端 (含重试)
│   └── __init__.py
├── modules/                    # 业务核心模块
│   ├── pre_check/              # 🎯 发布前置校验模块
│   │   ├── engine.py           # 校验总入口 (阻断放行判定)
│   │   ├── models.py           # 校验数据模型
│   │   ├── batch_expiry_check.py  # 批次效期 FEFO/近效期拦截
│   │   ├── inventory_check.py     # 进销存一致性/并发超卖检测
│   │   ├── gsp_check.py           # GSP首营/单据完整性/签名校验
│   │   └── finance_check.py       # 应收应付/批次成本核算校验
│   ├── approval/               # 📋 审批流转模块
│   │   ├── orchestrator.py     # 审批对外接口
│   │   ├── workflow.py         # 审批工作流引擎 (串行/并行/补签)
│   │   ├── approval_matrix.py  # 审批矩阵+发布通道识别
│   │   └── models.py           # 审批模型
│   ├── canary/                 # 🚦 灰度发布与熔断模块
│   │   ├── orchestrator.py     # 灰度编排器
│   │   ├── canary_strategy.py  # 3级仓库灰度策略
│   │   ├── business_monitor.py # 每5分钟 7项业务指标监控
│   │   ├── circuit_breaker.py  # 自动熔断+回滚+GSP/财务影响报告
│   │   └── models.py
│   └── audit/                  # 📊 演练/报表/审计模块
│       ├── orchestrator.py
│       ├── rollback_drill.py      # 4场景回滚演练 (自动调度)
│       ├── report_generator.py    # PDF+Excel周报 (5张可视化图表)
│       └── compliance_audit.py    # 12项 GSP/财务/IT 合规审计
├── pipeline/                   # 主流程编排层
│   ├── release_pipeline.py     # ⭐ 发布流水线总编排
│   └── scheduler.py            # APScheduler 定时任务 (周报/月度演练)
├── data/
│   └── schema.sql              # 9张核心表 DDL + 示例数据 (MySQL/PG兼容)
├── docs/
│   └── spec.md                 # 完整系统设计与实施文档 (8大章节)
├── logs/                       # 运行日志 (自动创建)
├── reports/                    # 输出报表 (自动创建)
├── main.py                     # ⭐ CLI 命令行入口 (13条子命令)
├── requirements.txt            # Python 依赖 (20个库)
├── .env.example                # 环境变量模板
├── run_demo.bat                # Windows 一键演示脚本
└── README.md                   # 本文档
```

---

## 🚀 快速开始

### 1️⃣ 环境要求

- **Python**: 3.9+
- **数据库**: MySQL 8.0+ 或 PostgreSQL 12+ 或直接使用 SQLite (零配置开箱体验)
- **操作系统**: Windows / Linux / macOS

### 2️⃣ 安装依赖

```bash
# 克隆或解压项目
cd e:\work\d029

# 创建虚拟环境 (推荐)
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux/macOS

# 安装依赖
pip install -r requirements.txt
```

### 3️⃣ 配置环境变量

```bash
# 复制模板，按实际情况修改 (可选：零配置直接使用 SQLite)
copy .env.example .env
notepad .env
```

> 💡 **极简模式**：不配置数据库默认使用 SQLite，零配置直接运行！

### 4️⃣ 初始化数据库

```bash
# 自动建表 (所有 ORM 表)
python -c "from common.db import init_db; init_db()"
```

或手动执行 `data/schema.sql` (含3条示例发布数据)。

### 5️⃣ 🎬 一键演示 (推荐首次使用)

```bash
# 快速模式：执行完整演示流水线
python main.py demo --fast
```

演示内容：
1. ✅ 提交新发布申请
2. ✅ 执行4维8项前置质量门禁校验
3. ✅ 启动4级审批流 + 全部通过 (业务→质管→财务→IT)
4. ✅ 3级仓库灰度发布与监控
5. ✅ 回滚演练 (库存账实不符场景)
6. ✅ 生成每周运营报表 (PDF + Excel)

---

## 📖 常用命令速查

### 🆕 发布申请类

```bash
# 提交一个常规迭代发布
python main.py submit ^
  --title "进销存系统V2.5.0常规迭代" ^
  --target v2.5.0 --source v2.4.3 ^
  --submitter-id U001 --submitter-name "王开发" ^
  --summary "优化FEFO效期策略、GSP签名、批次成本"

# 提交一个紧急Hotfix
python main.py submit ^
  --title "【紧急】冷链库存并发扣减BUG修复" ^
  --target v2.5.0-hotfix1 --source v2.5.0 ^
  --type hotfix --submitter-id U002 --submitter-name "李开发" ^
  --emergency-reason "线上冷链库库存负数，已造成3笔订单无法出库"
```

### 🔍 前置校验

```bash
# 对指定发布单执行所有前置校验
python main.py precheck --release-id REL20250101000000AAAA
```

### 📋 审批操作

```bash
# 启动审批流程 (自动识别发布类型)
python main.py approval start --release-id RELxxx

# 业务审批通过
python main.py approval approve --release-id RELxxx --stage business ^
  --user-id U_BIZ_001 --user-name "张经理" --comment "采购销售流程验证通过"

# 质管审批拒绝
python main.py approval reject --release-id RELxxx --stage qa ^
  --user-id U_QA_001 --user-name "李质管" --comment "首营企业资质还有2家未审核完"

# 查看审批状态
python main.py approval status --release-id RELxxx
```

### 🚀 发布流水线

```bash
# 执行完整发布流水线 (前置校验+审批启动+灰度发布)
python main.py run-pipeline --release-id RELxxx

# 快速模式: 灰度阶段不sleep等待，直接推进 (CLI验证/测试用)
python main.py run-pipeline --release-id RELxxx --fast

# 查看发布完整状态
python main.py status --release-id RELxxx
```

### 🔄 回滚操作

```bash
# 人工触发回滚 (需二次确认)
python main.py rollback --release-id RELxxx ^
  --reason "发布后发现首营审批逻辑异常" ^
  --user-id U_OPS_001 --user-name "运维王工"
```

### 📊 报表类

```bash
# 生成每周运营报表 (PDF+Excel, 含5张趋势图)
python main.py report weekly

# 指定周结束日期
python main.py report weekly --week-end 2025-06-22

# 生成90天合规审计报告 (GSP/财务/IT 12项控制点)
python main.py report compliance --days 90

# 列出演练场景
python main.py drill scenarios

# 执行指定演练场景
python main.py drill run --scenario SCEN_EXPIRY_BREACH --operator "QA-赵工"

# 调度下月月度演练
python main.py drill schedule-monthly
```

### ⏰ 定时调度 (常驻后台)

```bash
# 仅执行一次：周报+演练 然后退出
python main.py scheduler --once

# 启动常驻调度器
#   - 每周一 09:00 自动生成运营周报
#   - 每月1日 02:00 自动执行回滚演练
python main.py scheduler
```

---

## 📐 设计文档

详细的系统设计与实施方案，包括架构图、状态机、阈值矩阵、实施里程碑、风险应对等 **8大章节**，请查看：

👉 [docs/spec.md](file:///e:/work/d029/docs/spec.md)

---

## 🎛️ 关键配置说明 (.env)

| 配置项 | 默认值 | 说明 |
|-------|--------|------|
| `DB_TYPE` | sqlite | `sqlite` 零配置体验 / `mysql` / `postgresql` |
| `MONITOR_INTERVAL_SECONDS` | 300 | 灰度期间指标采集间隔 (5分钟) |
| `THRESHOLD_INVENTORY_DIFF_RATE` | 0.005 | WMS/ERP账实差异率阈值 (0.5%) |
| `THRESHOLD_EXPIRY_ERROR_RATE` | 0.001 | 效期错误率阈值 (0.1%) |
| `THRESHOLD_GSP_DOC_FAILURE_RATE` | 0.01 | GSP单据失败率阈值 (1%) |
| `CANARY_STAGE1_WAREHOUSES` | WH_NORMAL,WH_OTC | 灰度阶段1仓库 (低风险) |
| `CANARY_STAGE2_WAREHOUSES` | WH_COOL,WH_RX | 灰度阶段2仓库 (中风险) |
| `CANARY_STAGE3_WAREHOUSES` | WH_COLD,WH_SPECIAL | 灰度阶段3仓库 (高风险) |
| `CANARY_STAGE_DURATION_MINUTES` | 60 | 每个灰度阶段监控时长 (60分钟) |
| `WECOM_ENABLED` | true | 企业微信通知 |
| `EMAIL_ENABLED` | true | 邮件通知 |
| `REPORT_AUTOMATIC_WEEKLY` | true | 每周自动出报表 |
| `DRILL_MONTHLY_ENABLED` | true | 每月自动演练 |

完整配置项见 [.env.example](file:///e:/work/d029/.env.example)

---

## 🔔 通知事件清单

| 事件 | 企微 | 钉钉 | 邮件 |
|------|------|------|------|
| 发布申请已提交 | ✅ | ✅ | ✅ |
| 前置校验通过/失败 | ✅ | ✅ | ✅ |
| 审批任务待办/超时 | ✅ | ✅ | ✅ |
| 审批通过/拒绝 | ✅ | ✅ | ✅ |
| 灰度阶段已部署 | ✅ | ✅ |  |
| **⚠️ 熔断触发自动回滚** | ✅ | ✅ | ✅ |
| 每周运营报表 |  |  | ✅ |
| 月度演练完成 | ✅ |  | ✅ |

---

## 🧪 内置演练场景

| 场景ID | 名称 | 模拟异常 |
|--------|------|----------|
| `SCEN_EXPIRY_BREACH` | 近效期批次误出库 | 过期药品误出库3次 → 零容忍熔断 |
| `SCEN_INVENTORY_DIFF` | 库存账实严重不符 | 差异率 0.8% > 阈值0.5% |
| `SCEN_GSP_FAILURE` | GSP单据批量失败 | 单据失败率 1.5% > 1% |
| `SCEN_MULTI_METRIC` | 多指标联合异常 | ≥4项指标同时超标 |

---

## 📜 License

内部系统，请遵循企业信息安全规范使用。

---

## 🆘 技术支持

如遇问题：
1. 查看 `logs/` 目录下的日志文件 (`app.log`/`error.log`/`release.log`/`audit.log`)
2. 查阅完整设计文档 `docs/spec.md`
3. 检查 `.env` 配置项 (特别是数据库/API/Webhook地址)

---

*系统版本 v1.0.0 | 适用于医药商业 ERP 进销存发布全流程管控*
