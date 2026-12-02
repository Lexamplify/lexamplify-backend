"""
utils/email_templates.py

Branded, email-client-safe HTML templates for LexAmplify transactional mail.

Design language mirrors the product landing: warm paper, deep ink, a single
gold accent, a serif display face. Everything is inline-styled and table-based
so it survives Gmail / Outlook / Apple Mail (no <style> blocks, no web fonts,
no flexbox/grid). Each builder returns a dict: {subject, text, html} so the
sender can ship a multipart/alternative message with a plain-text fallback.

Brand details (address, socials, logo) are placeholders flagged TODO:brand —
swap them when the founder sends the real assets.
"""
from __future__ import annotations
import os

# ── Brand tokens (match the /v1 "Chambers" landing) ──────────────────────────
BRAND_NAME = "LexAmplify"
TAGLINE    = "The AI practice platform for Indian advocates"

INK   = "#1C1B17"   # near-black ink (brand wordmark)
NAVY  = "#03185D"   # brand navy — single accent (from the logo mark)
GOLD  = NAVY        # back-compat alias: accent is now brand navy, not gold
GREY  = "#8C8C8C"   # brand grey (from the logo mark)
PAPER = "#F6F2EA"   # warm paper (page bg)
CARD  = "#FFFFFF"   # content card
MUTED = "#5F5A52"   # secondary text
RULE  = "#E7DECF"   # hairlines
DARK  = "#1C1B17"   # dark footer band

APP_URL       = "https://app.lexamplify.com"
SITE_URL      = "https://lexamplify.com"
SUPPORT_EMAIL = "hello@lexamplify.in"            # TODO:brand confirm support inbox
# Hosted brand logo (deployed with the frontend to app.lexamplify.com).
LOGO_URL      = "https://app.lexamplify.com/brand/lexamplify-logo.png"
# The logo is embedded INLINE (CID) so it renders in Gmail/Outlook without any
# remote fetch or image-proxy caching. The file ships with the repo (force-
# tracked under frontend/public/brand), so it is on the box after deploy.
LOGO_CID      = "lexamplifylogo"
LOGO_PATH     = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "frontend", "public", "brand", "lexamplify-logo.png"))


def inline_images() -> dict:
    """{cid: filepath} for images the HTML references as cid:... — passed to
    utils.mailer.send_email so they attach as inline (multipart/related)."""
    return {LOGO_CID: LOGO_PATH} if os.path.exists(LOGO_PATH) else {}

# TODO:brand — real registered address + handles when the founder sends them
FOOTER_ADDRESS   = "LexAmplify, India"
INSTAGRAM_URL    = "https://instagram.com/lexamplify"   # TODO:brand
LINKEDIN_URL     = "https://www.linkedin.com/company/lexamplify"  # TODO:brand

_SERIF = "Georgia, 'Times New Roman', Times, serif"
_SANS  = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def _button(label: str, url: str) -> str:
    """Bulletproof, table-based CTA button (renders in Outlook too)."""
    return (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'style="margin:28px 0 8px">'
        f'<tr><td align="center" bgcolor="{NAVY}" '
        f'style="border-radius:8px;background:{NAVY}">'
        f'<a href="{url}" target="_blank" '
        f'style="display:inline-block;padding:14px 30px;font-family:{_SANS};'
        f'font-size:15px;font-weight:600;color:#FFFFFF;text-decoration:none;'
        f'letter-spacing:.2px;border-radius:8px">{label} &nbsp;&rarr;</a>'
        f'</td></tr></table>'
    )


def _wrap(preheader: str, content_html: str) -> str:
    """Wrap inner content in the full branded document shell."""
    return f"""\
<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="X-UA-Compatible" content="IE=edge">
<title>{BRAND_NAME}</title>
</head>
<body style="margin:0;padding:0;background:{PAPER};-webkit-text-size-adjust:100%;">
<!-- preheader (hidden preview text) -->
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{PAPER};font-size:1px;line-height:1px;">{preheader}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;</div>

<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{PAPER};">
  <tr>
    <td align="center" style="padding:32px 16px;">

      <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:600px;max-width:600px;">

        <!-- Header -->
        <tr>
          <td style="padding:4px 8px 22px;">
            <a href="{SITE_URL}" target="_blank" style="text-decoration:none;border:0;outline:none;">
              <img src="cid:{LOGO_CID}" alt="{BRAND_NAME}" width="188" height="37"
                   style="display:block;width:188px;height:auto;max-width:188px;border:0;outline:none;" />
            </a>
          </td>
        </tr>

        <!-- Content card -->
        <tr>
          <td style="background:{CARD};border:1px solid {RULE};border-radius:14px;
                     padding:40px 40px 36px;">
            {content_html}
          </td>
        </tr>

        <!-- Footer -->
        <tr>
          <td style="padding:26px 10px 8px;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="font-family:{_SANS};font-size:12px;line-height:1.7;color:{MUTED};">
                  <div style="font-family:{_SERIF};font-size:14px;color:{INK};font-weight:600;margin-bottom:4px;">{BRAND_NAME}</div>
                  <div>{TAGLINE}</div>
                  <div style="margin-top:10px;">{FOOTER_ADDRESS}</div>
                  <div style="margin-top:12px;">
                    <a href="{INSTAGRAM_URL}" style="color:{GOLD};text-decoration:none;">Instagram</a>
                    &nbsp;&middot;&nbsp;
                    <a href="{LINKEDIN_URL}" style="color:{GOLD};text-decoration:none;">LinkedIn</a>
                    &nbsp;&middot;&nbsp;
                    <a href="mailto:{SUPPORT_EMAIL}" style="color:{GOLD};text-decoration:none;">{SUPPORT_EMAIL}</a>
                  </div>
                  <div style="margin-top:16px;color:#9A917F;font-size:11px;line-height:1.6;">
                    You received this email because an action was taken on your {BRAND_NAME} account.
                    If this wasn&rsquo;t you, you can safely ignore it.
                  </div>
                </td>
              </tr>
            </table>
          </td>
        </tr>

      </table>
    </td>
  </tr>
</table>
</body>
</html>"""


