from __future__ import annotations

import email.utils
import gzip
import logging
import random
import time
from datetime import datetime, timezone

import httpx

from .config import Settings, get_settings
from .metrics import metrics

log = logging.getLogger(__name__)


class UpstreamError(RuntimeError):
    def __init__(
        self,
        service: str,
        message: str,
        *,
        status: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(f"{service}: {message}")
        self.service = service
        self.status = status
        self.retry_after = retry_after
        self.message = message


class CircuitOpen(UpstreamError):
    def __init__(self, service: str, retry_after: float) -> None:
        super().__init__(service, "circuit breaker is open", retry_after=retry_after)
        self.retry_after = retry_after


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


MAX_RETRY_SLEEP = 15.0


class HttpClient:
    """Thin httpx wrapper: timeouts, retries, Retry-After, metrics."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = httpx.Client(
            timeout=self.settings.http_timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": "CinePick/0.1"},
        )

    def stream(
        self,
        service: str,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        """Открыть ответ потоком: без ретраев, редиректы проверяет вызывающий.

        Используется IPTV-прокси: тело сегмента не должно попадать в память
        целиком, а каждый редирект обязан пройти проверку net_guard.
        """
        request = self._client.build_request(
            method,
            url,
            headers=headers,
            timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
        )
        metrics.inc("api_calls_total", service=service, status="stream")
        return self._client.send(request, stream=True, follow_redirects=False)

    def close(self) -> None:
        self._client.close()

    def cookie(self, url: str, needle: str) -> str | None:
        """Cookie из общего jar в виде «name=value».

        Нужно сервисам, которые не присылают Set-Cookie повторно, если сессия
        уже жива в jar (qBittorrent отвечает 204 без заголовка).
        """
        host = httpx.URL(url).host or ""
        for cookie in self._client.cookies.jar:
            domain = (cookie.domain or "").lstrip(".")
            if needle.upper() not in cookie.name.upper():
                continue
            if domain and domain not in host:
                continue
            return f"{cookie.name}={cookie.value}"
        return None

    def request(
        self,
        service: str,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        json: dict | list | None = None,
        data: dict | None = None,
        files: dict | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        max_bytes: int | None = None,
        follow_redirects: bool | None = None,
        retry: bool | None = None,
    ) -> httpx.Response:
        if max_bytes is not None:
            # для манифестов: живой MPEG-TS можно читать бесконечно
            return self._request_limited(
                service,
                method,
                url,
                params,
                json,
                data,
                headers,
                timeout,
                max_bytes,
                follow_redirects,
            )

        retries = max(0, self.settings.http_max_retries if max_retries is None else max_retries)
        # POST неидемпотентен: повтор после сетевой ошибки или 5xx может
        # создать дубль (Radarr/Sonarr/заявка). Такие вызовы повторяем,
        # только если вызывающий явно разрешил (retry=True).
        retryable = method.upper() != "POST" if retry is None else retry
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            try:
                extra = (
                    {"follow_redirects": follow_redirects}
                    if follow_redirects is not None
                    else {}
                )
                response = self._client.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    data=data,
                    files=files,
                    headers=headers,
                    timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
                    **extra,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                metrics.inc("api_calls_total", service=service, status="network_error")
                if attempt >= retries or not retryable:
                    raise UpstreamError(service, f"network error: {exc}") from exc
                self._sleep_backoff(attempt)
                continue

            status = response.status_code
            metrics.inc("api_calls_total", service=service, status=str(status))

            if status == 429:
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                metrics.inc("rate_limit_hits_total", service=service)
                last_error = UpstreamError(
                    service, "rate limited", status=429, retry_after=retry_after
                )
                if attempt >= retries:
                    raise last_error
                # длинный Retry-After не должен блокировать поток на часы
                delay = retry_after if retry_after is not None else self._backoff(attempt)
                time.sleep(min(delay, MAX_RETRY_SLEEP))
                continue

            if 500 <= status < 600:
                # Тело 5xx помогает отличить «хост недоступен» от
                # внутренней ошибки сервиса (например, при проверке URL
                # вебхука Radarr возвращает 500 с текстом unreachable).
                detail = response.text[:200].strip()
                last_error = UpstreamError(
                    service,
                    f"upstream {status}" + (f": {detail}" if detail else ""),
                    status=status,
                    retry_after=parse_retry_after(response.headers.get("Retry-After")),
                )
                if attempt >= retries or not retryable:
                    raise last_error
                self._sleep_backoff(attempt)
                continue

            if status >= 400:
                raise UpstreamError(
                    service,
                    f"HTTP {status}: {response.text[:200]}",
                    status=status,
                    retry_after=parse_retry_after(response.headers.get("Retry-After")),
                )

            return response

        raise last_error or UpstreamError(service, "request failed")

    def probe(
        self,
        service: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 15.0,
        max_bytes: int = 8192,
    ) -> tuple[int, bytes]:
        """GET без исключений на 4xx/5xx: (статус, первые байты ответа).

        Нужно там, где важен именно ответ сервера (например, трекер вернул
        HTML «лимит торрент-файлов» вместо .torrent). 0 — сеть недоступна.
        """
        buffer = bytearray()
        try:
            with self._client.stream(
                "GET",
                url,
                headers=headers,
                timeout=timeout,
                follow_redirects=True,
            ) as stream:
                status = stream.status_code
                for chunk in stream.iter_raw():
                    buffer.extend(chunk)
                    if len(buffer) >= max_bytes:
                        break
        except httpx.HTTPError as exc:
            metrics.inc("api_calls_total", service=service, status="network_error")
            log.debug("probe %s failed: %s", url, exc)
            return 0, b""
        metrics.inc("api_calls_total", service=service, status=str(status))
        return status, bytes(buffer)

    def _request_limited(
        self,
        service: str,
        method: str,
        url: str,
        params: dict | None,
        json: dict | list | None,
        data: dict | None,
        headers: dict[str, str] | None,
        timeout: float | None,
        max_bytes: int,
        follow_redirects: bool | None = None,
    ) -> httpx.Response:
        extra = (
            {"follow_redirects": follow_redirects}
            if follow_redirects is not None
            else {}
        )
        with self._client.stream(
            method,
            url,
            params=params,
            json=json,
            data=data,
            headers=headers,
            timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
            **extra,
        ) as stream:
            metrics.inc("api_calls_total", service=service, status=str(stream.status_code))
            if stream.status_code >= 400:
                raise UpstreamError(
                    service,
                    f"HTTP {stream.status_code}",
                    status=stream.status_code,
                    retry_after=parse_retry_after(stream.headers.get("Retry-After")),
                )
            buffer = bytearray()
            # iter_raw: часть CDN врёт про Content-Encoding: gzip и без этого
            # httpx падает с DecodingError на живом потоке
            for chunk in stream.iter_raw():
                buffer.extend(chunk)
                if len(buffer) >= max_bytes:
                    break
            body = bytes(buffer)
            if body[:2] == b"\x1f\x8b":
                try:
                    body = gzip.decompress(body)
                except OSError:
                    pass
            headers_out = {
                key: value
                for key, value in stream.headers.items()
                if key.lower() != "content-encoding"
            }
            return httpx.Response(stream.status_code, headers=headers_out, content=body)

    def get_json(self, service: str, url: str, **kwargs) -> dict | list:
        response = self.request(service, "GET", url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamError(service, "invalid JSON response", status=response.status_code) from exc

    def _backoff(self, attempt: int) -> float:
        base = 0.4 * (2**attempt)
        return base + random.uniform(0, 0.2)

    def _sleep_backoff(self, attempt: int) -> None:
        time.sleep(self._backoff(attempt))


_http: HttpClient | None = None


def get_http() -> HttpClient:
    global _http
    if _http is None:
        _http = HttpClient()
    return _http


def reset_http() -> None:
    global _http
    if _http is not None:
        _http.close()
    _http = None
