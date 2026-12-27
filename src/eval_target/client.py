"""Small HTTP client for target probes and legacy chat execution."""

from __future__ import annotations

import json
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .errors import TargetHttpError, TargetTimeout, TargetUnreachable, TargetUpstreamError


@dataclass(frozen=True)
class HttpResponse:
    status: int
    payload: Any
    authorization: str | None = None


class TargetHttpClient:
    def __init__(self, base_url: str, verify_tls: bool, timeout_s: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        handlers: list[urllib.request.BaseHandler] = []
        if base_url.lower().startswith("https://") and not verify_tls:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            handlers.append(urllib.request.HTTPSHandler(context=context))
        self.opener = urllib.request.build_opener(*handlers)

    def request(
        self,
        method: str,
        path: str,
        token: str | None = None,
        body: dict[str, Any] | None = None,
        timeout_s: float | None = None,
    ) -> HttpResponse:
        data = None
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base_url + path, data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(request, timeout=timeout_s or self.timeout_s) as response:
                return HttpResponse(response.status, _decode(response.read()), response.headers.get("Authorization"))
        except urllib.error.HTTPError as exc:
            payload = _decode(exc.read())
            if exc.code in (401, 403):
                return HttpResponse(exc.code, payload)
            if exc.code == 404:
                return HttpResponse(exc.code, payload)
            raise TargetHttpError(exc.code) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TargetTimeout() from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise TargetTimeout() from exc
            raise TargetUnreachable(str(exc.reason)[:256]) from exc


def _decode(raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TargetUpstreamError("target returned non-JSON body") from exc
