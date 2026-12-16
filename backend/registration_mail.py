from email.message import EmailMessage
import smtplib
import ssl

from backend.config import settings


def send_registration_activation(email: str, token: str) -> None:
    host = settings.smtp_host
    username = settings.smtp_username
    password = settings.smtp_password
    sender = settings.smtp_sender
    site_url = settings.registration_site_url
    if not (host and username and password and sender and site_url):
        raise RuntimeError("Registration email is not configured")

    link = f"{site_url.rstrip('/')}/#activate={token}"
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email
    message["Subject"] = "Finish setting up your SupportDesk organisation"
    message.set_content(
        f"Open this link to verify your email and choose a password:\n\n{link}\n"
    )

    with smtplib.SMTP(host, settings.smtp_port, timeout=10) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(username, password.get_secret_value())
        smtp.send_message(message)
