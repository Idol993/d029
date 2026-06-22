import uuid
import json
import hashlib
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Union
from decimal import Decimal
from pathlib import Path


def generate_id(prefix: str = "") -> str:
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    short_uuid = uuid.uuid4().hex[:8].upper()
    return f"{prefix}{timestamp}{short_uuid}" if prefix else f"{timestamp}{short_uuid}"


def now() -> datetime:
    return datetime.now()


def now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.now().strftime(fmt)


def timestamp_ms() -> int:
    return int(time.time() * 1000)


def to_json(data: Any, indent: int = 2, ensure_ascii: bool = False) -> str:
    def _default(o):
        if isinstance(o, datetime):
            return o.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(o, (Decimal, Path)):
            return str(o)
        if hasattr(o, "__dict__"):
            return o.__dict__
        return str(o)
    return json.dumps(data, default=_default, indent=indent, ensure_ascii=ensure_ascii)


def parse_json(s: str) -> Any:
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError):
        return None


def md5_hash(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def safe_div(a: Union[int, float, Decimal], b: Union[int, float, Decimal], default: float = 0.0) -> float:
    try:
        if b == 0 or b is None:
            return default
        return float(a) / float(b)
    except (TypeError, ValueError, ZeroDivisionError):
        return default


def format_percent(value: float, precision: int = 4) -> str:
    return f"{value * 100:.{precision}f}%"


def format_duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}秒"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}分{sec}秒"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours}时{minutes}分{sec}秒"
    days, hours = divmod(hours, 24)
    return f"{days}天{hours}时{minutes}分"


def add_time(dt: Optional[datetime], **kwargs) -> datetime:
    dt = dt or datetime.now()
    return dt + timedelta(**kwargs)


def days_between(d1: datetime, d2: datetime) -> int:
    return abs((d2.date() - d1.date()).days)


def is_expired(expiry_date: datetime, reference: Optional[datetime] = None) -> bool:
    reference = reference or datetime.now()
    return expiry_date < reference


def days_to_expiry(expiry_date: datetime, reference: Optional[datetime] = None) -> int:
    reference = reference or datetime.now()
    return (expiry_date.date() - reference.date()).days


def batch(value: List[Any], size: int) -> List[List[Any]]:
    return [value[i:i + size] for i in range(0, len(value), size)]


def merge_dicts(*dicts: Dict) -> Dict:
    result: Dict = {}
    for d in dicts:
        if d:
            result.update(d)
    return result


def truncate(text: str, max_len: int = 200, suffix: str = "...") -> str:
    if not text or len(text) <= max_len:
        return text or ""
    return text[:max_len - len(suffix)] + suffix


class RetryableError(Exception):
    pass


class FatalError(Exception):
    pass


class ValidationError(Exception):
    def __init__(self, message: str, field: Optional[str] = None, code: str = "VALIDATION_ERROR"):
        self.field = field
        self.code = code
        super().__init__(message)
