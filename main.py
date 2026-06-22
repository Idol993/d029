"""
医药商业 ERP 进销存系统 - 版本发布与智能回滚自动化平台
命令行入口脚本 (CLI Interface)

使用示例:
  # 提交新的发布申请
  python main.py submit --title "常规迭代v2.5.0" --target v2.5.0 --source v2.4.3 \\
      --submitter-id U001 --submitter-name 小王

  # 执行发布流水线 (前置校验 + 审批启动 + 灰度发布)
  python main.py run-pipeline --release-id REL20250101000000AAAA

  # 仅执行前置校验
  python main.py precheck --release-id RELxxx

  # 审批操作
  python main.py approve --release-id RELxxx --stage business --user-id U002 --user-name 张经理

  # 启动定时任务调度器 (常驻后台: 每周报表 + 每月演练)
  python main.py scheduler

  # 生成每周运营报表
  python main.py report weekly

  # 生成合规审计报告
  python main.py report compliance --days 90

  # 执行回滚演练
  python main.py drill run --scenario SCEN_EXPIRY_BREACH

  # 查看发布状态
  python main.py status --release-id RELxxx

  # 触发人工回滚
  python main.py rollback --release-id RELxxx --reason "人工发现严重缺陷" --user-id U999 --user-name 运维
"""

import os
import sys
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

if sys.platform == "win32":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from config.settings import settings
from common.db import init_db
from common.utils import now, format_percent, format_duration
from common.logger import get_logger

logger = get_logger("cli")
console = Console()


def _print_dict_as_table(data: dict, title: str, key_label: str = "字段", value_label: str = "值"):
    table = Table(title=title, box=box.ROUNDED, show_header=True, header_style="bold magenta")
    table.add_column(key_label, style="bold cyan", width=30)
    table.add_column(value_label, style="white")
    for k, v in data.items():
        val = v
        if isinstance(v, dict):
            val = json.dumps(v, ensure_ascii=False, indent=2)[:200]
        elif isinstance(v, list):
            val = f"[列表 {len(v)} 项]"
        table.add_row(str(k), str(val))
    console.print(table)


# ================================================================
@click.group(help="医药商业ERP进销存系统 - 发布与智能回滚自动化平台")
@click.version_option(version=settings.APP_VERSION, prog_name="PharmaErpRelease")
def cli():
    init_db()


# ================================================================
@cli.command("submit", help="提交发布申请")
@click.option("--title", required=True, help="发布标题")
@click.option("--target", "target_version", required=True, help="目标版本号")
@click.option("--source", "source_version", required=True, help="当前/源版本号")
@click.option("--submitter-id", required=True, help="提交人ID")
@click.option("--submitter-name", required=True, help="提交人姓名")
@click.option("--type", "release_type", default="regular",
              type=click.Choice(["regular", "hotfix"]), help="发布类型")
@click.option("--summary", "change_summary", default="", help="变更摘要")
@click.option("--emergency-reason", default=None, help="紧急发布原因(Hotfix)")
def cmd_submit(title, target_version, source_version, submitter_id, submitter_name,
               release_type, change_summary, emergency_reason):
    from pipeline.release_pipeline import release_pipeline
    payload = {
        "title": title,
        "target_version": target_version,
        "source_version": source_version,
        "submitter_id": submitter_id,
        "submitter_name": submitter_name,
        "release_type": release_type,
        "change_summary": change_summary,
        "emergency_reason": emergency_reason,
    }
    result = release_pipeline.submit_release(payload)
    console.print(Panel.fit(
        f"[green]发布申请已提交![/green]\n\n"
        f"发布单号: [bold cyan]{result['release_id']}[/bold cyan]\n"
        f"当前状态: [yellow]{result['status']}[/yellow]",
        title="✅ 提交成功", border_style="green"
    ))
    return result


# ================================================================
@cli.command("run-pipeline", help="执行完整发布流水线")
@click.option("--release-id", required=True, help="发布单号")
@click.option("--wait-approval", is_flag=True, help="等待审批完成(异步场景下不推荐)")
@click.option("--fast", "fast_mode", is_flag=True, help="快速模式: 灰度阶段不做sleep等待，直接推进")
def cmd_run_pipeline(release_id, wait_approval, fast_mode):
    from pipeline.release_pipeline import release_pipeline
    mode_tag = " [yellow](快速模式)[/yellow]" if fast_mode else ""
    console.print(f"[bold blue]🚀 启动发布流水线: {release_id}{mode_tag}[/bold blue]")
    with console.status("[bold green]执行发布流水线...") as status:
        result = release_pipeline.run_pipeline(release_id, wait_approval=wait_approval, fast_mode=fast_mode)
    _print_pipeline_result(result)
    return result


