import time
import hmac
import hashlib
import base64
import urllib.parse
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from datetime import datetime

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config.settings import settings
from common.logger import get_logger
from common.db import get_db_session, NotificationLog
from common.utils import generate_id, now

logger = get_logger("notification")


class Notifier:
    def __init__(self):
        self.cfg = settings.notification

    def _persist_log(self, channel: str, notif_type: str, title: str,
                     content: str, recipients: Optional[List[str]],
                     related_id: Optional[str] = None, related_type: Optional[str] = None) -> str:
        log_id = generate_id("NL")
        try:
            with get_db_session() as db:
                log = NotificationLog(
                    id=log_id, channel=channel, notification_type=notif_type,
                    title=title, content=content, recipients=recipients,
                    related_id=related_id, related_type=related_type,
                    status="PENDING", created_at=now(),
                )
                db.add(log)
        except Exception as e:
            logger.warning(f"保存通知日志失败: {e}")
        return log_id

    def _update_log_status(self, log_id: str, status: str, error: Optional[str] = None):
        try:
            with get_db_session() as db:
                log = db.query(NotificationLog).filter(NotificationLog.id == log_id).first()
                if log:
                    log.status = status
                    log.error_message = error
                    log.sent_at = now()
        except Exception as e:
            logger.warning(f"更新通知日志状态失败: {e}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((requests.RequestException, ConnectionError)),
        reraise=True,
    )
    def _send_wecom(self, title: str, content: str, mentioned_mobiles: Optional[List[str]] = None) -> bool:
        if not self.cfg.wecom_enabled or not self.cfg.wecom_webhook:
            logger.info("企业微信通知未启用，跳过")
            return False

        lines = [f"## {title}", "", f"> **时间**: {now().strftime('%Y-%m-%d %H:%M:%S')}", ""]
        if isinstance(content, list):
            lines.extend(content)
        else:
            lines.append(content)
        md_content = "\n".join(lines)

        payload = {
            "msgtype": "markdown",
            "markdown": {"content": md_content},
        }
        if mentioned_mobiles:
            payload["markdown"]["mentioned_mobile_list"] = mentioned_mobiles

        resp = requests.post(self.cfg.wecom_webhook, json=payload, timeout=10)
        ok = resp.status_code == 200 and resp.json().get("errcode", -1) == 0
        if not ok:
            logger.warning(f"企业微信发送失败: {resp.text}")
        return ok

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((requests.RequestException, ConnectionError)),
        reraise=True,
    )
    def _send_dingtalk(self, title: str, content: str) -> bool:
        if not self.cfg.dingtalk_enabled or not self.cfg.dingtalk_webhook:
            logger.info("钉钉通知未启用，跳过")
            return False

        timestamp = str(round(time.time() * 1000))
        secret = self.cfg.dingtalk_secret or ""
        sign = ""
        if secret:
            string_to_sign = f"{timestamp}\n{secret}"
            hmac_code = hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
            sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
            url = f"{self.cfg.dingtalk_webhook}&timestamp={timestamp}&sign={sign}"
        else:
            url = self.cfg.dingtalk_webhook

        text = f"# {title}\n\n**时间**: {now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        if isinstance(content, list):
            text += "\n".join(content)
        else:
            text += content

        payload = {
            "msgtype": "markdown",
            "markdown": {"title": title, "text": text},
        }
        resp = requests.post(url, json=payload, timeout=10)
        ok = resp.status_code == 200 and resp.json().get("errcode", -1) == 0
        if not ok:
            logger.warning(f"钉钉发送失败: {resp.text}")
        return ok

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=5, max=30),
        retry=retry_if_exception_type((smtplib.SMTPException, OSError, ConnectionError)),
        reraise=True,
    )
    def _send_email(self, title: str, content: str,
                    attachments: Optional[List[Union[str, Path]]] = None,
                    recipients: Optional[List[str]] = None) -> bool:
        if not self.cfg.email_enabled:
            logger.info("邮件通知未启用，跳过")
            return False

        to_addrs = recipients or self.cfg.email_recipients
        if not to_addrs:
            logger.warning("邮件收件人未配置")
            return False
        if not self.cfg.smtp_host or not self.cfg.smtp_user:
            logger.warning("SMTP配置不完整")
            return False

        msg = MIMEMultipart()
        msg["From"] = self.cfg.smtp_user
        msg["To"] = ", ".join(to_addrs)
        msg["Subject"] = f"[{settings.APP_NAME}] {title}"

        html_body = f"""
        <html><body>
        <div style="font-family: Arial, sans-serif; max-width: 800px; margin: 0 auto;">
        <div style="background: #f5f7fa; padding: 16px 24px; border-left: 4px solid #409eff;">
            <h2 style="margin:0; color:#303133;">{title}</h2>
        </div>
        <div style="padding: 20px; background: #fff; border:1px solid #ebeef5; border-top:none;">
            <p style="color:#606266; font-size:12px; margin-bottom:16px;">
                告警时间: {now().strftime('%Y-%m-%d %H:%M:%S')}
            </p>
            <div style="color:#303133; line-height:1.7;">
                {content if not isinstance(content, list) else '<br>'.join(content)}
            </div>
        </div>
        <p style="color:#909399; font-size:12px; text-align:center; margin-top:20px;">
            本邮件由系统自动发送，请勿直接回复
        </p>
        </div></body></html>
        """
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        for att_path in (attachments or []):
            p = Path(att_path)
            if p.exists():
                with open(p, "rb") as f:
                    part = MIMEBase("application", "octet-stream")
                    part.set_payload(f.read())
                encoders.encode_base64(part)
                part.add_header("Content-Disposition", f"attachment; filename*=utf-8''{urllib.parse.quote(p.name)}")
                msg.attach(part)

        try:
            if self.cfg.smtp_use_ssl:
                smtp = smtplib.SMTP_SSL(self.cfg.smtp_host, self.cfg.smtp_port, timeout=30)
            else:
                smtp = smtplib.SMTP(self.cfg.smtp_host, self.cfg.smtp_port, timeout=30)
                smtp.starttls()
            smtp.login(self.cfg.smtp_user, self.cfg.smtp_password)
            smtp.sendmail(self.cfg.smtp_user, to_addrs, msg.as_string())
            smtp.quit()
            return True
        except Exception as e:
            logger.warning(f"邮件发送失败: {e}")
            raise

    def send_all(self, notif_type: str, title: str, content: Union[str, List[str]],
                 attachments: Optional[List[Union[str, Path]]] = None,
                 email_recipients: Optional[List[str]] = None,
                 wecom_mobiles: Optional[List[str]] = None,
                 related_id: Optional[str] = None, related_type: Optional[str] = None) -> Dict[str, bool]:
        if isinstance(content, list):
            content_lines = content
            email_content = "<br>".join(content_lines)
        else:
            content_lines = [content]
            email_content = content

        results: Dict[str, bool] = {}

        log_id_wx = self._persist_log("wecom", notif_type, title, "\n".join(content_lines), None, related_id, related_type)
        log_id_dd = self._persist_log("dingtalk", notif_type, title, "\n".join(content_lines), None, related_id, related_type)
        log_id_em = self._persist_log("email", notif_type, title, email_content, email_recipients or self.cfg.email_recipients, related_id, related_type)

        try:
            results["wecom"] = self._send_wecom(title, content_lines, wecom_mobiles)
            self._update_log_status(log_id_wx, "SENT" if results["wecom"] else "FAILED")
        except Exception as e:
            results["wecom"] = False
            self._update_log_status(log_id_wx, "FAILED", str(e))

        try:
            results["dingtalk"] = self._send_dingtalk(title, content_lines)
            self._update_log_status(log_id_dd, "SENT" if results["dingtalk"] else "FAILED")
        except Exception as e:
            results["dingtalk"] = False
            self._update_log_status(log_id_dd, "FAILED", str(e))

        try:
            results["email"] = self._send_email(title, email_content, attachments, email_recipients)
            self._update_log_status(log_id_em, "SENT" if results["email"] else "FAILED")
        except Exception as e:
            results["email"] = False
            self._update_log_status(log_id_em, "FAILED", str(e))

        success_count = sum(1 for v in results.values() if v)
        logger.info(f"通知 [{title}] 发送完成: 成功{success_count}/{len(results)} 通道")
        return results


notifier = Notifier()
