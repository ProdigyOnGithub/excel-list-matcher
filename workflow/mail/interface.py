"""Abstract interface for backend email delivery providers."""

from abc import ABC, abstractmethod


class MailProvider(ABC):
    """Contract for transactional mail providers used by authentication and team invites."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when real email delivery credentials are configured."""

    @abstractmethod
    def send_email(
        self,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str,
    ) -> str:
        """
        Send a transactional email containing plain-text and HTML bodies.

        Returns the delivery transport label (e.g., ``"resend_smtp"``, ``"console"``).
        """

    @abstractmethod
    def send_otp(
        self,
        to_email: str,
        code: str,
        expire_minutes: int = 10,
    ) -> str:
        """Send a one-time verification code email and return the delivery transport label."""

    @abstractmethod
    def send_invite(
        self,
        to_email: str,
        workspace_name: str,
        inviter_email: str,
        login_url: str,
    ) -> bool:
        """Send a workspace invitation email; return True when actually dispatched."""