def _print_pipeline_result(result: dict):
    console.print()
    table = Table(title="发布流水线执行结果", box=box.ROUNDED, show_header=True,
                  header_style="bold magenta")
    table.add_column("阶段", style="bold cyan", width=18)
    table.add_column("结果", width=16)
    table.add_column("详情", overflow="fold")
    for stage in result.get("stages", []):
        st = stage["result"]
        color = "green" if st in ("PASSED", "APPROVED", "WARNING") else "red" if st in ("FAILED", "REJECTED") else "yellow"
        det = stage.get("details", {})
        det_str = ", ".join(f"{k}={v}" for k, v in det.items())
        table.add_row(stage["stage"], f"[{color}]{st}[/{color}]", det_str)
    console.print(table)
    final_color = "green" if result["final_status"] in ("RELEASE_COMPLETED",) else (
        "red" if "FAIL" in result["final_status"] or "ROLLBACK" in result["final_status"] else "yellow")
    console.print(Panel.fit(
        f"最终状态: [bold {final_color}]{result['final_status']}[/bold {final_color}]\n"
        f"开始时间: {result.get('started_at', '-')}\n"
        f"结束时间: {result.get('finished_at', '-')}",
        title="流水线结论", border_style=final_color
    ))


# ================================================================
@cli.command("precheck", help="仅执行发布前置校验")
@click.option("--release-id", required=True)
def cmd_precheck(release_id):
    from modules.pre_check.engine import precheck_engine
    console.print(f"[bold blue]🔍 执行前置校验: {release_id}[/bold blue]")
    with console.status("[bold green]执行多维质量门禁校验..."):
        result = precheck_engine.run(release_id)
    data = result.to_dict()
    console.print(Panel.fit(
        f"总体结论: [bold]{data['overall_status']}[/bold]\n"
        f"通过率: [green]{data['passed_rate']}[/green] "
        f"({data['passed']}/{data['total_checks']} 通过)\n"
        f"失败: [red]{data['failed']}[/red] | "
        f"告警: [yellow]{data['warnings']}[/yellow] | "
        f"异常: [bold red]{data['errors']}[/bold red] | "
        f"跳过: {data['skipped']}\n"
        f"阻断发布: [red]是[/red]" if data['is_blocking'] else
        f"阻断发布: [green]否[/green]",
        title="前置校验结果",
        border_style="red" if data['is_blocking'] else "green"
    ))

    tbl = Table(title="校验项明细", box=box.ROUNDED, header_style="bold magenta")
    tbl.add_column("维度", width=20)
    tbl.add_column("校验项", overflow="fold")
    tbl.add_column("状态", width=12)
    tbl.add_column("严重级别", width=10)
    tbl.add_column("摘要", overflow="fold")
    for r in data['check_results']:
        color = ("green" if r['status'] == "PASSED"
                 else "yellow" if r['status'] == "WARNING"
                 else "bold red")
        tbl.add_row(
            r['category'], r['check_name'],
            f"[{color}]{r['status']}[/{color}]",
            r['severity'], r['result_summary'][:120],
        )
    console.print(tbl)
    return data


# ================================================================
@cli.group("approval", help="审批操作")
def approval_group():
    pass


@approval_group.command("start", help="启动审批流程")
@click.option("--release-id", required=True)
@click.option("--type", "explicit_type", default=None,
              type=click.Choice(["regular", "hotfix"]), help="强制指定发布类型")
def approval_start(release_id, explicit_type):
    from modules.approval.orchestrator import approval_orchestrator
    result = approval_orchestrator.start_approval(release_id, explicit_type=explicit_type)
    _print_approval_status(result)


