"""Small transport adapter for local OpenAI-compatible model servers.

Providers are configured by the backend only. The frontend never receives
model-server URLs or API keys. Keeping transport here lets the existing text
model and optional vision model share one tested interface.
"""

import json
import logging
import ipaddress
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.core import activity, turn_metrics

logger = logging.getLogger("orbitia.inference")


def approved_docker_gateway(hostname: str = "host.docker.internal", port: int = 8096) -> str:
    """Resolve only the explicit Compose host-gateway mapping, never DNS alone."""
    configured = set()
    try:
        with open("/etc/hosts", encoding="utf-8") as hosts:
            for line in hosts:
                line = line.split("#", 1)[0].split()
                if len(line) > 1 and hostname in line[1:]:
                    configured.add(line[0])
    except OSError as exc:
        raise RuntimeError("Docker host gateway mapping is unavailable") from exc
    if len(configured) != 1:
        raise RuntimeError("Docker host gateway mapping is ambiguous or missing")
    address = next(iter(configured))
    parsed = ipaddress.ip_address(address)
    if (parsed.version != 4 or not parsed.is_private or parsed.is_loopback or parsed.is_link_local
            or parsed.is_unspecified or parsed.is_multicast or parsed.is_reserved):
        raise RuntimeError("Docker host gateway address is not an approved private IPv4 gateway")
    answers = {item[4][0] for item in socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)}
    if answers != {address}:
        raise RuntimeError("Docker host gateway resolution does not match its explicit mapping")
    return address


class PinnedGatewayTransport(httpx.AsyncBaseTransport):
    """Rewrite the approved hostname to its validated IP before connecting."""
    def __init__(self, hostname: str, port: int, address: str, inner: httpx.AsyncBaseTransport | None = None):
        self.hostname, self.port, self.address = hostname, port, address
        self.inner = inner or httpx.AsyncHTTPTransport(retries=0, trust_env=False, proxy=None)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if (request.url.scheme != "http" or request.url.host != self.hostname or request.url.port != self.port):
            raise httpx.RequestError("email model destination changed", request=request)
        body = await request.aread()
        headers = dict(request.headers)
        headers["host"] = f"{self.hostname}:{self.port}"
        pinned = httpx.Request(request.method, request.url.copy_with(host=self.address), headers=headers, content=body)
        return await self.inner.handle_async_request(pinned)

    async def aclose(self) -> None:
        await self.inner.aclose()


@dataclass(frozen=True)
class OpenAICompatibleProvider:
    base_url: str
    model_name: str
    api_key: str = ""
    timeout_seconds: float = 180
    # Test seam for chat_stream (an httpx.MockTransport); None = the network.
    transport: httpx.AsyncBaseTransport | None = None

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    async def chat(self, payload: dict, *, client: httpx.AsyncClient | None = None) -> httpx.Response:
        """Every inference goes through here: its start, end, duration and
        token counts are logged (never the prompt or the answer)."""
        request = {"model": self.model_name, "stream": False, **payload}
        started = time.monotonic()
        logger.info("inference start model=%s max_tokens=%s", self.model_name, request.get("max_tokens"))
        activity.inference_started(self.model_name)
        try:
            if client is None:
                async with httpx.AsyncClient(timeout=self.timeout_seconds, headers=self.headers,
                                             trust_env=False, follow_redirects=False) as own_client:
                    response = await own_client.post(f"{self.base_url.rstrip('/')}/v1/chat/completions", json=request)
            else:
                response = await client.post(f"{self.base_url.rstrip('/')}/v1/chat/completions", json=request)
        except httpx.HTTPError as exc:
            logger.info(
                "inference end model=%s failed after %.1fs: %s", self.model_name, time.monotonic() - started,
                type(exc).__name__,
            )
            raise
        finally:
            activity.inference_finished(self.model_name)
            turn_metrics.llm_call(time.monotonic() - started)
        usage = {}
        try:
            usage = response.json().get("usage") or {}
        except (ValueError, AttributeError):
            pass
        logger.info(
            "inference end model=%s status=%s duration=%.1fs prompt_tokens=%s completion_tokens=%s",
            self.model_name, response.status_code, time.monotonic() - started,
            usage.get("prompt_tokens"), usage.get("completion_tokens"),
        )
        return response

    async def chat_stream(self, payload: dict, on_delta: Callable[[str], None]) -> tuple[int, str]:
        """chat(), streamed by the server: `on_delta(text)` for each fragment
        of the answer as it is generated. Returns (HTTP status, full text).
        Same logging as chat(), plus the time to the first token; the
        overall timeout still bounds the whole generation."""
        request = {"model": self.model_name, **payload, "stream": True}
        started = time.monotonic()
        first_token: float | None = None
        parts: list[str] = []
        timings: dict = {}
        status = 0
        logger.info("inference start model=%s max_tokens=%s stream=true", self.model_name, request.get("max_tokens"))
        activity.inference_started(self.model_name)
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, headers=self.headers, transport=self.transport,
                                         trust_env=False, follow_redirects=False) as client:
                async with client.stream("POST", f"{self.base_url.rstrip('/')}/v1/chat/completions",
                                         json=request) as response:
                    status = response.status_code
                    if status >= 400:
                        await response.aread()
                    else:
                        async for line in response.aiter_lines():
                            if time.monotonic() - started > self.timeout_seconds:
                                raise httpx.ReadTimeout("generation exceeded the timeout")
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                            except ValueError:
                                continue
                            timings = chunk.get("timings") or timings
                            for choice in chunk.get("choices") or []:
                                text = (choice.get("delta") or {}).get("content")
                                if text:
                                    if first_token is None:
                                        first_token = time.monotonic() - started
                                    parts.append(text)
                                    on_delta(text)
        except httpx.HTTPError as exc:
            logger.info(
                "inference end model=%s failed after %.1fs: %s", self.model_name, time.monotonic() - started,
                type(exc).__name__,
            )
            raise
        finally:
            activity.inference_finished(self.model_name)
            turn_metrics.llm_call(time.monotonic() - started)
        logger.info(
            "inference end model=%s status=%s duration=%.1fs first_token=%s prompt_tokens=%s completion_tokens=%s",
            self.model_name, status, time.monotonic() - started,
            f"{first_token:.1f}s" if first_token is not None else "-", timings.get("prompt_n"), timings.get("predicted_n"),
        )
        return status, "".join(parts)

    async def health(self) -> httpx.Response:
        async with httpx.AsyncClient(timeout=3, headers=self.headers) as client:
            return await client.get(f"{self.base_url.rstrip('/')}/health")

    async def models(self, *, client: httpx.AsyncClient | None = None) -> httpx.Response:
        """Models the server really serves (does not wake a sleeping model)."""
        if client is None:
            async with httpx.AsyncClient(timeout=3, headers=self.headers, trust_env=False,
                                         follow_redirects=False) as own_client:
                return await own_client.get(f"{self.base_url.rstrip('/')}/v1/models")
        return await client.get(f"{self.base_url.rstrip('/')}/v1/models")

    async def props(self) -> httpx.Response:
        """Server properties, including `is_sleeping`. Like /health it does
        not wake a sleeping model - unlike /slots, never called here."""
        async with httpx.AsyncClient(timeout=3, headers=self.headers) as client:
            return await client.get(f"{self.base_url.rstrip('/')}/props")
