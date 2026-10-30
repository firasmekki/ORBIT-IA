"""Individual IMAP mailbox transport. Deliberately has no write operations.

All network destinations are resolved once and checked before connecting. The
socket is opened to that checked address (preventing DNS rebinding), while TLS
still verifies the original hostname.

User values never become IMAP syntax: control characters are refused, and
search values are sent as length-prefixed literals (`{n}`), so a value is
always data, never a command. `ReadOnlyIMAP4` additionally refuses, before
anything is sent, every command outside the read-only allow-list.
"""
from __future__ import annotations

import imaplib
import ipaddress
import re
import socket
import ssl
import unicodedata
from email import message_from_bytes
from email.header import decode_header, make_header
from email.utils import parseaddr

from app.core.config import get_settings

TIMEOUT = 8
MAX_MESSAGE_BYTES = 1_000_000
MAX_TEXT = 200
MAX_SENDER = 254
HEADER_FETCH = "(UID BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])"
BODY_FETCH = f"(UID BODY.PEEK[]<0.{MAX_MESSAGE_BYTES}>)"
_UID_TEXT = re.compile(r"[1-9][0-9]{0,9}")
_UID_BYTES = re.compile(rb"[1-9][0-9]{0,9}")
_UID_MAX = 4_294_967_295  # RFC 3501: uniqueid = nz-number, 32-bit unsigned
_SEARCH_LINE = re.compile(rb"[0-9]+(?: [0-9]+)* ?")  # one trailing space tolerated


def valid_uid(value) -> bool:
    """A single IMAP UID: ASCII digits only, non-zero, no leading zero, 32-bit.

    Checked on the raw bytes a server returned (no decoding that could drop
    or reinterpret characters) or on the str a caller passed. Unicode digits,
    signs, ranges ("1:*"), lists ("7,9"), spaces, control characters and
    empty values are all refused.
    """
    if isinstance(value, (bytes, bytearray)):
        if not _UID_BYTES.fullmatch(bytes(value)):
            return False
        number = int(bytes(value))
    elif isinstance(value, str):
        if not _UID_TEXT.fullmatch(value):
            return False
        number = int(value)
    else:
        return False
    return number <= _UID_MAX
_SEARCH_KEYS = {"FROM", "TEXT"}
# Commands the transport may send. UID is limited to SEARCH and FETCH below.
_ALLOWED_COMMANDS = {"CAPABILITY", "LOGIN", "STARTTLS", "EXAMINE", "LOGOUT", "NOOP", "UID"}


class MailboxError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def safe_value(value, max_length: int) -> str:
    """Return a value usable as IMAP data, or refuse it - never rewrite it.

    Refuses control characters (CR, LF, NUL, C0/C1, DEL), line/paragraph
    separators, surrogates and unassigned code points.
    """
    if not isinstance(value, str) or len(value) > max_length:
        raise MailboxError("invalid_request")
    for char in value:
        if unicodedata.category(char) in ("Cc", "Cs", "Cn", "Zl", "Zp"):
            raise MailboxError("invalid_request")
    return value


def _forbidden_bytes(value) -> bool:
    data = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8", "surrogatepass")
    return any(byte in data for byte in (b"\r", b"\n", b"\x00"))


def resolve_allowed(host: str, port: int) -> list[str]:
    host = host.strip().rstrip(".").lower()
    if not host or len(host) > 253 or any(c in host for c in "/\\@\x00"):
        raise MailboxError("invalid_host")
    if port not in (993, 143):
        raise MailboxError("invalid_port")
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = sorted({answer[4][0] for answer in answers})
        allowed_hosts = {x.strip().lower().rstrip(".") for x in get_settings().imap_internal_allowed_hosts.split(",") if x.strip()}
        if not addresses:
            raise ValueError
        for address in addresses:
            ip = ipaddress.ip_address(address.split("%", 1)[0])
            if not ip.is_global and host not in allowed_hosts:
                raise MailboxError("host_blocked")
        return addresses
    except MailboxError:
        raise
    except (OSError, ValueError):
        raise MailboxError("host_unavailable") from None