@approval_group.command("approve", help="通过审批")
@click.option("--release-id", required=True)
@click.option("--stage", required=True, help="审批阶段: business/qa/finance/it")
@click.option("--user-id", required=True)
@click.option("--user-name", required=True)
@click.option("--comment", default="", help="审批意见")
def approval_approve(release_id, stage, user_id, user_name, comment):
    from modules.approval.orchestrator import approval_orchestrator
    try:
        result = approval_orchestrator.approve(release_id, stage, user_id, user_name, comment)
    except ValueError as e:
        console.print(f"[bold red]✘ 审批失败: {e}[/bold red]")
        return
    console.print(f"[green]✔ 审批通过: {stage} by {user_name}[/green]")
    _print_approval_status(result)


@approval_group.command("reject", help="拒绝审批")
@click.option("--release-id", required=True)
@click.option("--stage", required=True)
@click.option("--user-id", required=True)
@click.option("--user-name", required=True)
@click.option("--comment", required=True, help="拒绝理由")
def approval_reject(release_id, stage, user_id, user_name, comment):
    from modules.approval.orchestrator import approval_orchestrator
    result = approval_orchestrator.reject(release_id, stage, user_id, user_name, comment)
    console.print(f"[bold red]✘ 审批拒绝: {stage} by {user_name} - {comment}[/bold red]")
    _print_approval_status(result)


@approval_group.command("status", help="查看审批状态")
@click.option("--release-id", required=True)
def approval_status(release_id):
    from modules.approval.orchestrator import approval_orchestrator
    result = approval_orchestrator.get_status(release_id)
    _print_approval_status(result)


def _print_approval_status(result: dict):
    console.print(Panel.fit(
        f"审批流程类型: [bold]{result['approval_type']}[/bold]\n"
        f"总体状态: [bold yellow]{result['overall_status']}[/bold yellow]\n"
        f"进度: [green]{result['approved_count']}[/green] / {result['total_stages']} 通过\n"
        f"平均审批时长: {result.get('average_approval_hours', 0)} 小时",
        title="审批流程状态", border_style="cyan"
    ))
    tbl = Table(title="审批节点明细", box=box.ROUNDED, header_style="bold magenta")
    tbl.add_column("#", width=4)
    tbl.add_column("阶段", width=16)
    tbl.add_column("角色", width=18)
    tbl.add_column("审批人", width=14)
    tbl.add_column("状态", width=14)
    tbl.add_column("审批时间", overflow="fold")
    for s in result['stages']:
        color = ("green" if s['status'] in ("APPROVED", "POST_APPROVED")
                 else "red" if s['status'] == "REJECTED"
                 else "yellow" if s['status'] in ("ASSIGNED", "IN_PROGRESS") else "white")
        tbl.add_row(
            str(s['stage_order'] + 1), s['stage_name'],
            s['role'], s.get('approver') or "-",
            f"[{color}]{s['status']}[/{color}]",
            s.get('approved_at') or s.get('assigned_at') or "-"
        )
    console.print(tbl)


# ================================================================
@cli.command("rollback", help="触发人工回滚")
@click.option("--release-id", required=True)
@click.option("--reason", required=True, help="回滚原因")
@click.option("--user-id", required=True)
@click.option("--user-name", required=True)
def cmd_rollback(release_id, reason, user_id, user_name):
    from pipeline.release_pipeline import release_pipeline
    console.print(f"[bold red]⚠️ 触发人工回滚: {release_id}[/bold red]")
    if not click.confirm(f"确认为发布单 {release_id} 执行回滚操作?"):
        console.print("[yellow]已取消[/yellow]")
        return
    with console.status("[bold red]执行回滚..."):
        report = release_pipeline.manual_rollback(release_id, reason, user_id, user_name)
    console.print(Panel.fit(
        f"回滚单号: [cyan]{report['rollback_id']}[/cyan]\n"
        f"目标版本: {report['target_version']}\n"
        f"耗时: {format_duration(report['rollback_duration_seconds'])}\n"
        f"受影响仓库: {len(report['affected_warehouses'])} 个\n"
        f"GSP复核: {'需要' if report['gsp_impact'].get('qa_review_required') else '不需要'}\n"
        f"财务复核: {'需要' if report['finance_impact'].get('finance_review_required') else '不需要'}",
        title="✅ 回滚完成", border_style="green"
    ))
    return report


