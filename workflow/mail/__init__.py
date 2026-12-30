"""Mail provider interface and Resend SMTP implementation."""

from workflow.mail.interface import MailProvider
from workflow.mail.resend_provider import ResendMailProvider

__all__ = [
    "MailProvider",
    "ResendMailProvider",
]
