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
from email.utils import formatdate, make_msgid

SMTP_HOST = os.getenv("SMTP_HOST")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
# The From domain is env-controlled. IMPORTANT: do NOT move it to lexamplify.com
# until that domain has SPF + DKIM published — lexamplify.com has DMARC p=reject,
# so sending from it unauthenticated gets REJECTED, not just spam-filed. Set
# MAIL_FROM=no-reply@lexamplify.com in the box env only after SPF+DKIM are live.
MAIL_FROM = os.getenv("MAIL_FROM", "no-reply@lexamplify.in")
MAIL_FROM_NAME = os.getenv("MAIL_FROM_NAME", "LexAmplify")
# A monitored inbox for replies. We send from a no-reply@ on the authenticated
# domain (via Resend), but route human replies to the brand's Gmail so they're
# actually seen. Override with MAIL_REPLY_TO when a real support mailbox exists.
MAIL_REPLY_TO = os.getenv("MAIL_REPLY_TO", "") or "lexamplify@gmail.com"


def _from_header() -> str:
    # "LexAmplify <no-reply@lexamplify.com>" so the inbox shows the brand name.
    return f"{MAIL_FROM_NAME} <{MAIL_FROM}>" if MAIL_FROM_NAME else MAIL_FROM


def _from_domain() -> str:
    return MAIL_FROM.split("@")[-1] if "@" in MAIL_FROM else "lexamplify.com"


def _stamp_headers(msg, list_unsubscribe: str | None, reply_to: str | None):
    """Headers that help legitimacy/deliverability: a proper Date and
    Message-ID (on the sending domain), a Reply-To, and List-Unsubscribe for
    bulk/marketing mail (Gmail & Yahoo require one-click unsubscribe)."""
    msg["Date"] = formatdate(localtime=True)
    try:
        msg["Message-ID"] = make_msgid(domain=_from_domain())
    except Exception:
        pass
    msg["Reply-To"] = reply_to or MAIL_REPLY_TO
    if list_unsubscribe:
        # Support both a URL (one-click) and a mailto.
        parts = [f"<{list_unsubscribe}>"]
        msg["List-Unsubscribe"] = ", ".join(parts)
        if list_unsubscribe.startswith("http"):
            msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"


def send_email(to_email: str, subject: str, body: str, html: str | None = None,
               inline_images: dict | None = None, list_unsubscribe: str | None = None,
               reply_to: str | None = None, extra_headers: dict | None = None) -> bool:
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
        _stamp_headers(msg, list_unsubscribe, reply_to)
        # Arbitrary custom headers (e.g. X-Entity-Ref-ID = "lead:3:seq:1" so the
        # Resend webhook can map engagement events back to a lead + sequence
        # step). Additive — existing callers pass nothing and are unaffected.
        for _hk, _hv in (extra_headers or {}).items():
            if _hv is not None:
                msg[_hk] = str(_hv)
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(MAIL_FROM, [to_email], msg.as_string())
        return True
    except Exception as e:
        print(f"[mailer] send failed: {e}")
        return False