# ================================================================
@cli.command("status", help="查看发布单完整状态")
@click.option("--release-id", required=True)
def cmd_status(release_id):
    from pipeline.release_pipeline import release_pipeline
    st = release_pipeline.get_release_status(release_id)
    summary = {
        "发布单号": st['release_id'],
        "标题": st['title'],
        "类型": st['release_type'],
        "状态": st['status'],
        "版本变更": f"{st['source_version']} → {st['target_version']}",
        "提交人": st['submitter'],
        "前置校验": f"{st.get('precheck_passed', 0)}/{st.get('precheck_total', 0)} ({st.get('precheck_overall', '')})",
        "创建时间": st['created_at'] or "-",
        "完成时间": st['completed_at'] or "-",
    }
    _print_dict_as_table(summary, f"发布单状态: {release_id}")
    canary = st.get('canary', {})
    if canary.get('stages'):
        t = Table(title="灰度发布进度", box=box.ROUNDED, header_style="bold magenta")
        t.add_column("阶段", width=6)
        t.add_column("仓库范围")
        t.add_column("状态", width=20)
        for s in canary['stages']:
            whs = ", ".join(s.get('warehouses', []))
            t.add_row(str(s['index'] + 1), whs, s['status'])
        console.print(t)


# ================================================================
@cli.command("scheduler", help="启动定时任务调度器 (常驻后台)")
@click.option("--once", is_flag=True, help="仅触发一次所有任务后退出")
def cmd_scheduler(once):
    from pipeline.scheduler import task_scheduler
    if once:
        logger.info("执行一次全部定时任务...")
        import importlib
        from modules.audit.orchestrator import audit_orchestrator
        console.print("[yellow]生成每周运营报表...[/yellow]")
        r1 = audit_orchestrator.generate_weekly_operation_report()
        console.print(f"  ✔ 周报: {r1.get('output_files', {})}")
        console.print("[yellow]执行月度回滚演练...[/yellow]")
        r2 = audit_orchestrator.run_drill(operator="cli-scheduler")
        console.print(f"  ✔ 演练: {r2['drill_id']} -> {r2['status']}")
        console.print("[green]所有一次性任务完成[/green]")
        return
    console.print(f"[bold blue]⏰ 启动定时任务调度器[/bold blue]")
    console.print("  - 每周报表: 自动生成")
    console.print("  - 月度演练: 自动调度")
    console.print("按 Ctrl+C 退出")
    task_scheduler.start()
    try:
        import time
        while True:
            time.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        console.print("\n[yellow]正在关闭调度器...[/yellow]")
        task_scheduler.shutdown()
        console.print("[green]调度器已停止[/green]")


# ================================================================
@cli.group("report", help="报表生成")
def report_group():
    pass


@report_group.command("weekly", help="生成每周运营报表")
@click.option("--week-end", default=None, help="周结束日期 YYYY-MM-DD (默认今天)")
def report_weekly(week_end):
    from modules.audit.orchestrator import audit_orchestrator
    from datetime import datetime as _dt
    dt = _dt.strptime(week_end, "%Y-%m-%d") if week_end else None
    console.print(f"[yellow]📊 生成每周运营报表...[/yellow]")
    result = audit_orchestrator.generate_weekly_operation_report(dt)
    files = result.get("output_files", {})
    stats = result['statistics']
    console.print(Panel.fit(
        f"周期: {result['period_start'][:10]} ~ {result['period_end'][:10]}\n"
        f"发布总数: {stats['total_releases']} | 成功率: {format_percent(stats['success_rate'], 2)}\n"
        f"回滚: {stats['rollback_count']}次 | 演练: {stats['drills_passed']}/{stats['drills_total']}通过\n"
        f"平均审批: {stats['avg_approval_hours']:.2f}小时",
        title="周报核心指标", border_style="cyan"
    ))
    for fmt, path in files.items():
        console.print(f"  [green]✔[/green] {fmt.upper()}: {path}")


