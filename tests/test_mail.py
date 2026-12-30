"""Unit tests for workflow.mail (MailProvider interface and ResendMailProvider)."""

from unittest.mock import MagicMock, patch

import pytest

from config import Config
from workflow.mail import MailProvider, ResendMailProvider


def test_resend_provider_implements_mail_provider_and_sends_otp_via_starttls(monkeypatch):
    assert issubclass(ResendMailProvider, MailProvider)

    cfg = Config(
        app_env="production",
        resend_api_key="re_test_key_123",
        resend_smtp_host="smtp.resend.com",
        resend_smtp_port=587,
        resend_smtp_user="resend",
        resend_from_email="auth@catazo.example",
        smtp_use_tls=True,
        smtp_from_name="Catazo",
    )
    monkeypatch.setattr("workflow.mail.resend_provider.get_config", lambda env_file=None: cfg)

    mock_server = MagicMock()
    mock_smtp_cls = MagicMock()
    mock_smtp_cls.return_value.__enter__.return_value = mock_server

    with patch("workflow.mail.resend_provider.smtplib.SMTP", mock_smtp_cls):
        provider = ResendMailProvider()
        assert provider.is_configured() is True
        delivery = provider.send_otp("user@example.com", "482910", expire_minutes=10)

    assert delivery == "resend_smtp"
    mock_smtp_cls.assert_called_once_with("smtp.resend.com", 587, timeout=15)
    mock_server.starttls.assert_called_once()
    mock_server.login.assert_called_once_with("resend", "re_test_key_123")
    sent_msg = mock_server.send_message.call_args.args[0]
    assert sent_msg["To"] == "user@example.com"
    assert "482910" in sent_msg["Subject"]
    assert "auth@catazo.example" in sent_msg["From"]


def test_resend_provider_uses_ssl_on_port_465_and_handles_missing_key(monkeypatch):
    ssl_cfg = Config(
        app_env="production",
        resend_api_key="re_ssl_key",
        resend_smtp_host="smtp.resend.com",
        resend_smtp_port=465,
        resend_smtp_user="resend",
        resend_from_email="auth@catazo.example",
    )
    monkeypatch.setattr("workflow.mail.resend_provider.get_config", lambda env_file=None: ssl_cfg)

    mock_server = MagicMock()
    mock_ssl_cls = MagicMock()
    mock_ssl_cls.return_value.__enter__.return_value = mock_server

    with patch("workflow.mail.resend_provider.smtplib.SMTP_SSL", mock_ssl_cls):
        provider = ResendMailProvider()
        assert provider.send_invite("bob@example.com", "Studio <A>", "owner@example.com", "https://app.example/login") is True

    mock_ssl_cls.assert_called_once_with("smtp.resend.com", 465, timeout=15)
    mock_server.login.assert_called_once_with("resend", "re_ssl_key")

    # Missing key in development falls back to console; in production raises RuntimeError
    dev_cfg = Config(app_env="development", resend_api_key="", smtp_password="")
    monkeypatch.setattr("workflow.mail.resend_provider.get_config", lambda env_file=None: dev_cfg)
    assert ResendMailProvider().send_otp("dev@example.com", "123456") == "console"
    assert ResendMailProvider().send_invite("dev@example.com", "Studio", "a@b.com", "http://localhost/login") is False

    prod_missing_cfg = Config(app_env="production", resend_api_key="", smtp_password="")
    monkeypatch.setattr("workflow.mail.resend_provider.get_config", lambda env_file=None: prod_missing_cfg)
    with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
        ResendMailProvider().send_otp("prod@example.com", "123456")
