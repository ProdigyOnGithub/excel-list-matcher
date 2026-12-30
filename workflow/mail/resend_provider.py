"""Resend SMTP implementation of the MailProvider interface."""

from email.message import EmailMessage
import html
import logging
import smtplib
from typing import Optional

from config import get_config
from workflow.mail.interface import MailProvider


class ResendMailProvider(MailProvider):
    """
    Sends transactional OTP and workspace invite emails through Resend's SMTP API.

    Resend SMTP defaults:
        - Host: ``smtp.resend.com``
        - Port: ``587`` (STARTTLS) or ``465`` (SSL/TLS)
        - Username: ``resend``
        - Password: ``RESEND_API_KEY``
    """

    DEFAULT_HOST = "smtp.resend.com"
    DEFAULT_PORT = 587
    DEFAULT_USER = "resend"
    DEFAULT_FROM_EMAIL = "onboarding@resend.dev"

    logger = logging.getLogger("catazo.mail.resend")

    def __init__(
        self,
        api_key: Optional[str] = None,
        host: Optional[str] = None,
        port: Optional[int] = None,
        username: Optional[str] = None,
        use_tls: Optional[bool] = None,
        from_email: Optional[str] = None,
        from_name: Optional[str] = None,
        timeout: int = 15,
    ) -> None:
        self._api_key = api_key
        self._host = host
        self._port = port
        self._username = username
        self._use_tls = use_tls
        self._from_email = from_email
        self._from_name = from_name
        self.timeout = int(timeout)

    def _resolved_settings(self):
        cfg = get_config(env_file=None)
        api_key = (
            self._api_key
            if self._api_key is not None
            else (cfg.resend_api_key or cfg.smtp_password)
        ).strip()
        host = (
            self._host
            if self._host is not None
            else (cfg.resend_smtp_host or cfg.smtp_host or self.DEFAULT_HOST)
        ).strip()
        port = int(
            self._port
            if self._port is not None
            else (cfg.resend_smtp_port or cfg.smtp_port or self.DEFAULT_PORT)
        )
        username = (
            self._username
            if self._username is not None
            else (cfg.resend_smtp_user or cfg.smtp_user or self.DEFAULT_USER)
        ).strip()
        use_tls = (
            self._use_tls
            if self._use_tls is not None
            else bool(cfg.smtp_use_tls)
        )
        from_email = (
            self._from_email
            if self._from_email is not None
            else (cfg.resend_from_email or cfg.smtp_from_email or self.DEFAULT_FROM_EMAIL)
        ).strip()
        from_name = (
            self._from_name
            if self._from_name is not None
            else (cfg.smtp_from_name or "Catazo")
        ).strip()
        return {
            "app_env": (cfg.app_env or "development").lower(),
            "api_key": api_key,
            "host": host,
            "port": port,
            "username": username,
            "use_tls": use_tls,
            "from_email": from_email,
            "from_name": from_name,
        }

    def is_configured(self) -> bool:
        """Return True when a Resend API key (or fallback SMTP password) is set."""
        return bool(self._resolved_settings()["api_key"])

    def send_email(
        self,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> str:
        """Send an email via Resend SMTP (falls back to dev console log only in development)."""
        settings = self._resolved_settings()
        if not settings["api_key"]:
            if settings["app_env"] == "development":
                return "console"
            raise RuntimeError(
                "Resend email delivery is not configured. Set RESEND_API_KEY in .env."
            )

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{settings['from_name']} <{settings['from_email']}>"
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        host = settings["host"]
        port = settings["port"]
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=self.timeout) as server:
                server.login(settings["username"], settings["api_key"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=self.timeout) as server:
                server.ehlo()
                if settings["use_tls"]:
                    server.starttls()
                    server.ehlo()
                server.login(settings["username"], settings["api_key"])
                server.send_message(msg)

        return "resend_smtp"

    def send_otp(
        self,
        to_email: str,
        code: str,
        expire_minutes: int = 10,
    ) -> str:
        """Send a 6-digit login verification code via Resend SMTP."""
        safe_code = html.escape(str(code))
        subject = f"{code} is your Catazo sign-in code"
        text_body = (
            f"Your Catazo sign-in verification code is: {code}\n\n"
            f"This code expires in {expire_minutes} minutes. "
            "If you did not request this code, you can ignore this email."
        )
        html_body = (
            "<div style='font-family:Inter,Arial,sans-serif;max-width:460px;padding:24px;'>"
            "<p style='font-size:12px;letter-spacing:1.2px;color:#68725D;font-weight:700;'>CATAZO WORKSPACE</p>"
            "<h2 style='margin:8px 0 12px;color:#171815;'>Your verification code</h2>"
            f"<p style='font-size:32px;letter-spacing:6px;font-weight:800;color:#29362D;margin:16px 0;'>{safe_code}</p>"
            f"<p style='font-size:13px;color:#555;'>Enter this code on the sign-in screen. It expires in {expire_minutes} minutes.</p>"
            "</div>"
        )
        mode = self.send_email(to_email, subject, text_body, html_body)
        if mode == "console":
            notice = (
                f"[Catazo DEV OTP] Email: {to_email} | Code: {code} | Expires in {expire_minutes}m"
            )
            print(notice, flush=True)
            self.logger.warning(notice)
        return mode

    def send_invite(
        self,
        to_email: str,
        workspace_name: str,
        inviter_email: str,
        login_url: str,
    ) -> bool:
        """Send a workspace invitation email via Resend SMTP when configured."""
        if not self.is_configured():
            return False

        safe_ws = html.escape(str(workspace_name))
        safe_inviter = html.escape(str(inviter_email))
        safe_url = html.escape(str(login_url), quote=True)
        subject = f"You've been invited to {workspace_name} on Catazo"
        text_body = (
            f"{inviter_email} invited you to join '{workspace_name}' on Catazo.\n\n"
            f"Sign in with this email address ({to_email}) at: {login_url}"
        )
        html_body = (
            "<div style='font-family:Inter,Arial,sans-serif;max-width:480px;padding:24px;'>"
            f"<h2 style='color:#171815;'>Join {safe_ws} on Catazo</h2>"
            f"<p style='font-size:14px;color:#34362f;'>{safe_inviter} invited you to collaborate in <strong>{safe_ws}</strong>.</p>"
            f"<p style='margin:20px 0;'><a href='{safe_url}' style='background:#29362D;color:#fff;padding:12px 20px;border-radius:8px;text-decoration:none;font-weight:700;'>Sign in to Catazo</a></p>"
            "</div>"
        )
        try:
            return self.send_email(to_email, subject, text_body, html_body) == "resend_smtp"
        except Exception:
            self.logger.exception("Failed sending workspace invite email to %s", to_email)
            return False
