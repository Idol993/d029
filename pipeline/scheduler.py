from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from common.logger import get_logger
from config.settings import settings
from modules.audit.orchestrator import audit_orchestrator

logger = get_logger("scheduler")


class TaskScheduler:
    def __init__(self):
        self.scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
        self._jobs_registered = False

    def _register_jobs(self):
        if self._jobs_registered:
            return

        if settings.report.automatic_weekly:
            self.scheduler.add_job(
                func=self._run_weekly_report,
                trigger=CronTrigger(
                    day_of_week=settings.report.day_of_week,
                    hour=9, minute=0, second=0,
                    timezone="Asia/Shanghai",
                ),
                id="weekly_report_job",
                name="每周运营报表生成",
                replace_existing=True,
            )
            logger.info(f"已注册定时任务: 每周报表 (周{settings.report.day_of_week} 9:00)")

        if settings.drill.monthly_enabled:
            self.scheduler.add_job(
                func=self._run_monthly_drill,
                trigger=CronTrigger(
                    day=settings.drill.day_of_month,
                    hour=settings.drill.hour,
                    minute=0, second=0,
                    timezone="Asia/Shanghai",
                ),
                id="monthly_drill_job",
                name="月度回滚演练调度",
                replace_existing=True,
            )
            logger.info(f"已注册定时任务: 月度演练 (每月{settings.drill.day_of_month}日 {settings.drill.hour}:00)")

        self._jobs_registered = True

    def start(self):
        self._register_jobs()
        self.scheduler.start()
        logger.info("定时任务调度器已启动")

    def shutdown(self, wait: bool = True):
        self.scheduler.shutdown(wait=wait)
        logger.info("定时任务调度器已关闭")

    def _run_weekly_report(self):
        logger.info("开始执行定时任务: 生成每周运营报表")
        try:
            result = audit_orchestrator.generate_weekly_operation_report()
            files = result.get("output_files", {})
            logger.info(f"每周运营报表生成成功: {list(files.keys())}")
        except Exception as e:
            logger.exception(f"每周运营报表生成失败: {e}")

    def _run_monthly_drill(self):
        logger.info("开始执行定时任务: 月度回滚演练")
        try:
            drill_id = audit_orchestrator.schedule_monthly_drill()
            if drill_id:
                result = audit_orchestrator.run_drill(drill_id=drill_id)
                logger.info(
                    f"月度回滚演练完成: {result['drill_id']} "
                    f"结果={result['status']} 问题={len(result.get('findings', []))}"
                )
            else:
                logger.warning("月度回滚演练未调度成功")
        except Exception as e:
            logger.exception(f"月度回滚演练执行失败: {e}")


task_scheduler = TaskScheduler()
