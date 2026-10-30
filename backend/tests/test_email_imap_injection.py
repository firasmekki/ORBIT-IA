"""IMAP command injection and read-only transport, against a fake local IMAP
server that records every command line and literal it really receives.

No real mailbox is contacted: the server listens on 127.0.0.1 and the
production connector (connect -> PinnedIMAP4 -> ReadOnlyIMAP4) is used as is,
only its socket is opened in plain text to that fake server.
"""
import imaplib
import socket
import threading
from email.header import Header

import pytest

from app.connectivity.email_accounts import imap, service
from app.connectivity.email_accounts.errors import EmailProviderError
from app.routers.email_accounts import IMAPReadIn, IMAPSearchIn

READ_ONLY = {"CAPABILITY", "LOGIN", "EXAMINE", "UID SEARCH", "UID FETCH", "LOGOUT"}
WRITE_COMMANDS = {"STORE", "EXPUNGE", "DELETE", "MOVE", "APPEND", "COPY", "SELECT", "CREATE", "RENAME", "UID STORE",
                  "UID MOVE", "UID COPY", "UID EXPUNGE"}


def _message(sender: str, subject: str, body: str) -> bytes:
    return (f"From: {sender}\r\nTo: owner@example.test\r\nSubject: {Header(subject, 'utf-8').encode()}\r\n"
            "Date: Thu, 29 Oct 2026 09:00:00 +0000\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n").encode() + body.encode()


MAILBOX = {
    "7": _message("Alice <alice@example.test>", "Réunion budget", "Ordre du jour de la réunion budget."),
    "9": _message("Bob <bob@example.test>", "Point d'équipe", "Note de l'équipe : Zoë 日本語 a validé."),
}


class FakeIMAPServer:
    """Records (command, arguments, literal) for every command it receives."""

    def __init__(self):
        self.commands: list[tuple[str, str, bytes | None]] = []
        self.connections = 0
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def names(self) -> set[str]:
        return {name for name, _args, _literal in self.commands}

    def _serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._session, args=(conn,), daemon=True).start()

    def _session(self, conn):
        stream = conn.makefile("rb")
        send = lambda text: conn.sendall(text if isinstance(text, bytes) else text.encode())  # noqa: E731
        send("* OK [CAPABILITY IMAP4rev1] fake server ready\r\n")
        try:
            while True:
                line = stream.readline()
                if not line:
                    return
                literal = None
                text = line.decode("latin-1").rstrip("\r\n")
                if text.endswith("}") and "{" in text:
                    size = int(text[text.rindex("{") + 1:-1])
                    send("+ Ready for literal\r\n")
                    literal = stream.read(size)
                    text = text[:text.rindex("{")].rstrip()
                    stream.readline()  # rest of the command line after the literal
                parts = text.split(" ")
                tag = parts[0]
                name = " ".join(parts[1:3]).upper() if len(parts) > 1 and parts[1].upper() == "UID" else (parts[1].upper() if len(parts) > 1 else "")
                args = " ".join(parts[3:] if name.startswith("UID ") else parts[2:])
                self.commands.append((name, args, literal))
                if name == "CAPABILITY":
                    send(f"* CAPABILITY IMAP4rev1\r\n{tag} OK done\r\n")
                elif name in ("LOGIN", "NOOP"):
                    send(f"{tag} OK done\r\n")
                elif name == "EXAMINE":
                    send(f"* 2 EXISTS\r\n{tag} OK [READ-ONLY] done\r\n")
                elif name == "UID SEARCH":
                    key = args.split(" ")[-1].upper()
                    value = (literal or b"").decode("utf-8").lower()
                    hits = [uid for uid, raw in MAILBOX.items() if key == "ALL" or (
                        key == "FROM" and value in raw.decode("utf-8", "replace").split("\r\n")[0].lower()) or (
                        key == "TEXT" and value in raw.decode("utf-8", "replace").lower()
                        or key == "TEXT" and value in _decoded_subject(raw).lower())]
                    send(f"* SEARCH {' '.join(hits)}\r\n{tag} OK done\r\n")
                elif name == "UID FETCH":
                    uid = args.split(" ")[0]
                    raw = MAILBOX.get(uid, b"")
                    item = "BODY[]<0>" if "BODY.PEEK[]" in args else "BODY[HEADER.FIELDS (FROM TO SUBJECT DATE)]"
                    payload = raw if "BODY.PEEK[]" in args else raw.split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                    send(f"* 1 FETCH (UID {uid} {item} {{{len(payload)}}}\r\n".encode() + payload + f")\r\n{tag} OK done\r\n".encode())
                elif name == "LOGOUT":
                    send(f"* BYE\r\n{tag} OK done\r\n")
                    return
                else:
                    send(f"{tag} BAD not supported by the fake server\r\n")
        finally:
            conn.close()

    def close(self):
        self.listener.close()