@report_group.command("compliance", help="生成合规审计报告")
@click.option("--days", default=90, type=int, help="统计周期天数")
def report_compliance(days):
    from modules.audit.orchestrator import audit_orchestrator
    console.print(f"[yellow]📋 生成{days}天合规审计报告...[/yellow]")
    report = audit_orchestrator.generate_compliance_audit(days)
    summary = report['summary']
    console.print(Panel.fit(
        f"周期: {report['period_start'][:10]} ~ {report['period_end'][:10]}\n"
        f"总控制点: {summary['total_controls']} | "
        f"完全符合: [green]{summary['fully_compliant']}[/green] | "
        f"部分符合: [yellow]{summary['partially_compliant']}[/yellow] | "
        f"不符合: [red]{summary['non_compliant']}[/red]\n"
        f"整体合规率: [bold]{format_percent(summary['overall_compliance_rate'])}[/bold]\n"
        f"合规等级: [bold magenta]{summary['grade']}[/bold magenta]",
        title=f"合规审计报告 (最近{days}天)",
        border_style="green" if summary['overall_compliance_rate'] >= 0.9 else "red"
    ))
    tbl = Table(title="控制点明细", box=box.ROUNDED, header_style="bold magenta")
    tbl.add_column("ID", width=8)
    tbl.add_column("名称", width=24)
    tbl.add_column("合规", width=8, justify="center")
    tbl.add_column("通过率", width=12, justify="right")
    tbl.add_column("证据", overflow="fold")
    for c in report['compliance_results']:
        c_color = "green" if c['compliant'] else "red"
        tbl.add_row(
            c['id'], c['name'],
            f"[{c_color}]{'✔' if c['compliant'] else '✘'}[/{c_color}]",
            format_percent(c['pass_rate']), c['evidence'][:120],
        )
    console.print(tbl)
    if report['audit_findings']:
        ft = Table(title="审计发现/整改建议", box=box.ROUNDED, header_style="bold magenta")
        ft.add_column("级别", width=8)
        ft.add_column("ID")
        ft.add_column("控制项", width=20)
        ft.add_column("整改建议", overflow="fold")
        for f in report['audit_findings']:
            lvl_color = "bold red" if f['level'] == "HIGH" else ("yellow" if f['level'] == "MEDIUM" else "cyan")
            ft.add_row(
                f"[{lvl_color}]{f['level']}[/{lvl_color}]",
                f['control_id'], f['control_name'], f['recommendation'][:150],
            )
        console.print(ft)
    return report


# ================================================================
@cli.group("drill", help="回滚演练")
def drill_group():
    pass


@drill_group.command("scenarios", help="列出可用演练场景")
def drill_scenarios():
    from modules.audit.orchestrator import audit_orchestrator
    scenarios = audit_orchestrator.list_drill_scenarios()
    tbl = Table(title="回滚演练场景", box=box.ROUNDED, header_style="bold magenta")
    tbl.add_column("场景ID", width=24, style="bold cyan")
    tbl.add_column("名称")
    tbl.add_column("触发指标", width=20)
    tbl.add_column("描述", overflow="fold")
    for s in scenarios:
        tbl.add_row(s['id'], s['name'], s['trigger_metric'], s['description'])
    console.print(tbl)


