import asyncio
import io

import httpx

from app.agent.model_provider import PinnedGatewayTransport, approved_docker_gateway


def test_email_model_transport_dials_the_approved_ip_and_keeps_the_expected_host_header():
    seen = []

    async def handler(request):
        seen.append((request.url.host, request.url.port, request.headers.get("host")))
        return httpx.Response(200, json={"ok": True})

    async def run():
        transport = PinnedGatewayTransport("host.docker.internal", 8096, "192.168.65.254",
                                           inner=httpx.MockTransport(handler))
        async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False) as client:
            response = await client.post("http://host.docker.internal:8096/v1/chat/completions", json={"body": "fake"})
            assert response.status_code == 200

    asyncio.run(run())
    assert seen == [("192.168.65.254", 8096, "host.docker.internal:8096")]


def test_email_model_transport_refuses_a_changed_destination():
    async def run():
        transport = PinnedGatewayTransport("host.docker.internal", 8096, "192.168.65.254",
                                           inner=httpx.MockTransport(lambda request: httpx.Response(200)))
        async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False) as client:
            return await client.post("http://public.example:8096/v1/chat/completions", content="private")

    try:
        asyncio.run(run())
        assert False, "changed model destinations must be rejected"
    except httpx.RequestError:
        pass


def test_gateway_resolver_requires_the_exact_explicit_docker_mapping(monkeypatch):
    monkeypatch.setattr("builtins.open", lambda *_a, **_k: io.StringIO("192.168.65.254 host.docker.internal\n"))
    monkeypatch.setattr("socket.getaddrinfo", lambda *_a, **_k: [(None, None, None, None, ("192.168.65.254", 8096))])
    assert approved_docker_gateway() == "192.168.65.254"

    monkeypatch.setattr("socket.getaddrinfo", lambda *_a, **_k: [(None, None, None, None, ("192.168.65.253", 8096))])
    try:
        approved_docker_gateway()
        assert False, "DNS results that differ from the explicit host-gateway entry must be refused"
    except RuntimeError:
        pass


def test_gateway_resolver_rejects_public_or_loopback_host_mappings(monkeypatch):
    monkeypatch.setattr("builtins.open", lambda *_a, **_k: io.StringIO("8.8.8.8 host.docker.internal\n"))
    try:
        approved_docker_gateway()
        assert False, "public destinations must be refused"
    except RuntimeError:
        pass
