from typing import Any, Dict, Optional
import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from config.settings import settings
from common.logger import get_logger

logger = get_logger("api_client")


class BaseAPIClient:
    def __init__(self, base_url: str, timeout: int = 30, user: str = "", password: str = ""):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.auth = (user, password) if user else None
        self.session = requests.Session()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=15),
        retry=retry_if_exception_type((requests.RequestException, ConnectionError, TimeoutError)),
        reraise=False,
    )
    def _request(self, method: str, path: str, **kwargs) -> Dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        kwargs.setdefault("timeout", self.timeout)
        if self.auth and "auth" not in kwargs:
            kwargs["auth"] = self.auth
        kwargs.setdefault("headers", {"Content-Type": "application/json"})

        try:
            resp = self.session.request(method, url, **kwargs)
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError:
                return {"raw": resp.text, "status_code": resp.status_code}
        except requests.HTTPError as e:
            logger.error(f"HTTP错误 {method} {url}: {e}")
            raise
        except requests.RequestException as e:
            logger.error(f"请求异常 {method} {url}: {e}")
            raise


class ERPClient(BaseAPIClient):
    def __init__(self):
        super().__init__(settings.erp_api.base_url, settings.erp_api.timeout,
                         settings.erp_api.user, settings.erp_api.password)

    def get_inventory_summary(self, warehouse_ids: Optional[list] = None) -> Dict[str, Any]:
        params = {"warehouses": ",".join(warehouse_ids)} if warehouse_ids else {}
        return self._request("GET", "/inventory/summary", params=params)

    def get_batch_info(self, batch_no: str) -> Dict[str, Any]:
        return self._request("GET", f"/batch/{batch_no}")

    def get_order_stats(self, start_date: str, end_date: str) -> Dict[str, Any]:
        return self._request("GET", "/orders/stats", params={"start": start_date, "end": end_date})

    def get_version_info(self) -> Dict[str, Any]:
        return self._request("GET", "/system/version")

    def trigger_release(self, version: str, warehouses: list) -> Dict[str, Any]:
        return self._request("POST", "/system/release", json={"version": version, "warehouses": warehouses})

    def trigger_rollback(self, target_version: str, warehouses: Optional[list] = None) -> Dict[str, Any]:
        return self._request("POST", "/system/rollback", json={
            "target_version": target_version,
            "warehouses": warehouses or [],
        })

    def create_snapshot(self, version: str) -> Dict[str, Any]:
        return self._request("POST", "/system/snapshot", json={"version": version})


class WMSClient(BaseAPIClient):
    def __init__(self):
        super().__init__(settings.wms_api.base_url, settings.wms_api.timeout)

    def get_physical_inventory(self, warehouse_ids: Optional[list] = None) -> Dict[str, Any]:
        params = {"warehouses": ",".join(warehouse_ids)} if warehouse_ids else {}
        return self._request("GET", "/wms/inventory/physical", params=params)

    def get_expiry_batches(self, warehouse_ids: Optional[list] = None, within_days: int = 90) -> Dict[str, Any]:
        params = {"within_days": within_days}
        if warehouse_ids:
            params["warehouses"] = ",".join(warehouse_ids)
        return self._request("GET", "/wms/batches/expiring", params=params)

    def get_realtime_stats(self, warehouse_ids: Optional[list] = None) -> Dict[str, Any]:
        params = {"warehouses": ",".join(warehouse_ids)} if warehouse_ids else {}
        return self._request("GET", "/wms/stats/realtime", params=params)


class FinanceClient(BaseAPIClient):
    def __init__(self):
        super().__init__(settings.finance_api.base_url, settings.finance_api.timeout)

    def get_accounts_receivable_summary(self) -> Dict[str, Any]:
        return self._request("GET", "/finance/ar/summary")

    def get_accounts_payable_summary(self) -> Dict[str, Any]:
        return self._request("GET", "/finance/ap/summary")

    def get_batch_cost_summary(self, start_date: str, end_date: str) -> Dict[str, Any]:
        return self._request("GET", "/finance/batch-cost", params={"start": start_date, "end": end_date})

    def get_gl_sync_status(self) -> Dict[str, Any]:
        return self._request("GET", "/finance/gl/sync-status")

    def get_voucher_stats(self, start_date: str, end_date: str) -> Dict[str, Any]:
        return self._request("GET", "/finance/vouchers/stats", params={"start": start_date, "end": end_date})


class GSPClient(BaseAPIClient):
    def __init__(self):
        super().__init__(settings.gsp_api.base_url, settings.gsp_api.timeout)

    def get_first_review_status(self) -> Dict[str, Any]:
        return self._request("GET", "/gsp/first-review/status")

    def get_document_integrity(self, start_date: str, end_date: str) -> Dict[str, Any]:
        return self._request("GET", "/gsp/documents/integrity", params={"start": start_date, "end": end_date})

    def get_signature_validation(self, start_date: str, end_date: str) -> Dict[str, Any]:
        return self._request("GET", "/gsp/signatures/validate", params={"start": start_date, "end": end_date})

    def get_traceability_status(self) -> Dict[str, Any]:
        return self._request("GET", "/gsp/traceability/status")


erp_client = ERPClient()
wms_client = WMSClient()
finance_client = FinanceClient()
gsp_client = GSPClient()