@drill_group.command("run", help="执行回滚演练")
@click.option("--scenario", "scenario_id", default=None, help="场景ID (默认随机)")
@click.option("--operator", default="cli-user", help="操作人")
@click.option("--drill-id", default=None, help="已有演练计划ID")
def drill_run(scenario_id, operator, drill_id):
    from modules.audit.orchestrator import audit_orchestrator
    console.print(f"[bold blue]启动回滚演练[/bold blue]")
    with console.status("[bold yellow]执行演练流程..."):
        result = audit_orchestrator.run_drill(scenario_id=scenario_id, operator=operator, drill_id=drill_id)
    status_color = "green" if result['status'] == "PASSED" else "red"
    console.print(Panel.fit(
        f"演练ID: [cyan]{result['drill_id']}[/cyan]\n"
        f"场景: {result['scenario']['id']} - {result['scenario']['name']}\n"
        f"结论: [bold {status_color}]{result['status']}[/bold {status_color}]\n"
        f"耗时: {format_duration(result['duration_seconds'])}\n"
        f"模拟发布: {result['simulated_release_id']}\n"
        f"发现问题: [bold red]{len(result['findings'])}[/bold red] 项",
        title=f"演练结果: {result['status']}",
        border_style=status_color
    ))
    if result['findings']:
        tbl = Table(title="演练发现问题", box=box.ROUNDED, header_style="bold magenta")
        tbl.add_column("级别", width=8)
        tbl.add_column("问题", width=30)
        tbl.add_column("详情", overflow="fold")
        for f in result['findings']:
            c = "bold red" if f['level'] == "CRITICAL" else ("yellow" if f['level'] in ("HIGH", "MEDIUM") else "cyan")
            tbl.add_row(
                f"[{c}]{f['level']}[/{c}]",
                f['item'], f.get('detail', '')[:150],
            )
        console.print(tbl)

    rb = result.get("rollback_report")
    if rb:
        console.print()
        console.print(Panel.fit(
            f"回滚单号: [cyan]{rb.get('rollback_id', '-')}[/cyan]\n"
            f"触发类型: {rb.get('trigger_type', '-')}\n"
            f"触发指标: {rb.get('trigger_metric', '-')} = {rb.get('trigger_value', '-')}\n"
            f"目标版本: [bold]{rb.get('target_version', '-')}[/bold]\n"
            f"回滚耗时: {format_duration(rb.get('rollback_duration_seconds', 0))}",
            title="回滚报告",
            border_style="yellow"
        ))

        wh_list = rb.get("affected_warehouses", [])
        if wh_list:
            wt = Table(title="受影响仓库", box=box.ROUNDED, header_style="bold cyan")
            wt.add_column("仓库ID", width=16)
            wt.add_column("仓库名称", width=20)
            wt.add_column("状态", width=12)
            wt.add_column("影响", overflow="fold")
            for w in wh_list:
                wt.add_row(
                    str(w.get("warehouse_id", "-")),
                    str(w.get("warehouse_name", "-")),
                    str(w.get("status", "-")),
                    str(w.get("impact", ""))[:120],
                )
            console.print(wt)

        gsp = rb.get("gsp_impact", {})
        if gsp:
            console.print(Panel.fit(
                f"首营审核影响: {gsp.get('first_review_impact', '-')}\n"
                f"效期管理影响: {gsp.get('expiry_impact', '-')}\n"
                f"出入库复核影响: {gsp.get('document_impact', '-')}\n"
                f"质量追溯影响: {gsp.get('traceability_impact', '-')}\n"
                f"GSP合规风险: [bold red]{gsp.get('compliance_risk', '-')}[/bold red]",
                title="GSP影响分析",
                border_style="red"
            ))

        fin = rb.get("finance_impact", {})
        if fin:
            console.print(Panel.fit(
                f"批次成本影响: {fin.get('batch_cost_impact', '-')}\n"
                f"应收应付影响: {fin.get('ar_ap_impact', '-')}\n"
                f"凭证推送影响: {fin.get('voucher_impact', '-')}\n"
                f"财务风险: [bold red]{fin.get('finance_risk', '-')}[/bold red]",
                title="财务影响分析",
                border_style="yellow"
            ))

        steps = rb.get("corrective_actions") or rb.get("rollback_steps", [])
        if steps:
            st = Table(title="回滚步骤明细", box=box.ROUNDED, header_style="bold green")
            st.add_column("序号", width=6, justify="right")
            st.add_column("操作", width=40)
            st.add_column("状态", width=10, justify="center")
            for i, s in enumerate(steps, 1):
                if isinstance(s, dict):
                    st.add_row(str(i), str(s.get("action", s.get("description", "-"))),
                               str(s.get("status", "-")))
                else:
                    st.add_row(str(i), str(s), "-")
            console.print(st)

    return result


@drill_group.command("schedule-monthly", help="调度下月月度演练")
def drill_schedule():
    from modules.audit.orchestrator import audit_orchestrator
    drill_id = audit_orchestrator.schedule_monthly_drill()
    if drill_id:
        console.print(f"[green]✔ 月度演练已调度: {drill_id}[/green]")
    else:
        console.print("[yellow]月度演练未启用[/yellow]")


