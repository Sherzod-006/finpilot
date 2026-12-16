"""HTTP client with explicit handling of uncertain writes."""

import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ApiError(Exception):
    def __init__(self, service, status=None, retry_after=0, code=None):
        self.status = status
        self.retry_after = retry_after
        self.service = service
        self.code = code
        super().__init__(f"{service}: HTTP {status or 'response unavailable'}"
                         + (f" ({code})" if code else ""))

    @property
    def uncertain(self):
        return self.status is None or self.status == 408 or self.status >= 500


def request_json(service, url, method="POST", payload=None, headers=None, timeout=15):
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json", **(headers or {})}
    try:
        req = Request(url, data=body, headers=headers, method=method)
        with urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            try:
                data = json.load(error)
            except (ValueError, OSError, HTTPException):
                data = {}
            retry_after = (error.headers.get("Retry-After")
                           or data.get("parameters", {}).get("retry_after") or 0)
            try:
                retry_after = float(retry_after)
            except ValueError:
                retry_after = 0
            raise ApiError(service, error.code, retry_after, data.get("code")) from None
    except (URLError, OSError, ValueError, HTTPException):
        raise ApiError(service) from None
