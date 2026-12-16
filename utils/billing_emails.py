"""
utils/billing_emails.py — transactional emails for the subscription lifecycle.

Every function is best-effort: it builds a branded email and sends it via
utils.mailer.send_email, swallowing all errors so a billing request or a
background renewal job is never broken by email failure.

Reuses the existing branded wrapper/components in utils.email_templates for
visual consistency with the rest of LexAmplify's mail.
"""

import logging
import os

logger = logging.getLogger(__name__)

try:
    from utils import email_templates as ET
except Exception:  # pragma: no cover
    ET = None

try:
    from utils.mailer import send_email as _send_email
except Exception:  # pragma: no cover
    _send_email = None

APP_URL = getattr(ET, "APP_URL", "https://app.lexamplify.com") if ET else "https://app.lexamplify.com"
SUPPORT_EMAIL = getattr(ET, "SUPPORT_EMAIL", "hello@lexamplify.com") if ET else "hello@lexamplify.com"
BILLING_URL = f"{APP_URL}/#/billing"

# ── Seller (merchant of record) GST identity ─────────────────────────────────
# Registered GST details for the PayU merchant on record (MID 13453051).
# Env-overridable so they can change without a redeploy.
SELLER_LEGAL_NAME = os.getenv("INVOICE_SELLER_NAME", "ADTOMATE SOLUTIONS PRIVATE LIMITED")
SELLER_GSTIN = os.getenv("INVOICE_SELLER_GSTIN", "07ABDCA9849C1ZK")
SELLER_PAN = os.getenv("INVOICE_SELLER_PAN", "ABDCA9849C")
SELLER_ADDRESS = os.getenv(
    "INVOICE_SELLER_ADDRESS",
    "71 S/F R/S F/P, Hari Nagar Ashram, New Delhi, East Delhi, Delhi - 110014",
)
SELLER_STATE = os.getenv("INVOICE_SELLER_STATE", "Delhi")
SELLER_STATE_CODE = os.getenv("INVOICE_SELLER_STATE_CODE", "07")
# SAC 997331 = licensing services for the right to use software/databases (SaaS).
INVOICE_SAC = os.getenv("INVOICE_SAC", "997331")
GST_RATE = float(os.getenv("INVOICE_GST_RATE", "18") or 18)


def _seller_block_html() -> str:
    return (
        '<div style="border:1px solid #EAECF0;border-radius:10px;padding:14px 16px;'
        'margin:16px 0;font-size:12.5px;color:#475467;line-height:1.55;">'
        f'<div style="font-weight:700;color:#101828;font-size:13px;">{SELLER_LEGAL_NAME}</div>'
        f'<div>{SELLER_ADDRESS}</div>'
        f'<div>GSTIN: <b>{SELLER_GSTIN}</b> &nbsp;&middot;&nbsp; PAN: {SELLER_PAN}</div>'
        f'<div>State: {SELLER_STATE} ({SELLER_STATE_CODE})</div>'
        '</div>'
    )


def _gst_split(gst_total, buyer_state_code=None):
    """Tax breakdown rows. Intra-state (buyer in the seller's state) splits into
    CGST+SGST; otherwise a single IGST line. Buyer state is usually unknown for
    B2C digital services, so the default is IGST."""
    try:
        g = float(gst_total or 0)
    except Exception:
        g = 0.0
    r = GST_RATE
    half_rate = (f"{r / 2:g}")
    if buyer_state_code and str(buyer_state_code).strip() == str(SELLER_STATE_CODE):
        cgst = round(g / 2, 2)
        return [(f"CGST @ {half_rate}%", _inr(cgst)), (f"SGST @ {half_rate}%", _inr(round(g - cgst, 2)))]
    return [(f"IGST @ {r:g}%", _inr(g))]


def _inr(amount) -> str:
    try:
        v = float(amount)
        return f"₹{v:,.2f}" if v % 1 else f"₹{int(v):,}"
    except Exception:
        return f"₹{amount}"