# ================================================================
@cli.command("demo", help="运行完整演示流程 (提交→校验→审批→灰度→报表)")
@click.option("--fast", is_flag=True, help="快速模式: 不做sleep等待")
def cmd_demo(fast):
    console.rule("[bold magenta]医药ERP发布回滚平台 - 完整流程演示[/bold magenta]")
    console.print()
    from pipeline.release_pipeline import release_pipeline
    from modules.audit.orchestrator import audit_orchestrator
    from modules.approval.orchestrator import approval_orchestrator

    # 1. 提交发布
    console.print("[bold blue][1/6] 提交发布申请[/bold blue]")
    payload = {
        "title": "【演示】医药进销存系统v2.5.0 批次效期优化",
        "target_version": "v2.5.0",
        "source_version": "v2.4.3",
        "submitter_id": "U_DEMO_001",
        "submitter_name": "演示用户-王开发",
        "release_type": "regular",
        "change_summary": "优化FEFO策略、GSP单据签名、财务批次成本算法，修复5个bug",
    }
    submit_result = release_pipeline.submit_release(payload)
    release_id = submit_result['release_id']
    console.print(f"  [green]✔ 发布单号: {release_id}[/green]")
    console.print()

    # 2. 前置校验
    console.print("[bold blue][2/6] 执行发布前置校验 (4维度)[/bold blue]")
    precheck = cmd_precheck.callback(release_id)
    console.print()

    # 3. 启动审批流程
    console.print("[bold blue][3/6] 启动分级审批流程 (4级串行)[/bold blue]")
    approval_orchestrator.start_approval(release_id)
    approval_approve.callback(release_id, "business", "U_BIZ", "张经理", "同意发布，采购销售流程测试通过")
    approval_approve.callback(release_id, "qa", "U_QA", "李质管", "GSP合规性达标，同意")
    approval_approve.callback(release_id, "finance", "U_FIN", "赵财务", "批次成本核对无误，同意")
    approval_approve.callback(release_id, "it", "U_IT", "周运维", "架构评估通过，网络安全合规")
    console.print()
    approval_status.callback(release_id)
    console.print()

    # 4. 灰度发布 (简化执行 不sleep)
    console.print("[bold blue][4/6] 仓库灰度发布 & 实时监控 & 自动熔断[/bold blue]")
    if fast:
        console.print("  [yellow](快速模式 灰度流程将在无等待模式下执行)[/yellow]")
    console.print(f"  灰度阶段: 常温库/OTC → 阴凉库/处方药 → 冷藏库/特殊药品")
    console.print(f"  监控频率: 每 5 分钟拉取 7 项核心指标")
    console.print(f"  熔断阈值: 零容忍指标超限 或 ≥3项指标超标 → 自动回滚")
    try:
        pipeline = release_pipeline.run_pipeline(release_id)
        _print_pipeline_result(pipeline)
    except Exception as e:
        logger.warning(f"灰度执行演示异常(非核心逻辑): {e}")
    console.print()

    # 5. 执行回滚演练
    console.print("[bold blue][5/6] 回滚演练 (4种场景)[/bold blue]")
    drill_result = audit_orchestrator.run_drill(
        scenario_id="SCEN_INVENTORY_DIFF", operator="demo-cli"
    )
    console.print(f"  演练场景: {drill_result['scenario']['name']}")
    console.print(f"  演练结果: [{'green' if drill_result['status'] == 'PASSED' else 'red'}]"
                  f"{drill_result['status']}[/{'green' if drill_result['status'] == 'PASSED' else 'red'}]")
    console.print(f"  发现问题: {len(drill_result['findings'])} 项")
    console.print()

    # 6. 生成周报
    console.print("[bold blue][6/6] 生成每周运营报表 (PDF + Excel)[/bold blue]")
    try:
        report = audit_orchestrator.generate_weekly_operation_report()
        for fmt, path in report.get('output_files', {}).items():
            console.print(f"  [green]✔ {fmt.upper()} 报表: {path}[/green]")
    except Exception as e:
        logger.warning(f"报表生成演示异常(不影响主流程): {e}")

    console.print()
    console.rule("[bold green]✅ 演示流程执行完毕[/bold green]")
    console.print(f"\n核心演示发布单号: [bold cyan]{release_id}[/bold cyan]")
    console.print(f"请使用以下命令查看详情:")
    console.print(f"  python main.py status --release-id {release_id}")
    console.print(f"  python main.py precheck --release-id {release_id}")
    return {"release_id": release_id}


# ================================================================
def main():
    try:
        cli()
    except Exception as e:
        logger.exception(f"CLI执行异常: {e}")
        console.print(f"[bold red]执行错误: {e}[/bold red]")
        import traceback
        if settings.APP_ENV != "production":
            traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