def _decoded_subject(raw: bytes) -> str:
    from email import message_from_bytes
    from email.header import decode_header, make_header
    return str(make_header(decode_header(message_from_bytes(raw).get("Subject", ""))))


@pytest.fixture
def server(monkeypatch):
    fake = FakeIMAPServer()

    class PlainPinnedIMAP4(imap.PinnedIMAP4):
        """The production class, with its socket opened in plain text to the fake server."""

        def open(self, host="", port=993, timeout=None):
            self.host, self.port = host, port
            self.sock = socket.create_connection(("127.0.0.1", fake.port), timeout or imap.TIMEOUT)
            self.file = self.sock.makefile("rb")

    monkeypatch.setattr(imap, "PinnedIMAP4", PlainPinnedIMAP4)
    monkeypatch.setattr(imap, "resolve_allowed", lambda host, port: ["127.0.0.1"])
    yield fake
    fake.close()


INJECTIONS = [
    "x\r\nA1 UID STORE 1:* +FLAGS (\\Deleted)\r\nA2 EXPUNGE",
    "x\nA1 EXPUNGE",
    "x\rA1 DELETE INBOX",
    "x\x00A1 EXPUNGE",
    "x\r\nA1 SELECT INBOX\r\nA2 STORE 1:* +FLAGS (\\Deleted)\r\nA3 EXPUNGE\r\nA4 DELETE INBOX\r\n"
    "A5 MOVE 1:* Trash\r\nA6 APPEND INBOX {3}\r\nA7 COPY 1:* Archive",
    "facture A1 EXPUNGE",
    "facture\x1b[2J",
    "\x7f",
]


@pytest.mark.parametrize("field", ["text", "sender"])
@pytest.mark.parametrize("value", INJECTIONS)
def test_control_characters_are_refused_before_any_connection(server, field, value):
    with pytest.raises(imap.MailboxError, match="invalid_request"):
        imap.search("imap.example.test", 993, "owner", "app-password", tls_mode="implicit_tls", **{field: value})
    assert server.connections == 0, "a refused value never reaches the IMAP server"
    assert server.commands == []


@pytest.mark.parametrize("value", INJECTIONS)
def test_service_refuses_malformed_values_without_the_api(value):
    # Called directly, as the chat turn does - no Pydantic model in front.
    for field in ("text", "sender"):
        with pytest.raises(EmailProviderError) as error:
            service.imap_search(None, "unused", "unused", **{field: value})
        assert error.value.code == "imap_invalid_request"


@pytest.mark.parametrize("value", INJECTIONS)
def test_api_models_refuse_control_characters(value):
    for field in ("text", "sender"):
        with pytest.raises(ValueError):
            IMAPSearchIn(**{field: value})
    with pytest.raises(ValueError):
        IMAPReadIn(uid="7\r\nA1 EXPUNGE")
    with pytest.raises(ValueError):
        IMAPReadIn(uid="٣")  # a Unicode digit is not an IMAP UID


@pytest.mark.parametrize("text,sender,expected", [
    ("réunion budget", "", ["7"]),
    ("l'équipe", "", ["9"]),
    ("Zoë 日本語", "", ["9"]),
    ("budget", "alice@example.test", ["7"]),
    ("", "bob@example.test", ["9"]),
    ("Ordre du jour", "", ["7"]),
])
def test_legitimate_searches_are_sent_as_literals_and_work(server, text, sender, expected):
    found = imap.search("imap.example.test", 993, "owner", "app-password", tls_mode="implicit_tls",
                        text=text, sender=sender)
    assert [hit["uid"] for hit in found] == expected
    searches = [(args, literal) for name, args, literal in server.commands if name == "UID SEARCH"]
    for value in (sender, text):
        if not value:
            continue
        sent = [(args, literal) for args, literal in searches if literal == value.encode("utf-8")]
        assert sent, "the value travels as a length-prefixed literal, byte for byte"
        args, _ = sent[0]
        assert value not in args, "the value is never part of the command line itself"
        assert args.startswith("CHARSET UTF-8") == (not value.isascii())
    assert server.names() <= READ_ONLY
    assert "EXAMINE" in server.names()
    assert all("BODY.PEEK[" in args for name, args, _ in server.commands if name == "UID FETCH")


