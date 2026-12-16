# Email deliverability — send from lexamplify.com via Resend (GoDaddy DNS)

Goal: send transactional + marketing email from `no-reply@lexamplify.com` that
lands in the inbox, not spam. We use **Resend** as the sending service (no
mailbox needed to send) and keep `lexamplify@gmail.com` for receiving replies.

Current state (checked 2026-12-02):
- Sending FROM `no-reply@lexamplify.in` — no SPF/DKIM/DMARC → spam.
- `lexamplify.com`: DNS at **GoDaddy** (ns41/ns42.domaincontrol.com),
  DMARC = `p=reject`, no SPF, no DKIM. MX = Zoho (unused by us for sending).
- No mailboxes exist; only `lexamplify@gmail.com`.

Why Resend: built for app-sent email, free tier (3,000/mo, 100/day), instant
domain verification, and it speaks **SMTP** so our existing mailer works with
only env-var changes. A plain @gmail.com CANNOT send authenticated mail as
@lexamplify.com (DMARC p=reject would bounce it), so a sending service is required.

---

## Step 1 — Create a Resend account + add the domain
1. Sign up at https://resend.com (free).
2. **Domains → Add Domain** → enter `lexamplify.com`.
3. Resend shows a set of DNS records to add (generated for your account),
   typically:
   - An **MX** + **TXT (SPF)** on a sending subdomain like `send.lexamplify.com`.
   - A **DKIM** record `resend._domainkey` (TXT or CNAME).
   - (Optional) a DMARC suggestion — you already have `p=reject`, keep it.

## Step 2 — Add those records in GoDaddy
GoDaddy → **Domain Portfolio → lexamplify.com → DNS → Add New Record**, one per
record Resend listed. For each:
- **Name/Host**: the part before `.lexamplify.com` (e.g. `send`, `resend._domainkey`).
- **Type / Value**: exactly as Resend shows (TXT / MX / CNAME).
- TTL: 1 Hour.

> Paste DKIM values as a single line — GoDaddy handles long TXT automatically.
> Keep only ONE `v=spf1` record on the root; Resend's SPF goes on the `send`
> subdomain, so it won't conflict with the root.

## Step 3 — Verify in Resend
Back in Resend → **Verify** the domain. It flips to "Verified" once GoDaddy
propagates (5–30 min).

## Step 4 — API key → server env
Resend → **API Keys → Create** (sending permission). Then edit
`/etc/lexamplify/backend.env` on the EC2 box:
```
MAIL_FROM=no-reply@lexamplify.com
MAIL_FROM_NAME=LexAmplify
MAIL_REPLY_TO=lexamplify@gmail.com     # replies land in the Gmail you have
SMTP_HOST=smtp.resend.com
SMTP_PORT=587
SMTP_USER=resend
SMTP_PASSWORD=<your Resend API key>    # the API key IS the SMTP password
```
Restart: `sudo systemctl restart lexamplify-backend`

No application code change is needed — the mailer already speaks SMTP.

## Step 5 — Verify end-to-end
- Trigger an email to a Gmail address → **⋮ Show original** → confirm
  **SPF: PASS, DKIM: PASS, DMARC: PASS**, signing domain `lexamplify.com`.
- Or send to https://www.mail-tester.com for a 10/10 check.

---

## Notes
- `no-reply@lexamplify.com` needs no mailbox — Resend sends it; replies go to
  `lexamplify@gmail.com` via Reply-To.
- Free tier = 3,000 emails/month. For bigger marketing blasts, upgrade Resend
  or add Amazon SES later; transactional stays on Resend.
- The app already stamps Date / Message-ID / Reply-To and a one-click
  List-Unsubscribe on marketing mail.
