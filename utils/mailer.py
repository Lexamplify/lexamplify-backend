"""
utils/mailer.py
Minimal SMTP sender. No SMTP_* env vars configured -> logs instead of
sending (never raises) so password-reset flow logic is testable before a
real mail provider is wired in.

Supports a branded HTML body: pass `html=` to send a multipart/alternative
message (plain-text `body` is the fallback for clients that can't render HTML).
Backward compatible — existing callers pass (to, subject, body) and still get
a plain-text email.
"""
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage

SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
MAIL_FROM = os.getenv("MAIL_FROM", "no-reply@lexamplify.in")
MAIL_FROM_NAME = os.getenv("MAIL_FROM_NAME", "LexAmplify")


def _from_header() -> str:
    # "LexAmplify <no-reply@lexamplify.in>" so the inbox shows the brand name.
    return f"{MAIL_FROM_NAME} <{MAIL_FROM}>" if MAIL_FROM_NAME else MAIL_FROM


def send_email(to_email: str, subject: str, body: str, html: str | None = None,
               inline_images: dict | None = None) -> bool:
    """Send an email. If `html` is given, sends multipart/alternative with the
    plain-text `body` as fallback. If `inline_images` ({cid: filepath}) is
    given, the HTML part is wrapped in multipart/related and each image is
    attached inline (referenced in the HTML as src="cid:<cid>"). Returns True
    on success, False otherwise."""
    if not SMTP_HOST or not SMTP_USER or not SMTP_PASSWORD:
        print(f"[mailer] SMTP not configured — would send to {to_email}: {subject}\n{body}")
        return False
    try:
        if html:
            alt = MIMEMultipart("alternative")
            # Order matters: last part is the preferred one for the client.
            alt.attach(MIMEText(body, "plain", "utf-8"))
            alt.attach(MIMEText(html, "html", "utf-8"))
            if inline_images:
                msg = MIMEMultipart("related")
                msg.attach(alt)
                for cid, path in inline_images.items():
                    try:
                        with open(path, "rb") as fh:
                            img = MIMEImage(fh.read())
                        img.add_header("Content-ID", f"<{cid}>")
                        img.add_header("Content-Disposition", "inline", filename=os.path.basename(path))
                        msg.attach(img)
                    except Exception as ie:
                        print(f"[mailer] inline image '{cid}' skipped: {ie}")
            else:
                msg = alt
            msg["Subject"] = subject
            msg["From"] = _from_header()
            msg["To"] = to_email
        else:
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = _from_header()
            msg["To"] = to_email
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(MAIL_FROM, [to_email], msg.as_string())
        return True
    except Exception as e:
        print(f"[mailer] send failed: {e}")
        return False