class ReadOnlyIMAP4(imaplib.IMAP4):
    """Refuses, before sending, any command that is not a read-only one."""

    def _command(self, name, *args):
        try:
            self._check_read_only(name, args)
        except MailboxError:
            # imaplib stages a literal (APPEND, our searches) before calling
            # _command: drop it, or the next allowed command would carry it.
            self.literal = None
            raise
        return super()._command(name, *args)

    def _check_read_only(self, name, args):
        command = str(name).upper()
        if command not in _ALLOWED_COMMANDS:
            raise MailboxError("command_blocked")
        literal = self.literal
        if command == "EXAMINE" and args != ("INBOX",):
            raise MailboxError("command_blocked")
        if command == "UID":
            sub = str(args[0]).upper() if args else ""
            if sub == "FETCH":
                if len(args) != 3 or not valid_uid(args[1]) or args[2] not in (HEADER_FETCH, BODY_FETCH):
                    raise MailboxError("command_blocked")
            elif sub == "SEARCH":
                rest = [str(a).upper() for a in args[1:]]
                if rest[:2] == ["CHARSET", "UTF-8"]:
                    rest = rest[2:]
                if rest == ["ALL"]:
                    if literal is not None:
                        raise MailboxError("command_blocked")
                elif not (len(rest) == 1 and rest[0] in _SEARCH_KEYS and isinstance(literal, bytes)):
                    raise MailboxError("command_blocked")
            else:
                raise MailboxError("command_blocked")
        if any(_forbidden_bytes(arg) for arg in args) or (literal is not None and (
                not isinstance(literal, bytes) or _forbidden_bytes(literal))):
            raise MailboxError("command_blocked")


class PinnedIMAP4(ReadOnlyIMAP4):
    def __init__(self, host: str, port: int, addresses: list[str], *, implicit_tls: bool):
        self._addresses = addresses
        self._implicit_tls = implicit_tls
        self.ssl_context = ssl.create_default_context()
        super().__init__(host, port, timeout=TIMEOUT)
        if not implicit_tls:
            try:
                typ, _ = self.starttls(ssl_context=self.ssl_context)
            except (imaplib.IMAP4.error, ssl.SSLError, OSError):
                try: self.logout()
                except Exception: pass
                raise MailboxError("tls_failed") from None
            if typ != "OK":
                self.logout()
                raise MailboxError("tls_failed")

    def open(self, host: str = "", port: int = imaplib.IMAP4_PORT, timeout: float | None = None):
        self.host, self.port = host, port
        last_error = None
        for address in self._addresses:
            try:
                sock = socket.create_connection((address, port), timeout or TIMEOUT)
                sock.settimeout(timeout or TIMEOUT)
                if self._implicit_tls:
                    sock = self.ssl_context.wrap_socket(sock, server_hostname=host)
                self.sock = sock
                self.file = self.sock.makefile("rb")
                return
            except (OSError, ssl.SSLError) as exc:
                last_error = exc
        raise MailboxError("tls_failed" if isinstance(last_error, ssl.SSLError) else "network_error")


def connect(host: str, port: int, username: str, password: str, tls_mode: str | None = None):
    tls_mode = tls_mode or ("implicit_tls" if port == 993 else "starttls")
    if (tls_mode, port) not in (("implicit_tls", 993), ("starttls", 143)):
        raise MailboxError("invalid_port")
    safe_value(username, 320)
    safe_value(password, 500)
    addresses = resolve_allowed(host, port)
    try:
        client = PinnedIMAP4(host, port, addresses, implicit_tls=(tls_mode == "implicit_tls"))
        try:
            # imaplib quotes the password but not the user name: quote both.
            client.login(client._quote(username), password)
        except imaplib.IMAP4.error:
            try: client.logout()
            except Exception: pass
            raise MailboxError("authentication_failed") from None
        return client
    except MailboxError:
        raise
    except ssl.SSLError:
        raise MailboxError("tls_failed") from None
    except (imaplib.IMAP4.error, OSError, TimeoutError):
        raise MailboxError("network_error") from None


def _decode(value: str | None) -> str:
    try:
        return str(make_header(decode_header(value or "")))[:2000]
    except (UnicodeError, ValueError):
        return (value or "")[:2000]


