from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
from pathlib import Path
import io
import random

import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, PageBreak,
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT

from common.logger import get_logger
from common.db import (
    get_db_session, ReleaseRequest, ApprovalRecord, MonitorRecord,
    RollbackRecord, PreCheckRecord, DrillRecord,
)
from common.utils import now, format_duration, format_percent, safe_div
from config.settings import settings

logger = get_logger("audit.report")

plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False


class ReportGenerator:
    def __init__(self):
        self.cfg = settings.report
        self.cfg.output_dir.mkdir(parents=True, exist_ok=True)

    def generate_weekly_report(self, week_end_date: Optional[datetime] = None) -> Dict[str, Any]:
        week_end = week_end_date or now()
        week_start = week_end - timedelta(days=6)
        week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
        week_end = week_end.replace(hour=23, minute=59, second=59, microsecond=999999)

        logger.info(f"生成周报: {week_start.date()} ~ {week_end.date()}")

        data = self._collect_weekly_data(week_start, week_end)
        stats = self._calculate_statistics(data)

        date_tag = week_start.strftime("%Y%m%d") + "_" + week_end.strftime("%Y%m%d")
        base_name = f"发布运营周报_{date_tag}"
        output_files: Dict[str, str] = {}

        if "excel" in self.cfg.formats:
            excel_path = self.cfg.output_dir / f"{base_name}.xlsx"
            self._generate_excel_report(excel_path, week_start, week_end, data, stats)
            output_files["excel"] = str(excel_path)

        if "pdf" in self.cfg.formats:
            pdf_path = self.cfg.output_dir / f"{base_name}.pdf"
            chart_paths = self._generate_charts(stats, date_tag)
            self._generate_pdf_report(pdf_path, week_start, week_end, data, stats, chart_paths)
            output_files["pdf"] = str(pdf_path)

        logger.info(f"周报生成完成: {list(output_files.keys())}")

        return {
            "period_start": week_start.isoformat(),
            "period_end": week_end.isoformat(),
            "statistics": stats,
            "output_files": output_files,
        }

    def _collect_weekly_data(self, start: datetime, end: datetime) -> Dict[str, Any]:
        with get_db_session() as db:
            releases = (
                db.query(ReleaseRequest)
                .filter(ReleaseRequest.created_at >= start, ReleaseRequest.created_at <= end)
                .all()
            )
            rollbacks = (
                db.query(RollbackRecord)
                .filter(RollbackRecord.started_at >= start, RollbackRecord.started_at <= end)
                .filter(RollbackRecord.is_drill == False)
                .all()
            )
            approvals = (
                db.query(ApprovalRecord)
                .filter(ApprovalRecord.created_at >= start, ApprovalRecord.created_at <= end)
                .all()
            )
            drills = (
                db.query(DrillRecord)
                .filter(DrillRecord.created_at >= start, DrillRecord.created_at <= end)
                .all()
            )
            prechecks = (
                db.query(PreCheckRecord)
                .filter(PreCheckRecord.created_at >= start, PreCheckRecord.created_at <= end)
                .all()
            )

        return {
            "releases": releases,
            "rollbacks": rollbacks,
            "approvals": approvals,
            "drills": drills,
            "prechecks": prechecks,
        }

    def _calculate_statistics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        releases = data["releases"]
        rollbacks = data["rollbacks"]
        approvals = data["approvals"]
        drills = data["drills"]
        prechecks = data["prechecks"]

        total = len(releases)
        regular = [r for r in releases if r.release_type == "regular"]
        hotfix = [r for r in releases if r.release_type == "hotfix"]
        completed = [r for r in releases if r.status in ("RELEASE_COMPLETED", "FULL_RELEASE")]
        failed_or_rollback = [r for r in releases if r.status in ("ROLLBACK_COMPLETED", "RELEASE_ABORTED", "PRE_CHECK_FAILED", "APPROVAL_REJECTED")]

        approval_durations = []
        approval_by_release: Dict[str, List] = {}
        for a in approvals:
            approval_by_release.setdefault(a.release_id, []).append(a)
        for rel_id, recs in approval_by_release.items():
            approved = [r for r in recs if r.approved_at and r.assigned_at]
            if approved:
                min_t = min(r.assigned_at for r in approved if r.assigned_at)
                max_t = max(r.approved_at for r in approved if r.approved_at)
                approval_durations.append((max_t - min_t).total_seconds() / 3600)

        precheck_pass_rates = []
        for pc in prechecks:
            if pc.status == "PASSED":
                precheck_pass_rates.append(1.0)
            elif pc.status == "FAILED":
                precheck_pass_rates.append(0.0)

        rollback_durations = []
        for rb in rollbacks:
            if rb.duration_seconds:
                rollback_durations.append(rb.duration_seconds)

        trigger_distribution: Dict[str, int] = {}
        for rb in rollbacks:
            trigger_distribution[rb.trigger_type] = trigger_distribution.get(rb.trigger_type, 0) + 1

        drill_passed = sum(1 for d in drills if d.passed)

        release_daily: Dict[str, int] = {}
        for r in releases:
            d = r.created_at.strftime("%m-%d")
            release_daily[d] = release_daily.get(d, 0) + 1

        return {
            "total_releases": total,
            "regular_releases": len(regular),
            "hotfix_releases": len(hotfix),
            "completed_releases": len(completed),
            "failed_releases": len(failed_or_rollback),
            "success_rate": safe_div(len(completed), total, 1.0),
            "rollback_count": len(rollbacks),
            "rollback_rate": safe_div(len(rollbacks), total, 0.0),
            "avg_approval_hours": float(np.mean(approval_durations)) if approval_durations else 0.0,
            "median_approval_hours": float(np.median(approval_durations)) if approval_durations else 0.0,
            "max_approval_hours": float(np.max(approval_durations)) if approval_durations else 0.0,
            "min_approval_hours": float(np.min(approval_durations)) if approval_durations else 0.0,
            "precheck_pass_rate": float(np.mean(precheck_pass_rates)) if precheck_pass_rates else 1.0,
            "avg_rollback_seconds": float(np.mean(rollback_durations)) if rollback_durations else 0.0,
            "max_rollback_seconds": float(np.max(rollback_durations)) if rollback_durations else 0.0,
            "rollback_trigger_distribution": trigger_distribution,
            "drills_total": len(drills),
            "drills_passed": drill_passed,
            "drills_pass_rate": safe_div(drill_passed, len(drills), 1.0),
            "daily_release_counts": release_daily,
            "approval_records_total": len(approvals),
            "approval_avg_per_release": safe_div(len(approvals), total, 0.0),
        }

    def _generate_charts(self, stats: Dict[str, Any], date_tag: str) -> Dict[str, str]:
        chart_dir = self.cfg.output_dir / "charts"
        chart_dir.mkdir(parents=True, exist_ok=True)
        paths = {}

        fig, ax = plt.subplots(figsize=(8, 5))
        categories = ["常规", "热修复", "完成", "回滚/失败"]
        values = [stats["regular_releases"], stats["hotfix_releases"],
                  stats["completed_releases"], stats["failed_releases"]]
        bar_colors = ["#409eff", "#e6a23c", "#67c23a", "#f56c6c"]
        bars = ax.bar(categories, values, color=bar_colors, edgecolor="white")
        for b, v in zip(bars, values):
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.1,
                    str(v), ha="center", va="bottom", fontsize=12, fontweight="bold")
        ax.set_title("发布数量分布", fontsize=14, fontweight="bold")
        ax.set_ylabel("发布次数")
        ax.grid(axis="y", alpha=0.3)
        plt.tight_layout()
        p = chart_dir / f"release_dist_{date_tag}.png"
        fig.savefig(p, dpi=150, bbox_inches="tight")
        plt.close(fig)
        paths["distribution"] = str(p)

        fig, ax = plt.subplots(figsize=(8, 5))
        labels = "成功发布", "回滚/失败", "审批中/其他"
        sizes = [stats["completed_releases"], stats["failed_releases"],
                 max(0, stats["total_releases"] - stats["completed_releases"] - stats["failed_releases"])]
        colors_pie = ["#67c23a", "#f56c6c", "#909399"]
        explode = (0.05, 0.08, 0.0)
        if sum(sizes) > 0:
            wedges, texts, autotexts = ax.pie(sizes, explode=explode, labels=labels,
                                               colors=colors_pie, autopct="%1.1f%%",
                                               startangle=90, textprops={"fontsize": 11})
            for t in autotexts:
                t.set_color("white")
                t.set_fontweight("bold")
        ax.set_title("发布结果占比", fontsize=14, fontweight="bold")
        plt.tight_layout()
        p = chart_dir / f"success_pie_{date_tag}.png"
        fig.savefig(p, dpi=150, bbox_inches="tight")
        plt.close(fig)
        paths["pie"] = str(p)

        daily = stats["daily_release_counts"]
        if daily:
            fig, ax = plt.subplots(figsize=(9, 5))
            sorted_days = sorted(daily.keys())
            values = [daily[d] for d in sorted_days]
            ax.plot(sorted_days, values, marker="o", linewidth=2, color="#409eff",
                    markerfacecolor="#ffffff", markeredgewidth=2, markersize=8)
            ax.fill_between(range(len(sorted_days)), values, alpha=0.15, color="#409eff")
            ax.set_xticks(range(len(sorted_days)))
            ax.set_xticklabels(sorted_days, rotation=45)
            for i, v in enumerate(values):
                ax.text(i, v + 0.1, str(v), ha="center", fontsize=10)
            ax.set_title("每日发布趋势", fontsize=14, fontweight="bold")
            ax.set_ylabel("发布次数")
            ax.grid(alpha=0.3)
            plt.tight_layout()
            p = chart_dir / f"daily_trend_{date_tag}.png"
            fig.savefig(p, dpi=150, bbox_inches="tight")
            plt.close(fig)
            paths["trend"] = str(p)

        if stats["rollback_trigger_distribution"]:
            fig, ax = plt.subplots(figsize=(7, 5))
            items = sorted(stats["rollback_trigger_distribution"].items(), key=lambda x: -x[1])
            trigger_map = {
                "circuit_breaker": "自动熔断",
                "manual": "人工回滚",
                "monitor_alert": "监控告警",
                "deploy_failed": "部署失败",
                "drill": "演练触发",
            }
            labels = [trigger_map.get(k, k) for k, _ in items]
            values = [v for _, v in items]
            bars = ax.barh(labels, values, color=["#f56c6c", "#e6a23c", "#f56c6c", "#909399", "#67c23a"][:len(values)])
            for b, v in zip(bars, values):
                ax.text(b.get_width() + 0.05, b.get_y() + b.get_height() / 2,
                        str(v), va="center")
            ax.set_title("回滚触发原因分布", fontsize=14, fontweight="bold")
            ax.set_xlabel("次数")
            plt.tight_layout()
            p = chart_dir / f"rollback_trigger_{date_tag}.png"
            fig.savefig(p, dpi=150, bbox_inches="tight")
            plt.close(fig)
            paths["rollback_trigger"] = str(p)

        return paths

    def _generate_excel_report(self, path: Path, start: datetime, end: datetime,
                               data: Dict, stats: Dict):
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            summary_df = pd.DataFrame([
                {"指标": "统计周期", "数值": f"{start.date()} ~ {end.date()}"},
                {"指标": "发布申请总数", "数值": stats["total_releases"]},
                {"指标": "常规迭代发布", "数值": stats["regular_releases"]},
                {"指标": "紧急热修复发布", "数值": stats["hotfix_releases"]},
                {"指标": "成功发布数", "数值": stats["completed_releases"]},
                {"指标": "发布失败/中止数", "数值": stats["failed_releases"]},
                {"指标": "发布成功率", "数值": format_percent(stats["success_rate"], 2)},
                {"指标": "回滚次数", "数值": stats["rollback_count"]},
                {"指标": "回滚率", "数值": format_percent(stats["rollback_rate"], 2)},
                {"指标": "平均审批时长", "数值": f"{stats['avg_approval_hours']:.2f} 小时"},
                {"指标": "中位审批时长", "数值": f"{stats['median_approval_hours']:.2f} 小时"},
                {"指标": "前置校验通过率", "数值": format_percent(stats["precheck_pass_rate"], 2)},
                {"指标": "平均回滚耗时", "数值": format_duration(stats["avg_rollback_seconds"])},
                {"指标": "最大回滚耗时", "数值": format_duration(stats["max_rollback_seconds"])},
                {"指标": "回滚演练次数", "数值": stats["drills_total"]},
                {"指标": "演练通过率", "数值": format_percent(stats["drills_pass_rate"], 2)},
            ])
            summary_df.to_excel(writer, sheet_name="汇总指标", index=False)

            trigger_df = pd.DataFrame([
                {"触发原因": k, "次数": v, "占比": format_percent(v / max(1, stats["rollback_count"]), 2)}
                for k, v in stats["rollback_trigger_distribution"].items()
            ]) if stats["rollback_trigger_distribution"] else pd.DataFrame(columns=["触发原因", "次数", "占比"])
            trigger_df.to_excel(writer, sheet_name="回滚触发分布", index=False)

            rel_rows = []
            for r in data["releases"]:
                rel_rows.append({
                    "发布单号": r.id,
                    "标题": r.title,
                    "类型": r.release_type,
                    "版本": f"{r.source_version} → {r.target_version}",
                    "提交人": r.submitter_name,
                    "状态": r.status,
                    "创建时间": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    "完成时间": r.completed_at.strftime("%Y-%m-%d %H:%M:%S") if r.completed_at else "",
                })
            pd.DataFrame(rel_rows).to_excel(writer, sheet_name="发布明细", index=False)

            rb_rows = []
            for rb in data["rollbacks"]:
                rb_rows.append({
                    "回滚单号": rb.id,
                    "关联发布": rb.release_id,
                    "触发类型": rb.trigger_type,
                    "触发指标": rb.trigger_metric,
                    "触发值": rb.trigger_value,
                    "目标版本": rb.target_version,
                    "耗时(秒)": round(rb.duration_seconds or 0, 2),
                    "状态": rb.status,
                    "时间": rb.started_at.strftime("%Y-%m-%d %H:%M:%S") if rb.started_at else "",
                })
            pd.DataFrame(rb_rows).to_excel(writer, sheet_name="回滚明细", index=False)

            drill_rows = []
            for d in data["drills"]:
                drill_rows.append({
                    "演练ID": d.id,
                    "名称": d.name,
                    "类型": d.drill_type,
                    "场景": (d.scenario or {}).get("id", "") if isinstance(d.scenario, dict) else "",
                    "结果": "通过" if d.passed else "未通过",
                    "耗时(秒)": round(d.duration_seconds or 0, 2),
                    "问题数": len(d.findings) if d.findings else 0,
                    "时间": d.created_at.strftime("%Y-%m-%d %H:%M:%S") if d.created_at else "",
                })
            pd.DataFrame(drill_rows).to_excel(writer, sheet_name="回滚演练", index=False)

        logger.info(f"Excel周报已生成: {path}")

    def _generate_pdf_report(self, path: Path, start: datetime, end: datetime,
                             data: Dict, stats: Dict, charts: Dict[str, str]):
        doc = SimpleDocTemplate(str(path), pagesize=A4,
                                leftMargin=20 * mm, rightMargin=20 * mm,
                                topMargin=20 * mm, bottomMargin=20 * mm)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle("Title", parent=styles["Title"], alignment=TA_CENTER,
                                     fontSize=20, spaceAfter=20, textColor=colors.HexColor("#303133"))
        h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=14,
                            textColor=colors.HexColor("#409eff"), spaceBefore=12, spaceAfter=8)
        normal = ParagraphStyle("Normal", parent=styles["Normal"], fontSize=10.5,
                                leading=16, spaceAfter=4)
        kpi_style = ParagraphStyle("KPI", parent=styles["Normal"], fontSize=11,
                                   alignment=TA_CENTER, spaceAfter=2)
        story = []

        story.append(Paragraph(f"{settings.APP_NAME}<br/>运营周报", title_style))
        story.append(Paragraph(f"<b>统计周期</b>: {start.strftime('%Y年%m月%d日')} ~ "
                               f"{end.strftime('%Y年%m月%d日')}", normal))
        story.append(Paragraph(f"<b>生成时间</b>: {now().strftime('%Y-%m-%d %H:%M:%S')}", normal))
        story.append(Spacer(1, 10 * mm))

        kpi_data = [
            ["发布总数", "成功率", "回滚次数", "平均审批时长", "演练通过率"],
            [
                Paragraph(f"<b><font size='16' color='#409eff'>{stats['total_releases']}</font></b>", kpi_style),
                Paragraph(f"<b><font size='16' color='#67c23a'>{format_percent(stats['success_rate'], 2)}</font></b>", kpi_style),
                Paragraph(f"<b><font size='16' color='#f56c6c'>{stats['rollback_count']}</font></b>", kpi_style),
                Paragraph(f"<b><font size='16' color='#e6a23c'>{stats['avg_approval_hours']:.1f}h</font></b>", kpi_style),
                Paragraph(f"<b><font size='16' color='#67c23a'>{format_percent(stats['drills_pass_rate'], 2)}</font></b>", kpi_style),
            ],
        ]
        kpi_tbl = Table(kpi_data, colWidths=[35 * mm] * 5)
        kpi_tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f5f7fa")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#606266")),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#ebeef5")),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(kpi_tbl)
        story.append(Spacer(1, 8 * mm))

        story.append(Paragraph("一、发布核心指标分析", h2))
        summary_data = [
            ["指标项", "数值", "指标项", "数值"],
            ["常规迭代发布", str(stats["regular_releases"]),
             "紧急热修复发布", str(stats["hotfix_releases"])],
            ["成功发布", str(stats["completed_releases"]),
             "失败/中止", str(stats["failed_releases"])],
            ["前置校验通过率", format_percent(stats["precheck_pass_rate"], 2),
             "回滚率", format_percent(stats["rollback_rate"], 2)],
            ["平均审批时长", f"{stats['avg_approval_hours']:.2f}h",
             "中位审批时长", f"{stats['median_approval_hours']:.2f}h"],
            ["平均回滚耗时", format_duration(stats["avg_rollback_seconds"]),
             "最大回滚耗时", format_duration(stats["max_rollback_seconds"])],
        ]
        tbl = Table(summary_data, colWidths=[42 * mm, 35 * mm, 42 * mm, 35 * mm])
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecf5ff")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#ebeef5")),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(tbl)
        story.append(Spacer(1, 6 * mm))

        if charts.get("distribution"):
            try:
                story.append(Image(charts["distribution"], width=150 * mm, height=90 * mm))
                story.append(Spacer(1, 4 * mm))
            except Exception:
                pass

        if charts.get("trend"):
            try:
                story.append(Image(charts["trend"], width=155 * mm, height=90 * mm))
            except Exception:
                pass
        story.append(PageBreak())

        story.append(Paragraph("二、回滚分析与演练", h2))
        if stats["rollback_trigger_distribution"]:
            trigger_rows = [["触发类型", "次数", "占比"]]
            total_rb = max(1, stats["rollback_count"])
            for k, v in stats["rollback_trigger_distribution"].items():
                trigger_rows.append([k, str(v), format_percent(v / total_rb, 2)])
            t2 = Table(trigger_rows, colWidths=[50 * mm, 25 * mm, 35 * mm])
            t2.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#fef0f0")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#ebeef5")),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
            ]))
            story.append(t2)
            story.append(Spacer(1, 4 * mm))

        if charts.get("rollback_trigger"):
            try:
                story.append(Image(charts["rollback_trigger"], width=140 * mm, height=90 * mm))
            except Exception:
                pass

        story.append(Spacer(1, 6 * mm))
        drill_txt = (
            f"本周共执行 <b>{stats['drills_total']}</b> 次回滚演练，"
            f"通过 <b><font color='#67c23a'>{stats['drills_passed']}</font></b> 次，"
            f"通过率 <b>{format_percent(stats['drills_pass_rate'], 2)}</b>。"
        )
        story.append(Paragraph(drill_txt, normal))

        if charts.get("pie"):
            story.append(Spacer(1, 4 * mm))
            try:
                story.append(Image(charts["pie"], width=130 * mm, height=90 * mm))
            except Exception:
                pass

        story.append(Spacer(1, 8 * mm))
        story.append(Paragraph("三、趋势与建议", h2))
        suggestions = []
        if stats["rollback_rate"] > 0.05:
            suggestions.append("回滚率偏高，建议加强上线前集成测试与预演环境验证")
        if stats["avg_approval_hours"] > 24:
            suggestions.append("审批周期超过24小时，建议优化审批矩阵或引入并行审批机制")
        if stats["precheck_pass_rate"] < 0.8:
            suggestions.append("前置校验通过率偏低，建议完善CI流水线质量门禁")
        if stats["drills_pass_rate"] < 0.9:
            suggestions.append("回滚演练通过率不足90%，建议优化熔断触发阈值与回滚脚本")
        if not suggestions:
            suggestions.append("本周各项指标表现良好，建议继续保持现有发布节奏与规范")

        for i, s in enumerate(suggestions, 1):
            story.append(Paragraph(f"{i}. {s}", normal))

        doc.build(story)
        logger.info(f"PDF周报已生成: {path}")


report_generator = ReportGenerator()