def test_read_uses_examine_and_body_peek_only(server):
    message = imap.read("imap.example.test", 993, "owner", "app-password", "9", "implicit_tls")
    assert "Zoë" in message["body"]
    assert server.names() <= READ_ONLY
    fetches = [args for name, args, _ in server.commands if name == "UID FETCH"]
    assert fetches == [f"9 {imap.BODY_FETCH}"]
    assert not any("BODY[" in args.replace("BODY.PEEK[", "") for args in fetches), "never a fetch that sets \\Seen"


@pytest.mark.parametrize("call", [
    lambda c: c.uid("STORE", "1:*", "+FLAGS", "(\\Deleted)"),
    lambda c: c.uid("COPY", "1:*", "Archive"),
    lambda c: c.uid("MOVE", "1:*", "Trash"),
    lambda c: c.uid("EXPUNGE", "1:*"),
    lambda c: c.uid("FETCH", "1", "(BODY[])"),  # would set \Seen
    lambda c: c.uid("FETCH", "1:*", imap.BODY_FETCH),
    lambda c: c.uid("SEARCH", "TEXT", '"x"'),  # a value outside a literal
    lambda c: c.uid("SEARCH", "TEXT", '"x\r\nA1 EXPUNGE"'),
    lambda c: c.store("1:*", "+FLAGS", "(\\Deleted)"),
    lambda c: c.expunge(),
    lambda c: c.delete("INBOX"),
    lambda c: c.copy("1:*", "Archive"),
    lambda c: c.append("INBOX", None, None, b"Subject: x\r\n\r\nx"),
    lambda c: c.create("New"),
    lambda c: c.rename("INBOX", "Old"),
    lambda c: c.select("INBOX"),  # writable SELECT
    lambda c: c.select("Archive", readonly=True),
    lambda c: c._simple_command("MOVE", "1:*", "Trash"),
])
def test_transport_refuses_every_write_or_unexpected_command_before_sending(server, call):
    client = imap.connect("imap.example.test", 993, "owner", "app-password", "implicit_tls")
    try:
        before = list(server.commands)
        # The read-only guard refuses it (command_blocked); a command imaplib
        # itself does not know is refused by imaplib first. Either way: nothing sent.
        with pytest.raises((imap.MailboxError, imaplib.IMAP4.error)) as refused:
            call(client)
        if isinstance(refused.value, imap.MailboxError):
            assert refused.value.code == "command_blocked"
        assert server.commands == before, "nothing was sent for the refused command"
    finally:
        client.logout()
    assert not server.names() & WRITE_COMMANDS


def test_login_values_with_control_characters_are_refused(server):
    for username, password in (("owner\r\nA1 EXPUNGE", "p"), ("owner", "p\r\nA1 EXPUNGE"), ("owner\x00", "p")):
        with pytest.raises(imap.MailboxError, match="invalid_request"):
            imap.connect("imap.example.test", 993, username, password, "implicit_tls")
    assert server.connections == 0


MALFORMED_SEARCH_REPLIES = {
    "range": b"* SEARCH 7 1:*",
    "list": b"* SEARCH 7,9",
    "non_ascii_byte": b"* SEARCH 7\xe9",
    "latin1_letters": b"* SEARCH 7 \xc3\xa9",
    "arabic_indic_digit": "* SEARCH ٣".encode("utf-8"),
    "fullwidth_digit": "* SEARCH ７".encode("utf-8"),
    "zero": b"* SEARCH 0",
    "leading_zero": b"* SEARCH 07",
    "too_large": b"* SEARCH 4294967296",
    "signed": b"* SEARCH +7",
    "negative": b"* SEARCH -7",
    "control_char": b"* SEARCH 7\x01",
    "vertical_tab": b"* SEARCH 7\x0b9",
    "tab": b"* SEARCH 7\t9",
    "double_space": b"* SEARCH 7  9",
    "nul": b"* SEARCH 7\x00",
    "letters": b"* SEARCH abc",
    "parenthesis": b"* SEARCH (7)",
    "quoted": b'* SEARCH "7"',
}


@pytest.mark.parametrize("reply", list(MALFORMED_SEARCH_REPLIES.values()), ids=list(MALFORMED_SEARCH_REPLIES))
def test_malformed_server_uids_are_rejected_before_any_fetch(server, monkeypatch, reply):
    """A hostile or broken server answering SEARCH with anything but plain
    UIDs cannot make the connector send a value back inside a FETCH."""
    monkeypatch.setattr(FakeIMAPServer, "_session", _hostile_session(reply))
    with pytest.raises(imap.MailboxError, match="search_failed|network_error"):
        imap.search("imap.example.test", 993, "owner", "app-password", tls_mode="implicit_tls", text="budget")
    assert not any(name == "UID FETCH" for name, _args, _l in server.commands)


