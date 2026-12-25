"""HTTP and WebSocket client for the STIPS hub's local API (INTERFACES.md (Part A)).

Depends only on aiohttp, which Home Assistant ships.

TLS. The hub serves the API with its per-unit certificate
(docs/SECURITY.md (Part C)). Until the STIPS Device Issuing CA exists and
its certificate ships with this integration, the certificate is pinned by
SHA-256 fingerprint at pairing time (trust on first use) and every later
connection must present the same certificate. A hub that was replaced or
factory-reset with a new identity therefore needs re-pairing, which is the
safe failure: it raises StipsIdentityChanged, which starts Home Assistant's
re-pair flow instead of retrying forever. A bench hub built with
STIPS_API_DEV_PLAINTEXT advertises tls=0 and is spoken to over plain HTTP;
the config flow warns about it.

Connections. The hub admits only a few TLS sessions at once (four on the
current boards), shared by every phone, browser and Home Assistant, and each
new one costs it about a second of CPU and 27 KB of RAM. So once the event
stream is open, requests travel over it as "calls" (the hub's lightweight
channel, docs/MOBILE_LOCAL_API_CONTRACT.md "Fast channel"): one session carries
events, commands and answers, and a command never waits for a free slot or a
handshake. REST is used before the stream is up (the snapshot, pairing) and if
the hub does not offer calls. The hub closes idle REST connections when it is
short of sessions or memory; a request that meets such a closed connection is
sent once more on a fresh one.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import ssl
from typing import Any, AsyncIterator
from urllib.parse import urlencode

import aiohttp

from .errors import (
    StipsApiError,
    StipsAuthError,
    StipsConnectionError,
    StipsError,
    StipsIdentityChanged,
    StipsRateLimited,
)

API = "/api/v1"

# Routes the hub refuses over the stream (hub_api.c stream_call): sign-in and
# pairing must use REST, and so must anything opening another stream.
_REST_ONLY = ("/auth/", "/stream", "/system/firmware")

__all__ = [
    "StipsApiError", "StipsAuthError", "StipsClient", "StipsConnectionError",
    "StipsError", "StipsIdentityChanged", "StipsRateLimited", "fetch_fingerprint",
]


async def fetch_fingerprint(host: str, port: int, timeout: float = 10.0) -> str:
    """SHA-256 of the hub's certificate (DER), as lowercase hex.

    Verification is off for this one read: this is how the identity to pin
    is learned. Nothing is sent on this connection.
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ctx), timeout)
    except (OSError, asyncio.TimeoutError) as err:
        raise StipsConnectionError(str(err)) from err
    try:
        sslobj = writer.get_extra_info("ssl_object")
        der = sslobj.getpeercert(binary_form=True) if sslobj is not None else None
        if not der:
            raise StipsConnectionError("the hub presented no certificate")
        return hashlib.sha256(der).hexdigest()
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except (OSError, ssl.SSLError):
            pass
        del reader


def _retry_seconds(value: Any) -> float:
    try:
        seconds = float(value)
    except (ValueError, TypeError, OverflowError):
        return 5.0
    return seconds if 0 < seconds <= 86400 else 5.0


def _result(status: int, data: Any, retry_after: float | None) -> dict[str, Any]:
    """The same answer rules for REST and for calls over the stream."""
    if 200 <= status < 300:
        return data if isinstance(data, dict) else {}
    err_obj = data.get("error", {}) if isinstance(data, dict) else {}
    if not isinstance(err_obj, dict):
        err_obj = {"code": str(err_obj)}
    code = err_obj.get("code", "UNKNOWN")
    message = err_obj.get("message", "")
    if status == 401:
        raise StipsAuthError(message or code)
    if status == 429:
        retry = retry_after if retry_after is not None else _retry_seconds(err_obj.get("retry_after", 1))
        raise StipsRateLimited(code, retry)
    raise StipsApiError(status, code, message)


async def _no_mutation_replay(request, handler):
    """Prevent aiohttp's automatic PUT retry after an uncertain disconnect."""
    try:
        return await handler(request)
    except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as err:
        raise StipsConnectionError("connection closed; command outcome is unknown") from err


class _NoStream(Exception):
    """The stream cannot carry this call right now; use REST instead."""


class StipsClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        *,
        tls: bool,
        fingerprint: str | None,
        token: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._session = session
        scheme = "https" if tls else "http"
        self._base = f"{scheme}://{host}:{port}{API}"
        self._ws_url = f"{'wss' if tls else 'ws'}://{host}:{port}{API}/stream"
        if tls:
            if not fingerprint:
                raise ValueError("a TLS hub needs a pinned fingerprint")
            self._ssl: Any = aiohttp.Fingerprint(bytes.fromhex(fingerprint))
        else:
            self._ssl = False
        self._token = token
        self._timeout_s = timeout
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        # The open stream, once the hub has said it takes calls on it.
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._calls_ok = False
        self._next_call = 1
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._send_lock = asyncio.Lock()

    @property
    def token(self) -> str | None:
        return self._token

    @property
    def calls_over_stream(self) -> bool:
        """True while requests travel over the open event stream."""
        return self._ws is not None and self._calls_ok and not self._ws.closed

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    async def request(self, method: str, path: str, body: dict[str, Any] | None = None,
                      params: dict[str, str] | None = None) -> dict[str, Any]:
        if self.calls_over_stream and not path.startswith(_REST_ONLY):
            try:
                return await self._call(method, path, body, params)
            except _NoStream:
                pass                     # nothing was sent: REST is safe
            except StipsConnectionError:
                if method.upper() != "GET":
                    raise  # the hub may already have executed the command
        return await self._rest(method, path, body, params)

    async def _rest(self, method: str, path: str, body: dict[str, Any] | None,
                    params: dict[str, str] | None) -> dict[str, Any]:
        # A disconnected mutation may already have executed (toggle, identify,
        # scene, Wi-Fi change). Only reads are safe to replay automatically.
        attempts = 2 if method.upper() == "GET" else 1
        for attempt in range(attempts):
            try:
                async with self._session.request(
                    method, f"{self._base}{path}", json=body, params=params,
                    headers=self._headers(), ssl=self._ssl, timeout=self._timeout,
                    allow_redirects=False,
                    middlewares=(_no_mutation_replay,) if method.upper() != "GET" else (),
                ) as resp:
                    text = await resp.text()
                    try:
                        data = json.loads(text) if text else {}
                    except ValueError as err:
                        raise StipsError(f"hub sent non-JSON ({resp.status})") from err
                    retry_after = resp.headers.get("Retry-After")
                    return _result(resp.status, data,
                                   _retry_seconds(retry_after) if retry_after is not None else None)
            except aiohttp.ServerFingerprintMismatch as err:
                raise StipsIdentityChanged(
                    "the hub's certificate changed; pair it again") from err
            except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as err:
                if attempt + 1 < attempts:
                    continue
                raise StipsConnectionError(str(err)) from err
            except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                raise StipsConnectionError(str(err)) from err
        raise StipsConnectionError("unreachable")   # pragma: no cover

    async def _call(self, method: str, path: str, body: dict[str, Any] | None,
                    params: dict[str, str] | None) -> dict[str, Any]:
        """One request over the open stream: a header line, a newline, the body."""
        ws = self._ws
        if ws is None or ws.closed:
            raise _NoStream()
        call_id = self._next_call
        self._next_call = 1 if self._next_call >= 2_000_000_000 else self._next_call + 1
        head: dict[str, Any] = {"call": call_id, "method": method, "path": f"{API}{path}"}
        if params:
            head["query"] = urlencode(params)
        frame = json.dumps(head, separators=(",", ":"))
        if body is not None:
            frame += "\n" + json.dumps(body, separators=(",", ":"))
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[call_id] = fut
        try:
            try:
                async with self._send_lock:
                    await ws.send_str(frame)
            except (ConnectionError, RuntimeError, aiohttp.ClientError) as err:
                raise StipsConnectionError("stream send failed; command outcome is unknown") from err
            try:
                msg = await asyncio.wait_for(fut, self._timeout_s)
            except asyncio.TimeoutError as err:
                # Sent, so it may have been carried out: never resend it.
                raise StipsConnectionError("the hub did not answer in time") from err
        finally:
            self._pending.pop(call_id, None)
        retry = msg.get("retry_after")
        return _result(int(msg.get("status", 500)), msg.get("body"),
                       _retry_seconds(retry) if retry is not None else None)

    def _answer(self, msg: dict[str, Any]) -> None:
        fut = self._pending.get(msg.get("call"))      # type: ignore[arg-type]
        if fut is not None and not fut.done():
            fut.set_result(msg)

    def _drop_stream(self) -> None:
        self._ws = None
        self._calls_ok = False
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(StipsConnectionError("the event stream closed"))
        self._pending.clear()

    # ------------------------------------------------------------ resources

    async def pair(self, secret: str, name: str) -> dict[str, Any]:
        """POST /auth/pair. Stores and returns the new token.

        A hub in owner-account mode (bench builds) takes "name:password" as the
        secret and answers with an owner session token."""
        data = await self.request("POST", "/auth/pair",
                                  {"secret": secret, "name": name, "role": "member"})
        self._token = data["token"]
        return data

    async def version(self) -> dict[str, Any]:
        return await self.request("GET", "/version")

    async def device_summaries(self) -> list[dict[str, Any]]:
        """Every device summary, following the list's paging."""
        summaries: list[dict[str, Any]] = []
        offset: int | None = 0
        while offset is not None:
            page = await self.request("GET", "/devices",
                                      params={"offset": str(offset), "limit": "64"})
            summaries.extend(page.get("devices", []))
            nxt = page.get("next")
            offset = nxt if isinstance(nxt, int) and nxt > offset else None
        return summaries

    async def devices(self) -> list[dict[str, Any]]:
        summaries = await self.device_summaries()
        return [await self.request("GET", f"/devices/{d['ieee']}") for d in summaries]

    async def alarm(self) -> dict[str, Any]:
        return await self.request("GET", "/security/alarm")

    async def network(self) -> dict[str, Any]:
        return await self.request("GET", "/network/health")

    async def newest_event(self) -> int:
        data = await self.request("GET", "/events", params={"limit": "1",
                                                              "since": "4294967295"})
        return int(data.get("newest", 0))

    async def set_capability(self, ieee: str, capability: str, endpoint: int,
                             value: int | float | bool) -> dict[str, Any]:
        return await self.request("PUT", f"/devices/{ieee}/capabilities/{capability}",
                                  {"value": value, "endpoint": endpoint})

    async def identify(self, ieee: str, seconds: int = 10) -> dict[str, Any]:
        return await self.request("POST", f"/devices/{ieee}/identify", {"seconds": seconds})

    async def set_mode(self, mode: str, code: str | None) -> dict[str, Any]:
        body: dict[str, Any] = {"mode": mode}
        if code:
            body["code"] = code
        return await self.request("PUT", "/security/mode", body)

    # ---------------------------------------------------------------- stream

    async def stream(self, since: int) -> AsyncIterator[dict[str, Any]]:
        """Yield event-stream messages, starting after `since`.

        The Authorization header on the upgrade request is checked by the hub
        before the handshake completes, with the same rules as REST. Answers to
        calls ({"type":"result"}) are consumed here and never yielded.
        """
        try:
            async with self._session.ws_connect(
                self._ws_url, headers=self._headers(), ssl=self._ssl, heartbeat=3,
                protocols=("stips.v1",),
            ) as ws:
                self._ws = ws
                async with self._send_lock:
                    await ws.send_json({"since": since})
                # Pongs alone do not prove that the hub accepted our cursor.
                deadline = asyncio.get_running_loop().time() + self._timeout_s
                subscribed = False
                while True:
                    if subscribed:
                        msg = await ws.receive()
                    else:
                        async with asyncio.timeout_at(deadline):
                            msg = await ws.receive()
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            data = json.loads(msg.data)
                        except ValueError:
                            continue
                        if not isinstance(data, dict):
                            continue
                        kind = data.get("type")
                        if kind == "result":
                            self._answer(data)
                            continue
                        if kind == "subscribed":
                            subscribed = True
                            self._calls_ok = bool(data.get("calls"))
                        yield data
                    elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING,
                                     aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
        except aiohttp.WSServerHandshakeError as err:
            if err.status == 429:
                delay = (err.headers or {}).get("Retry-After", "")
                raise StipsRateLimited("RATE_LIMITED", _retry_seconds(delay)) from err
            if err.status in (401, 403):
                raise StipsAuthError("stream refused") from err
            raise StipsConnectionError(str(err)) from err
        except aiohttp.ServerFingerprintMismatch as err:
            raise StipsIdentityChanged("the hub's certificate changed; pair it again") from err
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise StipsConnectionError(str(err)) from err
        finally:
            self._drop_stream()
