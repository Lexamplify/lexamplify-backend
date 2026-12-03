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
from html import escape as _esc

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
SUPPORT_EMAIL = "hello@lexamplify.com"           # brand support/contact inbox
# Hosted brand logo (deployed with the frontend to app.lexamplify.com).
# We reference it by HTTPS URL rather than a CID attachment: mobile Gmail shows
# CID images as attachments, so the hosted URL renders more reliably. The ?v=
# query busts Gmail's image-proxy cache (which cached an earlier pre-deploy
# miss). The WHITE-BACKGROUND logo is used so it stays visible even when Gmail
# forces the email into dark mode (image pixels aren't inverted; CSS is).
LOGO_URL      = "https://app.lexamplify.com/brand/lexamplify-logo-white.png?v=3"


def inline_images() -> dict:
    """No inline attachments — the logo is a hosted HTTPS image. Kept so callers
    that pass this through to utils.mailer.send_email don't need to change."""
    return {}

# TODO:brand — real registered address + handles when the founder sends them
FOOTER_ADDRESS   = "LexAmplify, India"
INSTAGRAM_URL    = "https://instagram.com/lexamplify"   # TODO:brand
LINKEDIN_URL     = "https://www.linkedin.com/company/lexamplify"  # TODO:brand
UNSUBSCRIBE_URL  = "https://app.lexamplify.com/settings/notifications"  # TODO:brand real unsub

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