def _heading(text: str) -> str:
    return (f'<h1 style="margin:0 0 14px;font-family:{_SERIF};font-size:26px;'
            f'line-height:1.25;color:{INK};font-weight:700;">{text}</h1>')


def _p(text: str) -> str:
    return (f'<p style="margin:0 0 16px;font-family:{_SANS};font-size:15px;'
            f'line-height:1.65;color:{MUTED};">{text}</p>')


def _link_fallback(url: str) -> str:
    return (f'<p style="margin:18px 0 0;font-family:{_SANS};font-size:12px;'
            f'line-height:1.6;color:#9A917F;">If the button doesn&rsquo;t work, '
            f'copy and paste this link into your browser:<br>'
            f'<a href="{url}" style="color:{GOLD};word-break:break-all;">{url}</a></p>')


# ── Transactional builders ───────────────────────────────────────────────────

def password_reset(reset_link: str, *, name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    content = (
        _heading("Reset your password")
        + _p(hello)
        + _p("We received a request to reset the password on your "
             f"{BRAND_NAME} account. Click the button below to choose a new one. "
             "For your security, this link expires in <strong>1 hour</strong>.")
        + _button("Reset password", reset_link)
        + _p("If you didn&rsquo;t request this, no action is needed &mdash; your "
             "password stays the same.")
        + _link_fallback(reset_link)
    )
    text = (
        f"{hello}\n\n"
        f"We received a request to reset your {BRAND_NAME} password.\n"
        f"Open this link to choose a new one (expires in 1 hour):\n{reset_link}\n\n"
        f"If you didn't request this, you can ignore this email.\n\n"
        f"— {BRAND_NAME}\n{TAGLINE}"
    )
    return {
        "subject": f"Reset your {BRAND_NAME} password",
        "text": text,
        "html": _wrap("Reset your LexAmplify password — link expires in 1 hour.", content),
    }


def welcome(*, name: str | None = None, cta_url: str = APP_URL) -> dict:
    hello = f"Welcome, {name}." if name else "Welcome."
    content = (
        _heading(hello)
        + _p(f"Your {BRAND_NAME} chambers are ready. From here you can turn a "
             "case file into court-ready drafts, read a contract against Indian "
             "law clause by clause, and keep every matter, hearing and document "
             "in one place.")
        + _p("The tool prepares. You sign &mdash; every word stays yours.")
        + _button("Open your chambers", cta_url)
        + _p("Need a hand getting started? Just reply to this email and a real "
             "person will help.")
    )
    text = (
        f"{hello}\n\n"
        f"Your {BRAND_NAME} chambers are ready. Turn a case file into court-ready "
        "drafts, review contracts against Indian law, and run your whole practice "
        f"in one place.\n\nOpen your chambers: {cta_url}\n\n"
        f"— {BRAND_NAME}\n{TAGLINE}"
    )
    return {
        "subject": f"Welcome to {BRAND_NAME}",
        "text": text,
        "html": _wrap("Your LexAmplify chambers are ready.", content),
    }


def verify_email(verify_link: str, *, name: str | None = None, code: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    code_block = ""
    if code:
        code_block = (
            f'<div style="margin:20px 0 8px;padding:16px;border:1px dashed {RULE};'
            f'border-radius:10px;text-align:center;font-family:{_SERIF};font-size:30px;'
            f'letter-spacing:8px;color:{INK};font-weight:700;">{code}</div>'
        )
    content = (
        _heading("Confirm your email")
        + _p(hello)
        + _p(f"One quick step to activate your {BRAND_NAME} account &mdash; "
             "confirm this is your email address.")
        + code_block
        + _button("Verify email", verify_link)
        + _p("This link expires in <strong>24 hours</strong>. If you didn&rsquo;t "
             f"create a {BRAND_NAME} account, you can ignore this email.")
        + _link_fallback(verify_link)
    )
    text = (
        f"{hello}\n\n"
        f"Confirm your email to activate your {BRAND_NAME} account.\n"
        + (f"\nYour code: {code}\n" if code else "")
        + f"\nVerify here (expires in 24 hours):\n{verify_link}\n\n"
        f"If you didn't sign up, you can ignore this email.\n\n"
        f"— {BRAND_NAME}\n{TAGLINE}"
    )
    return {
        "subject": f"Verify your email for {BRAND_NAME}",
        "text": text,
        "html": _wrap("Confirm your email to activate your LexAmplify account.", content),
    }