@pytest.mark.parametrize("reply,expected", [
    (b"* SEARCH", []),            # empty result: no FETCH at all
    (b"* SEARCH ", []),
    (b"* SEARCH 7", ["7"]),
    (b"* SEARCH 7 9 ", ["9", "7"]),  # one trailing space is tolerated
    (b"* SEARCH 4294967295", ["4294967295"]),
])
def test_well_formed_server_uids_are_accepted(server, monkeypatch, reply, expected):
    monkeypatch.setattr(FakeIMAPServer, "_session", _hostile_session(reply))
    found = imap.search("imap.example.test", 993, "owner", "app-password", tls_mode="implicit_tls", text="budget")
    assert [hit["uid"] for hit in found] == expected
    fetched = [args.split(" ")[3] for name, args, _l in server.commands if name == "UID FETCH"]
    assert sorted(fetched) == sorted(expected)


@pytest.mark.parametrize("uid", ["", "0", "07", "4294967296", "٣", "７", "7\r\n", "7 8", "1:*", "+7", "7\x00", b"7", None, 7])
def test_caller_uids_are_validated_strictly(uid):
    assert imap.valid_uid(uid) is False or uid == b"7"
    if not isinstance(uid, bytes):
        with pytest.raises(imap.MailboxError, match="invalid_request"):
            imap.read("imap.example.test", 993, "owner", "app-password", uid)


def _hostile_session(search_reply: bytes):
    def hostile(self, conn):
        stream = conn.makefile("rb")
        conn.sendall(b"* OK ready\r\n")
        while True:
            line = stream.readline()
            if not line:
                return
            text = line.decode("latin-1").rstrip("\r\n")
            if text.endswith("}"):
                conn.sendall(b"+ go\r\n")
                stream.read(int(text[text.rindex("{") + 1:-1]))
                stream.readline()
            tag, name = text.split(" ")[0], " ".join(text.split(" ")[1:3]).upper()
            self.commands.append((name, text, None))
            if name.startswith("CAPABILITY"):
                conn.sendall(f"* CAPABILITY IMAP4rev1\r\n{tag} OK done\r\n".encode())
            elif name.startswith("UID SEARCH"):
                conn.sendall(search_reply + f"\r\n{tag} OK done\r\n".encode())
            elif name.startswith("UID FETCH"):
                uid = text.split(" ")[3]
                header = b"From: a@example.test\r\nSubject: ok\r\n\r\n"
                conn.sendall(f"* 1 FETCH (UID {uid} BODY[HEADER.FIELDS (FROM TO SUBJECT DATE)] {{{len(header)}}}\r\n".encode()
                             + header + f")\r\n{tag} OK done\r\n".encode())
            elif name.startswith("LOGOUT"):
                conn.sendall(f"* BYE\r\n{tag} OK done\r\n".encode())
                return
            elif name.startswith("EXAMINE"):
                conn.sendall(f"* 2 EXISTS\r\n{tag} OK done\r\n".encode())
            else:
                conn.sendall(f"{tag} OK done\r\n".encode())
    return hostile


def test_unicode_search_errors_are_not_reported_as_token_errors(monkeypatch):
    """An encoding or charset problem is an IMAP search error, never 'token_unreadable'."""
    from types import SimpleNamespace

    conn = SimpleNamespace(provider="imap", is_enabled=True, id="c", user_id="u", secret_ciphertext="x")
    monkeypatch.setattr(service, "get_owned", lambda *_a, **_k: conn)
    monkeypatch.setattr(service.crypto, "context", lambda *_a, **_k: "synthetic-context")
    monkeypatch.setattr(service.crypto, "decrypt", lambda *_a, **_k: {
        "host": "imap.example.test", "port": 993, "username": "u", "password": "p", "tls_mode": "implicit_tls"})

    def charset_refused(*_a, **_k):
        raise imap.MailboxError("charset_unsupported")
    monkeypatch.setattr(imap, "search", charset_refused)
    with pytest.raises(EmailProviderError) as error:
        service.imap_search(None, "u", "c", text="réunion")
    assert error.value.code == "imap_charset_unsupported"

    def encoding_failure(*_a, **_k):
        raise UnicodeEncodeError("ascii", "é", 0, 1, "synthetic")
    monkeypatch.setattr(imap, "search", encoding_failure)
    with pytest.raises(EmailProviderError) as error:
        service.imap_search(None, "u", "c", text="réunion")
    assert error.value.code == "imap_invalid_request"
