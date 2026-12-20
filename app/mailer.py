import smtplib
from email.message import EmailMessage

from app.config import settings


def smtp_ready() -> bool:
    return bool(settings.smtp_host.strip())


def send_reset_email(to_email: str, reset_url: str) -> None:
    if not smtp_ready():
        raise RuntimeError("SMTP is not configured")
    message = EmailMessage()
    message["Subject"] = "Reset your Millionsight password"
    message["From"] = settings.smtp_from
    message["To"] = to_email
    message.set_content(
        "A password reset was requested for your Millionsight account.\n\n"
        f"Open this link within {settings.reset_minutes} minutes:\n{reset_url}\n\n"
        "If you did not ask for this, ignore this email."
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)