def _rows_html(rows) -> str:
    out = []
    for label, value in rows:
        out.append(
            f'<tr><td style="padding:6px 0;color:#667085;font-size:14px;">{label}</td>'
            f'<td style="padding:6px 0;color:#101828;font-size:14px;font-weight:600;'
            f'text-align:right;">{value}</td></tr>'
        )
    return f'<table width="100%" style="border-collapse:collapse;margin:16px 0;">{"".join(out)}</table>'


def _wrap(preheader: str, body_html: str) -> str:
    if ET and hasattr(ET, "_wrap"):
        try:
            return ET._wrap(preheader, body_html)
        except Exception:
            pass
    return (
        f'<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;'
        f'max-width:560px;margin:0 auto;padding:24px;color:#101828;">{body_html}</div>'
    )


def _btn(label: str, url: str) -> str:
    if ET and hasattr(ET, "_button"):
        try:
            return ET._button(label, url)
        except Exception:
            pass
    return (
        f'<a href="{url}" style="display:inline-block;background:#34b233;color:#fff;'
        f'text-decoration:none;padding:12px 22px;border-radius:8px;font-weight:600;'
        f'margin:12px 0;">{label}</a>'
    )


def _send(to_email: str, subject: str, body_html: str, preheader: str = "") -> bool:
    if not _send_email or not to_email:
        logger.warning("billing_emails: mailer unavailable or no recipient (%s)", subject)
        return False
    try:
        html = _wrap(preheader or subject, body_html)
        # Plaintext fallback: strip tags crudely.
        import re
        text = re.sub(r"<[^>]+>", " ", body_html)
        text = re.sub(r"\s+", " ", text).strip()
        _send_email(to_email, subject, text, html=html)
        return True
    except Exception as e:
        logger.error("billing_emails send failed (%s): %s", subject, e)
        return False


def _hi(name) -> str:
    return f"Hi {name}," if name else "Hi,"


# ── lifecycle emails ─────────────────────────────────────────────────────────
def send_payment_received(to_email, *, name=None, amount=0, txnid="", plan="", period=""):
    body = (
        f"<h2 style='font-size:20px;'>Payment received</h2>"
        f"<p>{_hi(name)}</p>"
        f"<p>We've received your payment. Thank you.</p>"
        f"{_rows_html([('Plan', f'{plan.title()} ({period})'), ('Amount', _inr(amount)), ('Reference', txnid)])}"
        f"{_btn('View billing', BILLING_URL)}"
    )
    return _send(to_email, "Payment received — LexAmplify", body, "Your LexAmplify payment was received")


def send_account_activated(to_email, *, name=None, plan="", period_end=None):
    renew = f"<p>Your plan is active until <b>{period_end}</b>.</p>" if period_end else ""
    body = (
        f"<h2 style='font-size:20px;'>Your {plan.title()} plan is active</h2>"
        f"<p>{_hi(name)}</p>"
        f"<p>Your LexAmplify <b>{plan.title()}</b> plan is now active — all its features are unlocked.</p>"
        f"{renew}"
        f"{_btn('Open LexAmplify', APP_URL)}"
    )
    return _send(to_email, f"Your LexAmplify {plan.title()} plan is active", body, "Plan activated")


def send_invoice_email(to_email, *, name=None, invoice_number="", amount=0, gst=0,
                       total=0, plan="", period="", pdf_path=None,
                       buyer_state_code=None, invoice_date=None):
    line_rows = [
        (f"{plan.title()} plan ({period}) &mdash; SAC {INVOICE_SAC}", _inr(amount)),
        ("Taxable value", _inr(amount)),
        *_gst_split(gst, buyer_state_code),
        ("Total", _inr(total)),
    ]
    meta = f"Invoice no. <b>{invoice_number}</b>"
    if invoice_date:
        meta += f" &nbsp;&middot;&nbsp; {invoice_date}"
    body = (
        f"<h2 style='font-size:20px;'>Tax Invoice</h2>"
        f"<p style='color:#667085;font-size:13px;margin:0 0 4px;'>{meta}</p>"
        f"<p>{_hi(name)}</p>"
        f"<p>Thank you for subscribing to LexAmplify. This is your GST tax invoice.</p>"
        f"{_seller_block_html()}"
        f"{_rows_html(line_rows)}"
        f"<p style='color:#667085;font-size:12px;'>Supply of online software subscription services. "
        f"This is a system-generated invoice and does not require a signature.</p>"
        f"{_btn('View in billing', BILLING_URL)}"
    )
    return _send(to_email, f"Tax Invoice {invoice_number} — LexAmplify", body, "Your LexAmplify tax invoice")