def _uid_search(client, key: str | None, value: str | None) -> set[bytes]:
    """One criterion per command. The value is a literal, never command text."""
    if key is None:
        client.literal = None
        typ, data = client.uid("SEARCH", "ALL")
    else:
        if key not in _SEARCH_KEYS:
            raise MailboxError("invalid_request")
        payload = value.encode("utf-8")
        charset = () if payload.isascii() else ("CHARSET", "UTF-8")
        client.literal = payload
        try:
            typ, data = client.uid("SEARCH", *charset, key)
        finally:
            client.literal = None
    if typ != "OK":
        if b"BADCHARSET" in b" ".join(x for x in (data or []) if isinstance(x, bytes)).upper():
            raise MailboxError("charset_unsupported")
        raise MailboxError("search_failed")
    uids = set()
    for line in data or []:
        if line is None or line == b"":
            continue  # "* SEARCH" with no match
        # Exactly "uid( uid)*": a server value we did not expect is never
        # forwarded, re-split or partially used in a later FETCH.
        if not isinstance(line, bytes) or not _SEARCH_LINE.fullmatch(line):
            raise MailboxError("search_failed")
        for uid in line.rstrip(b" ").split(b" "):
            if not valid_uid(uid):
                raise MailboxError("search_failed")
            uids.add(uid)
    return uids


def search(host: str, port: int, username: str, password: str, *, tls_mode: str | None = None, text: str = "", sender: str = "", limit: int = 20):
    text = safe_value(text or "", MAX_TEXT)
    sender = safe_value(sender or "", MAX_SENDER)
    criteria = [(key, value) for key, value in (("FROM", sender), ("TEXT", text)) if value]
    client = connect(host, port, username, password, tls_mode)
    try:
        typ, _ = client.select("INBOX", readonly=True)  # EXAMINE, never SELECT writable
        if typ != "OK":
            raise MailboxError("mailbox_unavailable")
        found = None
        for key, value in criteria or [(None, None)]:
            uids = _uid_search(client, key, value)
            found = uids if found is None else found & uids
        ordered = sorted(found or (), key=int)[-max(1, min(limit, 25)):]
        items = []
        for uid in reversed(ordered):
            typ, rows = client.uid("FETCH", uid.decode("ascii"), HEADER_FETCH)
            raw = next((row[1] for row in (rows or []) if isinstance(row, tuple)), b"")
            msg = message_from_bytes(raw)
            items.append({"uid": uid.decode("ascii"), "subject": _decode(msg.get("Subject")),
                          "from": parseaddr(_decode(msg.get("From")))[1], "to": _decode(msg.get("To")),
                          "date": _decode(msg.get("Date"))})
        return items
    except MailboxError:
        raise
    except (imaplib.IMAP4.error, OSError, ssl.SSLError, TimeoutError):
        raise MailboxError("network_error") from None
    finally:
        try: client.logout()
        except Exception: pass


def read(host: str, port: int, username: str, password: str, uid: str, tls_mode: str | None = None):
    if not isinstance(uid, str) or not valid_uid(uid):
        raise MailboxError("invalid_request")
    client = connect(host, port, username, password, tls_mode)
    try:
        typ, _ = client.select("INBOX", readonly=True)
        if typ != "OK": raise MailboxError("mailbox_unavailable")
        typ, rows = client.uid("FETCH", uid, BODY_FETCH)
        raw = next((row[1] for row in (rows or []) if isinstance(row, tuple)), b"")
        if typ != "OK" or not raw: raise MailboxError("message_not_found")
        msg = message_from_bytes(raw)
        body = ""
        parts = msg.walk() if msg.is_multipart() else [msg]
        for part in parts:
            if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                payload = part.get_payload(decode=True) or b""
                try:
                    body = payload.decode(part.get_content_charset() or "utf-8", "replace")[:6000]
                except LookupError:  # unknown charset name declared by the message
                    body = payload.decode("utf-8", "replace")[:6000]
                break
        return {"uid": uid, "subject": _decode(msg.get("Subject")), "from": _decode(msg.get("From")),
                "to": _decode(msg.get("To")), "date": _decode(msg.get("Date")), "body": body}
    except MailboxError:
        raise
    except (imaplib.IMAP4.error, OSError, ssl.SSLError, TimeoutError):
        raise MailboxError("network_error") from None
    finally:
        try: client.logout()
        except Exception: pass
