"""IMAP transport checks use fake server behavior; no mailbox is contacted."""
import socket

import pytest

from app.connectivity.email_accounts import imap


def test_private_dns_answers_are_blocked_by_default(monkeypatch):
    monkeypatch.setattr(imap.socket, "getaddrinfo", lambda *_a, **_k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 993)),
    ])
    with pytest.raises(imap.MailboxError, match="host_blocked"):
        imap.resolve_allowed("mail.example.test", 993)


def test_mixed_public_and_private_answers_are_blocked(monkeypatch):
    monkeypatch.setattr(imap.socket, "getaddrinfo", lambda *_a, **_k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 993)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 993)),
    ])
    with pytest.raises(imap.MailboxError, match="host_blocked"):
        imap.resolve_allowed("mail.example.test", 993)


def test_imap_search_and_read_use_only_examine_and_peek(monkeypatch):
    commands = []

    class FakeClient:
        def select(self, mailbox, readonly=False):
            commands.append(("select", mailbox, readonly))
            return "OK", [b"1"]

        def uid(self, command, *args):
            commands.append((command.lower(), *args))
            if command == "SEARCH":
                return "OK", [b"7"]
            if "HEADER.FIELDS" in str(args):
                return "OK", [(b"header", b"From: sender@example.test\r\nSubject: Test\r\n\r\n")]
            return "OK", [(b"body", b"Subject: Test\r\nContent-Type: text/plain\r\n\r\nRead only\r\n")]

        def logout(self):
            commands.append(("logout",))

    monkeypatch.setattr(imap, "connect", lambda *_a, **_k: FakeClient())
    found = imap.search("imap.example.test", 993, "u", "p", sender="sender@example.test")
    assert found[0]["uid"] == "7"
    message = imap.read("imap.example.test", 993, "u", "p", "7")
    assert message["body"].strip() == "Read only"
    assert ("select", "INBOX", True) in commands
    assert any(call[0] == "fetch" and "BODY.PEEK[]" in str(call) for call in commands)
    assert any(call[0] == "fetch" and "BODY.PEEK[HEADER.FIELDS" in str(call) for call in commands)
    assert not {"store", "copy", "move", "expunge", "append", "smtp"} & {str(c[0]) for c in commands}


def test_tls_mode_must_match_secure_port(monkeypatch):
    with pytest.raises(imap.MailboxError, match="invalid_port"):
        imap.connect("imap.example.test", 143, "u", "p", "implicit_tls")