def send_renewal_reminder(to_email, *, name=None, plan="", renew_date=None, amount=0,
                          autopay=False, days_left=0):
    if autopay:
        note = (
            f"<p>Your <b>{plan.title()}</b> plan will auto-renew on <b>{renew_date}</b> "
            f"for <b>{_inr(amount)}</b> via UPI AutoPay. No action needed.</p>"
            f"<p style='color:#667085;font-size:13px;'>To stop auto-renewal, cancel before the renewal date.</p>"
        )
        cta = _btn('Manage subscription', BILLING_URL)
    else:
        note = (
            f"<p>Your <b>{plan.title()}</b> plan expires in <b>{days_left} day(s)</b> "
            f"on <b>{renew_date}</b>. Renew now to keep uninterrupted access.</p>"
        )
        cta = _btn('Renew now', BILLING_URL)
    body = f"<h2 style='font-size:20px;'>Your plan renews soon</h2><p>{_hi(name)}</p>{note}{cta}"
    return _send(to_email, "Your LexAmplify plan renews soon", body, "Renewal reminder")


def send_predebit_notice(to_email, *, name=None, amount=0, charge_date=None, plan=""):
    """RBI-mandated pre-debit notification for an upcoming autopay charge."""
    body = (
        f"<h2 style='font-size:20px;'>Upcoming auto-debit</h2>"
        f"<p>{_hi(name)}</p>"
        f"<p>As per your UPI AutoPay mandate, <b>{_inr(amount)}</b> will be debited on "
        f"<b>{charge_date}</b> to renew your LexAmplify <b>{plan.title()}</b> plan.</p>"
        f"<p style='color:#667085;font-size:13px;'>If you wish to stop this, cancel your "
        f"subscription before {charge_date}.</p>"
        f"{_btn('Manage subscription', BILLING_URL)}"
    )
    return _send(to_email, "Upcoming auto-debit notification — LexAmplify", body, "Auto-debit notice")


def send_autopay_result(to_email, *, name=None, success=True, amount=0, plan="",
                        period_end=None, retry=False):
    if success:
        body = (
            f"<h2 style='font-size:20px;'>Auto-renewal successful</h2>"
            f"<p>{_hi(name)}</p>"
            f"<p>Your LexAmplify <b>{plan.title()}</b> plan has been renewed "
            f"({_inr(amount)}).{(' Active until <b>' + str(period_end) + '</b>.') if period_end else ''}</p>"
            f"{_btn('View billing', BILLING_URL)}"
        )
        subj = "Auto-renewal successful — LexAmplify"
    else:
        extra = ("<p>We'll try again shortly.</p>" if retry
                 else "<p>Please renew manually to keep access.</p>")
        body = (
            f"<h2 style='font-size:20px;'>Auto-renewal could not be completed</h2>"
            f"<p>{_hi(name)}</p>"
            f"<p>We couldn't debit <b>{_inr(amount)}</b> for your <b>{plan.title()}</b> plan.</p>"
            f"{extra}{_btn('Renew now', BILLING_URL)}"
        )
        subj = "Action needed: auto-renewal failed — LexAmplify"
    return _send(to_email, subj, body, "Auto-renewal update")


def send_subscription_canceled(to_email, *, name=None, plan="", access_until=None):
    until = f"<p>You'll keep access until <b>{access_until}</b>.</p>" if access_until else ""
    body = (
        f"<h2 style='font-size:20px;'>Subscription canceled</h2>"
        f"<p>{_hi(name)}</p>"
        f"<p>Your LexAmplify <b>{plan.title()}</b> auto-renewal has been canceled.</p>"
        f"{until}{_btn('Reactivate', BILLING_URL)}"
    )
    return _send(to_email, "Subscription canceled — LexAmplify", body, "Subscription canceled")