def _wrap(preheader: str, content_html: str, *, marketing: bool = False) -> str:
    """Wrap inner content in the full branded document shell. `marketing=True`
    swaps the transactional footer note for a subscription/unsubscribe note
    (required for newsletters and promotional email)."""
    if marketing:
        _footer_note = (
            f'You&rsquo;re receiving this because you subscribed to {BRAND_NAME} '
            f'updates. &nbsp;<a href="{UNSUBSCRIBE_URL}" style="color:{MUTED};'
            f'text-decoration:underline;">Unsubscribe</a> &nbsp;&middot;&nbsp; '
            f'{FOOTER_ADDRESS}'
        )
    else:
        _footer_note = (
            f'You received this email because an action was taken on your '
            f'{BRAND_NAME} account. If this wasn&rsquo;t you, you can safely '
            f'ignore it.'
        )
    return f"""\
<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta http-equiv="X-UA-Compatible" content="IE=edge">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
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
              <img src="{LOGO_URL}" alt="{BRAND_NAME}" width="188" height="37"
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
                  <div style="margin-top:10px;">
                    <a href="{SITE_URL}/#/privacy" style="color:{GOLD};text-decoration:none;">Privacy</a>
                    &nbsp;&middot;&nbsp;
                    <a href="{SITE_URL}/#/terms" style="color:{GOLD};text-decoration:none;">Terms</a>
                    &nbsp;&middot;&nbsp;
                    <a href="{SITE_URL}/#/data-handling" style="color:{GOLD};text-decoration:none;">Data&nbsp;handling</a>
                  </div>
                  <div style="margin-top:16px;color:#9A917F;font-size:11px;line-height:1.6;">
                    {_footer_note}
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


# ── Shared content components ────────────────────────────────────────────────

def _kicker(text: str) -> str:
    return (f'<div style="font-family:{_SANS};font-size:12px;font-weight:700;'
            f'letter-spacing:.12em;text-transform:uppercase;color:{NAVY};'
            f'margin:0 0 10px;">{text}</div>')


def _secondary_button(label: str, url: str) -> str:
    return (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        f'style="margin:24px 0 6px"><tr><td align="center" '
        f'style="border:1.5px solid {RULE};border-radius:8px;">'
        f'<a href="{url}" target="_blank" style="display:inline-block;padding:12px 26px;'
        f'font-family:{_SANS};font-size:14px;font-weight:600;color:{INK};'
        f'text-decoration:none;border-radius:8px">{label}</a></td></tr></table>'
    )


def _detail_card(rows: list, *, accent: bool = False) -> str:
    """rows = [(label, value), ...] rendered as a bordered label/value card."""
    bar = (f'border-left:3px solid {NAVY};' if accent else '')
    trs = ''.join(
        f'<tr>'
        f'<td style="padding:10px 0;font-family:{_SANS};font-size:13px;color:{MUTED};'
        f'width:40%;vertical-align:top;border-bottom:1px solid {RULE};">{l}</td>'
        f'<td style="padding:10px 0;font-family:{_SANS};font-size:14.5px;color:{INK};'
        f'font-weight:600;vertical-align:top;border-bottom:1px solid {RULE};">{v}</td>'
        f'</tr>'
        for l, v in rows
    )
    # strip the last border via a wrapper that hides overflow bottom line visually
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'border="0" style="margin:20px 0 8px;border:1px solid {RULE};{bar}'
        f'border-radius:10px;background:{PAPER};">'
        f'<tr><td style="padding:4px 18px;">'
        f'<table width="100%" cellpadding="0" cellspacing="0" border="0">{trs}</table>'
        f'</td></tr></table>'
    )


def _article(kicker: str, title: str, excerpt: str, url: str) -> str:
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'border="0" style="margin:0 0 22px;"><tr><td '
        f'style="padding:20px;border:1px solid {RULE};border-radius:12px;">'
        f'<div style="font-family:{_SANS};font-size:11px;font-weight:700;'
        f'letter-spacing:.1em;text-transform:uppercase;color:{NAVY};margin:0 0 8px;">{kicker}</div>'
        f'<a href="{url}" target="_blank" style="font-family:{_SERIF};font-size:19px;'
        f'line-height:1.3;color:{INK};font-weight:700;text-decoration:none;">{title}</a>'
        f'<p style="margin:8px 0 12px;font-family:{_SANS};font-size:14px;line-height:1.6;'
        f'color:{MUTED};">{excerpt}</p>'
        f'<a href="{url}" target="_blank" style="font-family:{_SANS};font-size:13px;'
        f'font-weight:600;color:{NAVY};text-decoration:none;">Read more &rarr;</a>'
        f'</td></tr></table>'
    )


def _stat_row(stats: list) -> str:
    """stats = [(value, label), ...] — compact metric strip."""
    tds = ''.join(
        f'<td align="center" style="padding:6px 8px;">'
        f'<div style="font-family:{_SERIF};font-size:26px;font-weight:700;color:{NAVY};line-height:1;">{v}</div>'
        f'<div style="font-family:{_SANS};font-size:12px;color:{MUTED};margin-top:6px;">{l}</div></td>'
        for v, l in stats
    )
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'border="0" style="margin:22px 0 10px;border:1px solid {RULE};border-radius:12px;'
            f'background:{PAPER};"><tr><td style="padding:18px 10px;">'
            f'<table width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{tds}</tr></table>'
            f'</td></tr></table>')


# ── Case / practice notifications ────────────────────────────────────────────

def case_assigned(*, matter: str, assigned_by: str, role: str = "Lead advocate",
                  client: str | None = None, cta_url: str = APP_URL, name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    rows = [("Matter", matter)]
    if client:
        rows.append(("Client", client))
    rows += [("Your role", role), ("Assigned by", assigned_by)]
    content = (
        _kicker("Matter assigned")
        + _heading("You&rsquo;ve been assigned a matter")
        + _p(hello)
        + _p(f"<strong>{assigned_by}</strong> has assigned you to a matter in "
             f"{BRAND_NAME}. The details are below.")
        + _detail_card(rows, accent=True)
        + _button("Open the matter", cta_url)
    )
    text = (f"{hello}\n\n{assigned_by} assigned you to a matter in {BRAND_NAME}.\n"
            f"Matter: {matter}\n" + (f"Client: {client}\n" if client else "")
            + f"Your role: {role}\n\nOpen it: {cta_url}\n\n— {BRAND_NAME}")
    return {"subject": f"You’ve been assigned: {matter}",
            "text": text,
            "html": _wrap(f"{assigned_by} assigned you to {matter}.", content)}


def hearing_reminder(*, matter: str, court: str, date: str, time: str,
                     purpose: str | None = None, before: str = "Tomorrow",
                     cta_url: str = APP_URL, name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    rows = [("Matter", matter), ("Court", court), ("Date", date), ("Time", time)]
    if purpose:
        rows.append(("Purpose", purpose))
    content = (
        _kicker(f"Hearing &middot; {before}")
        + _heading("Upcoming hearing")
        + _p(hello)
        + _p(f"A reminder that you have a hearing <strong>{before.lower()}</strong>. "
             "Everything you need is in the matter &mdash; cause list, filings and your drafts.")
        + _detail_card(rows, accent=True)
        + _button("Open the matter", cta_url)
        + _p("Tip: open the matter the night before to review the latest filings "
             "and your prepared notes.")
    )
    text = (f"{hello}\n\nReminder — hearing {before.lower()}.\n"
            f"Matter: {matter}\nCourt: {court}\nDate: {date}\nTime: {time}\n"
            + (f"Purpose: {purpose}\n" if purpose else "")
            + f"\nOpen it: {cta_url}\n\n— {BRAND_NAME}")
    return {"subject": f"Hearing {before.lower()}: {matter}",
            "text": text,
            "html": _wrap(f"{before}: {matter} at {court}, {time}.", content)}


def document_ready(*, doc_title: str, matter: str | None = None, kind: str = "draft",
                   cta_url: str = APP_URL, name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    rows = [("Document", doc_title)]
    if matter:
        rows.append(("Matter", matter))
    rows.append(("Status", "Ready for your review"))
    content = (
        _kicker(f"{kind.capitalize()} ready")
        + _heading(f"Your {kind} is ready")
        + _p(hello)
        + _p(f"{BRAND_NAME} has finished preparing your {kind}. Review it, make any "
             "edits, and it&rsquo;s ready to sign &mdash; every word stays yours.")
        + _detail_card(rows)
        + _button(f"Review the {kind}", cta_url)
    )
    text = (f"{hello}\n\nYour {kind} is ready in {BRAND_NAME}.\n"
            f"Document: {doc_title}\n" + (f"Matter: {matter}\n" if matter else "")
            + f"\nReview it: {cta_url}\n\n— {BRAND_NAME}")
    return {"subject": f"Your {kind} is ready: {doc_title}",
            "text": text,
            "html": _wrap(f"Your {kind} “{doc_title}” is ready to review.", content)}


def team_invite(*, firm: str, inviter: str, accept_url: str, name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    content = (
        _kicker("Invitation")
        + _heading(f"Join {firm} on {BRAND_NAME}")
        + _p(hello)
        + _p(f"<strong>{inviter}</strong> has invited you to join <strong>{firm}</strong> "
             f"on {BRAND_NAME} &mdash; the AI practice platform for Indian advocates. "
             "Accept to start collaborating on matters, drafts and hearings.")
        + _button("Accept invitation", accept_url)
        + _p("This invitation is personal to you. If you weren&rsquo;t expecting it, "
             "you can ignore this email.")
        + _link_fallback(accept_url)
    )
    text = (f"{hello}\n\n{inviter} invited you to join {firm} on {BRAND_NAME}.\n"
            f"Accept: {accept_url}\n\n— {BRAND_NAME}\n{TAGLINE}")
    return {"subject": f"{inviter} invited you to {firm} on {BRAND_NAME}",
            "text": text,
            "html": _wrap(f"{inviter} invited you to join {firm} on LexAmplify.", content)}


def weekly_digest(*, week_of: str, stats: list, upcoming: list,
                  cta_url: str = APP_URL, name: str | None = None) -> dict:
    """stats = [(value,label),...]; upcoming = [(matter, when_court), ...]."""
    hello = f"Hi {name}," if name else "Hi there,"
    up = ''.join(
        f'<tr><td style="padding:10px 0;border-bottom:1px solid {RULE};">'
        f'<div style="font-family:{_SANS};font-size:14.5px;color:{INK};font-weight:600;">{m}</div>'
        f'<div style="font-family:{_SANS};font-size:13px;color:{MUTED};margin-top:2px;">{w}</div>'
        f'</td></tr>' for m, w in upcoming)
    content = (
        _kicker(f"Week of {week_of}")
        + _heading("Your week in chambers")
        + _p(hello)
        + _p("Here&rsquo;s where your practice stands this week.")
        + _stat_row(stats)
        + (f'<div style="font-family:{_SERIF};font-size:16px;color:{INK};font-weight:700;'
           f'margin:26px 0 6px;">Hearings ahead</div>'
           f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{up}</table>'
           if upcoming else "")
        + _button("Open your dashboard", cta_url)
    )
    lines = "\n".join(f"- {m}: {w}" for m, w in upcoming)
    text = (f"{hello}\n\nYour week in chambers (week of {week_of}).\n"
            + "\n".join(f"{v} {l}" for v, l in stats)
            + (f"\n\nHearings ahead:\n{lines}" if upcoming else "")
            + f"\n\nDashboard: {cta_url}\n\n— {BRAND_NAME}")
    return {"subject": f"Your week in chambers — {week_of}",
            "text": text,
            "html": _wrap(f"Your {BRAND_NAME} week: matters, drafts and hearings ahead.", content)}


# ── Account / billing ────────────────────────────────────────────────────────

def password_changed(*, name: str | None = None, when: str | None = None,
                     support_url: str = f"mailto:{SUPPORT_EMAIL}") -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    content = (
        _kicker("Security")
        + _heading("Your password was changed")
        + _p(hello)
        + _p(f"This is a confirmation that the password on your {BRAND_NAME} account "
             f"was just changed{(' on ' + when) if when else ''}.")
        + _p("If this was you, no action is needed. If it <strong>wasn&rsquo;t</strong>, "
             f"secure your account now and contact us.")
        + _secondary_button("This wasn&rsquo;t me", support_url)
    )
    text = (f"{hello}\n\nYour {BRAND_NAME} password was just changed"
            + (f" on {when}" if when else "") + ".\n"
            "If this wasn't you, contact us immediately: " + SUPPORT_EMAIL
            + f"\n\n— {BRAND_NAME}")
    return {"subject": f"Your {BRAND_NAME} password was changed",
            "text": text,
            "html": _wrap("Confirmation: your LexAmplify password was changed.", content)}


def payment_receipt(*, amount: str, plan: str, invoice_no: str, paid_on: str,
                    period: str | None = None, cta_url: str = f"{APP_URL}/settings/billing",
                    name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    rows = [("Plan", plan), ("Amount", amount), ("Invoice", invoice_no), ("Paid on", paid_on)]
    if period:
        rows.append(("Billing period", period))
    content = (
        _kicker("Payment received")
        + _heading("Thanks &mdash; your payment is confirmed")
        + _p(hello)
        + _p(f"We&rsquo;ve received your payment for {BRAND_NAME}. Here&rsquo;s your receipt.")
        + _detail_card(rows, accent=True)
        + _secondary_button("View billing", cta_url)
    )
    text = (f"{hello}\n\nPayment received for {BRAND_NAME}.\n"
            f"Plan: {plan}\nAmount: {amount}\nInvoice: {invoice_no}\nPaid on: {paid_on}\n"
            + (f"Period: {period}\n" if period else "")
            + f"\nBilling: {cta_url}\n\n— {BRAND_NAME}")
    return {"subject": f"Payment received — {BRAND_NAME} ({invoice_no})",
            "text": text,
            "html": _wrap(f"Receipt: {amount} for {plan}.", content)}


def trial_ending(*, days_left: int, plan: str = "Pro", cta_url: str = f"{APP_URL}/settings/billing",
                 name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    content = (
        _kicker(f"{days_left} day{'s' if days_left != 1 else ''} left")
        + _heading(f"Your trial ends in {days_left} day{'s' if days_left != 1 else ''}")
        + _p(hello)
        + _p(f"Your {BRAND_NAME} trial is almost up. Add a plan to keep your matters, "
             "drafts and hearings running without interruption.")
        + _button(f"Continue on {plan}", cta_url)
        + _p("Questions about which plan fits your practice? Just reply &mdash; we&rsquo;re happy to help.")
    )
    text = (f"{hello}\n\nYour {BRAND_NAME} trial ends in {days_left} day(s).\n"
            f"Keep going: {cta_url}\n\n— {BRAND_NAME}")
    return {"subject": f"Your {BRAND_NAME} trial ends in {days_left} day"
                       f"{'s' if days_left != 1 else ''}",
            "text": text,
            "html": _wrap(f"Your trial ends in {days_left} day(s) — keep your chambers running.", content)}


# ── Marketing (newsletter + promotions) ──────────────────────────────────────

def newsletter(*, edition: str, intro: str, articles: list,
               cta_url: str = APP_URL, name: str | None = None) -> dict:
    """articles = [(kicker, title, excerpt, url), ...]"""
    hello = f"Hi {name}," if name else "Hi there,"
    arts = ''.join(_article(k, t, e, u) for k, t, e, u in articles)
    content = (
        _kicker(f"The Docket &middot; {edition}")
        + _heading("The Docket")
        + _p(hello)
        + _p(intro)
        + f'<div style="height:8px;"></div>'
        + arts
        + _secondary_button("Read all updates", cta_url)
    )
    tlines = "\n".join(f"- {t}: {u}" for _, t, _, u in articles)
    text = (f"{hello}\n\nThe Docket — {edition}\n\n{intro}\n\n{tlines}\n\n"
            f"More: {cta_url}\n\n— {BRAND_NAME}\n{TAGLINE}")
    return {"subject": f"The Docket — {edition}",
            "text": text,
            "html": _wrap(intro[:90], content, marketing=True),
            "list_unsubscribe": UNSUBSCRIBE_URL}


def promotion(*, headline: str, body: str, offer: str | None = None,
              cta_label: str = "Claim offer", cta_url: str = APP_URL,
              name: str | None = None) -> dict:
    hello = f"Hi {name}," if name else "Hi there,"
    offer_block = ""
    if offer:
        offer_block = (
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'border="0" style="margin:18px 0 8px;"><tr>'
            f'<td align="center" style="padding:22px;border:1.5px dashed {NAVY};'
            f'border-radius:12px;background:{PAPER};">'
            f'<div style="font-family:{_SERIF};font-size:24px;font-weight:700;color:{NAVY};">{offer}</div>'
            f'</td></tr></table>'
        )
    content = (
        _kicker("LexAmplify update")
        + _heading(headline)
        + _p(hello)
        + _p(body)
        + offer_block
        + _button(cta_label, cta_url)
        + _p("Prefer fewer emails like this? You can update your preferences any time "
             "using the link below.")
    )
    text = (f"{hello}\n\n{headline}\n\n{body}\n"
            + (f"\n{offer}\n" if offer else "")
            + f"\n{cta_label}: {cta_url}\n\n— {BRAND_NAME}\n{TAGLINE}")
    return {"subject": headline,
            "text": text,
            "html": _wrap(body[:90], content, marketing=True),
            "list_unsubscribe": UNSUBSCRIBE_URL}


# ── Demo booking (client confirmation + internal team alert) ──────────────────

def demo_booking_client(*, name: str | None = None, date: str | None = None,
                        time: str | None = None, duration: str = "30 minutes",
                        meeting_url: str | None = None, host: str | None = None,
                        cta_url: str = SITE_URL) -> dict:
    """Confirmation to the advocate who booked/requested a LexAmplify demo.

    If `date`/`time` are given, it reads as a confirmed slot; otherwise it reads
    as 'request received, we'll reach out to schedule'."""
    hello = f"Hi {name}," if name else "Hi there,"
    scheduled = bool(date and time)

    rows: list = []
    if scheduled:
        rows.append(("When", f"{date} &middot; {time}"))
        rows.append(("Duration", duration))
    if host:
        rows.append(("Your host", host))
    if meeting_url:
        rows.append(("Where", "Online &mdash; link below"))

    if scheduled:
        lead_line = (
            f"Your {BRAND_NAME} demo is confirmed. We&rsquo;ll walk you through how "
            "advocates turn a case file into court-ready drafts, review contracts "
            "against Indian law, and run every matter from one place &mdash; built "
            "around your practice."
        )
        kicker_txt = "Demo confirmed"
        heading_txt = "Your demo is booked"
        preheader = f"Your LexAmplify demo is confirmed for {date}, {time}."
        subject = f"Your {BRAND_NAME} demo is booked"
    else:
        lead_line = (
            f"Thanks for your interest in {BRAND_NAME}. We&rsquo;ve received your "
            "demo request and a member of our team will reach out shortly to find "
            "a time that suits you."
        )
        kicker_txt = "Request received"
        heading_txt = "We&rsquo;ve got your demo request"
        preheader = "We received your LexAmplify demo request — we'll be in touch to schedule."
        subject = f"We received your {BRAND_NAME} demo request"

    content = _kicker(kicker_txt) + _heading(heading_txt) + _p(hello) + _p(lead_line)
    if rows:
        content += _detail_card(rows, accent=True)
    if scheduled and meeting_url:
        content += _button("Join the demo", meeting_url)
        content += _link_fallback(meeting_url)
    else:
        content += _secondary_button("Explore LexAmplify", cta_url)
    content += _p("Have something specific you&rsquo;d like us to cover? Just reply "
                  "to this email &mdash; a real person reads every one.")

    text_rows = ""
    if scheduled:
        text_rows += f"When: {date}, {time}\nDuration: {duration}\n"
    if host:
        text_rows += f"Host: {host}\n"
    if scheduled and meeting_url:
        text_rows += f"Join: {meeting_url}\n"
    text = (
        f"{hello}\n\n"
        + ("Your LexAmplify demo is confirmed.\n" if scheduled
           else "Thanks for your interest in LexAmplify. We received your demo "
                "request and will reach out shortly to schedule.\n")
        + (f"\n{text_rows}" if text_rows else "")
        + ("" if (scheduled and meeting_url) else f"\nExplore: {cta_url}\n")
        + "\nHave something specific to cover? Just reply to this email.\n\n"
        f"— {BRAND_NAME}\n{TAGLINE}"
    )
    return {"subject": subject, "text": text, "html": _wrap(preheader, content)}


def demo_booking_admin(*, lead_name: str, email: str, phone: str | None = None,
                       firm: str | None = None, practice_area: str | None = None,
                       preferred: str | None = None, message: str | None = None,
                       source: str = "Website", cta_url: str = f"{APP_URL}/admin") -> dict:
    """Internal alert to the LexAmplify team when a demo is booked/requested.
    All lead-supplied values are HTML-escaped (externally sourced data)."""
    n  = _esc(lead_name)
    em = _esc(email)
    rows = [("Name", n), ("Email", f'<a href="mailto:{em}" style="color:{NAVY};text-decoration:none;">{em}</a>')]
    if phone:
        ph = _esc(phone)
        rows.append(("Phone", f'<a href="tel:{ph}" style="color:{NAVY};text-decoration:none;">{ph}</a>'))
    if firm:
        rows.append(("Firm / practice", _esc(firm)))
    if practice_area:
        rows.append(("Practice area", _esc(practice_area)))
    if preferred:
        rows.append(("Preferred time", _esc(preferred)))
    rows.append(("Source", _esc(source)))

    msg_block = ""
    if message:
        msg_block = (
            f'<div style="font-family:{_SERIF};font-size:15px;color:{INK};font-weight:700;'
            f'margin:24px 0 8px;">What they wrote</div>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'border="0" style="margin:0 0 8px;"><tr><td '
            f'style="padding:16px 18px;border:1px solid {RULE};border-left:3px solid {NAVY};'
            f'border-radius:10px;background:{PAPER};font-family:{_SANS};font-size:14px;'
            f'line-height:1.6;color:{MUTED};">{_esc(message)}</td></tr></table>'
        )

    content = (
        _kicker("New demo booking")
        + _heading("New demo request")
        + _p(f"A new demo request just came in via <strong>{_esc(source)}</strong>. "
             "Reach out while it&rsquo;s warm &mdash; details below.")
        + _detail_card(rows, accent=True)
        + msg_block
        + _button("Open admin", cta_url)
        + _p(f"Reply directly to <a href=\"mailto:{em}\" style=\"color:{NAVY};\">{em}</a> "
             "to reach the lead.")
    )
    text_lines = [f"Name: {lead_name}", f"Email: {email}"]
    if phone:          text_lines.append(f"Phone: {phone}")
    if firm:           text_lines.append(f"Firm/practice: {firm}")
    if practice_area:  text_lines.append(f"Practice area: {practice_area}")
    if preferred:      text_lines.append(f"Preferred time: {preferred}")
    text_lines.append(f"Source: {source}")
    text = (
        f"New demo request via {source}.\n\n"
        + "\n".join(text_lines)
        + (f"\n\nWhat they wrote:\n{message}\n" if message else "")
        + f"\n\nAdmin: {cta_url}\n\n— {BRAND_NAME}"
    )
    return {"subject": f"New demo booking — {lead_name}" + (f" ({firm})" if firm else ""),
            "text": text,
            "html": _wrap(f"New demo request from {lead_name}" + (f" at {firm}" if firm else "") + ".", content)}
