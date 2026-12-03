"""
routes/auth_routes.py
Blueprint: /api/auth
  POST /api/auth/signup            — legacy alias, same User-model path as /register (server-rendered templates only)
  POST /api/auth/register          — create account, issues HttpOnly cookie session
  POST /api/auth/login             — verify credentials, issues HttpOnly cookie session
  POST /api/auth/logout            — clears cookie session
  POST /api/auth/refresh           — rotates a new access cookie from the refresh cookie
  GET  /api/auth/me                — current session identity (cookie-derived), for zero-friction reload
  POST /api/auth/forgot-password   — rate-limited, always returns a generic response (anti-enumeration)
  POST /api/auth/reset-password    — consumes a signed reset token, sets a new password

All five persist through the real SQLAlchemy `User` model (see models/user.py),
which reaches whatever DATABASE_URL is configured — Neon Postgres in
production. This used to NOT be true: register/login/me/forgot-password/
reset-password each read and wrote a private raw-sqlite3 file
(instance/database.db) directly, completely bypassing `db`/`User` — the actual
root cause of registrations never appearing in the Neon `users` table (the
code was never trying to reach it). services/legacy_user_migration.py
carries over anyone who registered through that old path.

JWTs live ONLY in HttpOnly cookies — never in a JSON response body, never
in localStorage. CSRF double-submit is enforced by Flask-JWT-Extended's
built-in cookie-CSRF protection (JWT_COOKIE_CSRF_PROTECT, configured in
app.py): a companion non-HttpOnly `csrf_access_token` cookie is set
alongside the HttpOnly JWT cookie, and every state-changing request must
echo its value back in the X-CSRF-TOKEN header or Flask-JWT-Extended
rejects it — a cookie alone (which a CSRF attacker's cross-site form can
trigger the browser into sending automatically) is never sufficient.
"""
import os
import re
import secrets
import time
from datetime import datetime, timedelta

from flask import Blueprint, current_app, request, jsonify
from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
    set_access_cookies,
    set_refresh_cookies,
    unset_jwt_cookies,
    jwt_required,
    get_jwt_identity,
    get_jwt,
)
from sqlalchemy.exc import DBAPIError
from werkzeug.security import generate_password_hash, check_password_hash
from database import db
from models.user import User
from models.phone_otp import PhoneOtp
from utils.limiter import limiter
from utils.mailer import send_email
from utils import email_templates as _mail_tpl
from utils.sms import send_otp_sms, sms_configured, widget_mode, widget_public_config, verify_widget_token
from utils.tokens import (
    generate_login_step_token, verify_login_step_token,
    generate_reset_token, verify_reset_token, reset_fingerprint_matches,
    generate_phone_token, verify_phone_token, hmac_hex,
)

auth_bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
MAX_PASSWORD_LEN = 128  # bcrypt-style hashes get slow on huge inputs - cap it (DoS guard)
# A throwaway hash verified when the email is unknown, so /login spends the SAME
# (deliberately slow) password-verification time whether or not the account
# exists — closing the timing side-channel that otherwise enumerated emails
# despite the identical 401 message. Computed once at import.
_DUMMY_PW_HASH = generate_password_hash("timing-equalizer-not-a-real-password")
# Registration rejects a duplicate without saying WHICH identifier (email or
# phone) already exists, so the response body no longer confirms a specific
# email->account or phone->account link (the phone wording in particular
# directly confirmed a number was registered). It stays a 409 because the
# sign-up form (Signup.jsx / LoginPage.jsx) reads this to tell the person to
# sign in instead; fully hiding existence would require a deferred
# email-verification signup that breaks the current create-then-auto-login flow.
_DUPLICATE_ACCOUNT_ERROR = {
    "error": "An account with these details already exists. Try signing in instead.",
    "code": "ACCOUNT_EXISTS",
}
OTP_TTL = timedelta(minutes=5)
OTP_RESEND_COOLDOWN = timedelta(seconds=30)
OTP_MAX_ATTEMPTS = 5
OTP_MAX_SENDS_PER_HOUR = 5
OTP_MAX_GUESSES_PER_HOUR = 15   # across every code issued to one number


def _phone_otp_required() -> bool:
    """New accounts must prove they own the mobile number once an SMS provider
    is configured (PHONE_OTP_REQUIRED=true/false overrides). Without a provider
    nobody could ever receive a code, so signup stays open rather than locking
    every new advocate out."""
    flag = (os.getenv("PHONE_OTP_REQUIRED") or "auto").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    return sms_configured()


def normalize_phone(raw):
    """Indian mobile numbers -> E.164 (+91XXXXXXXXXX). Returns None if invalid.
    Accepts '98765 43210', '+91 98765-43210', '09876543210', '919876543210'."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    return None


def _phone_variants(e164):
    ten = e164[-10:]
    return [e164, ten, f"91{ten}", f"0{ten}", f"+91 {ten}", f"+91 {ten[:5]} {ten[5:]}"]


def _user_by_phone(e164, verified_only=True):
    """Account that owns this number. Only numbers the holder proved with a code
    count by default: an unverified number is a contact detail, not an identity."""
    q = User.query.filter(User.phone.in_(_phone_variants(e164)))
    if verified_only:
        q = q.filter(User.phone_verified.is_(True))
    return q.first()


def _is_production() -> bool:
    return os.getenv("FLASK_ENV") == "production" or os.getenv("RENDER") == "true"


def _frontend_origin(requested):
    """Where emailed links point. The browser-supplied origin is only honoured
    if it is on the allow-list - otherwise anyone could request a reset for a
    victim with frontend_origin=https://evil.example and receive the live
    reset token in the victim's inbox link (account takeover)."""
    allowed = [o.strip().rstrip("/") for o in (os.getenv("FRONTEND_ORIGINS") or "").split(",") if o.strip()]
    # The live app is app.lexamplify.com. Read FRONTEND_URL / APP_PUBLIC_URL
    # first (the box sets APP_PUBLIC_URL=https://app.lexamplify.com), and never
    # default to the wrong TLD — a reset email pointing at app.lexamplify.in sent
    # users to a dead domain.
    default = (os.getenv("FRONTEND_URL") or os.getenv("APP_PUBLIC_URL") or "https://app.lexamplify.com").rstrip("/")
    candidate = (requested or "").strip().rstrip("/")
    if candidate and (candidate == default or candidate in allowed):
        return candidate
    if not _is_production() and re.match(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$", candidate):
        return candidate
    return default


@auth_bp.route("/signup", methods=["POST"])
def signup():
    # Retired. This legacy endpoint returned a bearer token in the response
    # body, skipped the password rules and let the CALLER choose their own
    # `role`. The React app uses /register.
    return jsonify({"error": "This endpoint has been retired. Use /api/auth/register."}), 410


@auth_bp.route("/config", methods=["GET"])
def auth_config():
    """Public, non-sensitive switches the sign-in page needs to decide what to show."""
    out = {"phone_otp_required": _phone_otp_required(), "sms_enabled": sms_configured(), "otp_mode": "api"}
    if widget_mode() and sms_configured():
        out["otp_mode"] = "widget"
        out["msg91_widget"] = widget_public_config()   # public browser values, not secrets
    return jsonify(out), 200


def _widget_proof(phone, access_token):
    """True if MSG91's widget confirmed this number with a fresh, never-used access
    token. Each token works once: a captured token cannot be replayed."""
    token = (access_token or "").strip() if isinstance(access_token, str) else ""
    if not token or not (widget_mode() and sms_configured()):
        return False
    marker = hmac_hex(token, "widget")
    if PhoneOtp.query.filter_by(purpose="widget_used", code_hash=marker).first():
        return False
    if not verify_widget_token(token, phone, normalize_phone):
        return False
    db.session.add(PhoneOtp(phone=phone, purpose="widget_used", code_hash=marker, consumed=True,
                            expires_at=datetime.utcnow() + timedelta(days=1)))
    db.session.commit()
    return True


# ── Phone OTP ────────────────────────────────────────────────────────────────
@auth_bp.route("/otp/send", methods=["POST"])
@limiter.limit("5/minute")
@limiter.limit("20/hour")
def otp_send():
    """Send a 6-digit code to a mobile number.
    purpose='signup': number must not belong to an account yet.
    purpose='login' : number must belong to an account.
    Either way the response is the same generic 200, so this endpoint cannot be
    used to discover which numbers are registered."""
    if widget_mode():
        # In widget mode MSG91 sends and checks the code from the browser.
        return jsonify({"error": "Codes are sent by the verification widget.", "code": "USE_WIDGET"}), 400
    data = request.get_json(silent=True) or {}
    purpose = data.get("purpose")
    phone = normalize_phone(data.get("phone"))
    if purpose not in ("signup", "login") or not phone:
        return jsonify({"error": "Enter a valid 10-digit Indian mobile number."}), 400

    generic = {"message": "If this number can receive a code, it is on its way.", "resend_in": int(OTP_RESEND_COOLDOWN.total_seconds())}
    try:
        exists = _user_by_phone(phone) is not None   # verified holders only
        if (purpose == "login" and not exists) or (purpose == "signup" and exists):
            return jsonify(generic), 200

        last = (PhoneOtp.query.filter_by(phone=phone, purpose=purpose)
                .order_by(PhoneOtp.created_at.desc()).first())
        if last and datetime.utcnow() - last.created_at < OTP_RESEND_COOLDOWN:
            return jsonify(generic), 200
        # Per-number cap, independent of who is asking: stops SMS-bombing a victim
        # and bounds how many guesses can ever be made against one number per hour.
        # Answers with the same generic 200 so the cap itself reveals nothing.
        hour_ago = datetime.utcnow() - timedelta(hours=1)
        sent_last_hour = PhoneOtp.query.filter(
            PhoneOtp.phone == phone, PhoneOtp.purpose == purpose, PhoneOtp.created_at >= hour_ago).count()
        if sent_last_hour >= OTP_MAX_SENDS_PER_HOUR:
            return jsonify(generic), 200

        code = f"{secrets.randbelow(1_000_000):06d}"
        db.session.add(PhoneOtp(
            phone=phone, purpose=purpose, code_hash=hmac_hex(f"{phone}:{purpose}:{code}", "otp"),
            expires_at=datetime.utcnow() + OTP_TTL,
        ))
        db.session.commit()
        if not send_otp_sms(phone, code) and sms_configured():
            return jsonify({"error": "We could not send the code right now. Please try again shortly.", "code": "SMS_FAILED"}), 503
        return jsonify(generic), 200
    except Exception as e:
        db.session.rollback()
        print(f"[otp_send] error: {e}")
        return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 500


def _consume_otp(phone, purpose, code):
    """True if `code` is the live, unused code for this number. Counts every
    wrong guess; after OTP_MAX_ATTEMPTS the code is dead and must be re-sent."""
    hour_ago = datetime.utcnow() - timedelta(hours=1)
    guesses = db.session.query(db.func.coalesce(db.func.sum(PhoneOtp.attempts), 0)).filter(
        PhoneOtp.phone == phone, PhoneOtp.purpose == purpose, PhoneOtp.created_at >= hour_ago).scalar() or 0
    if guesses >= OTP_MAX_GUESSES_PER_HOUR:
        return False
    row = (PhoneOtp.query.filter_by(phone=phone, purpose=purpose, consumed=False)
           .order_by(PhoneOtp.created_at.desc()).first())
    if not row or row.expires_at < datetime.utcnow() or row.attempts >= OTP_MAX_ATTEMPTS:
        return False
    row.attempts += 1
    ok = bool(re.fullmatch(r"\d{6}", code or "")) and secrets.compare_digest(
        row.code_hash, hmac_hex(f"{phone}:{purpose}:{code}", "otp"))
    if ok:
        row.consumed = True
    db.session.commit()
    return ok


@auth_bp.route("/otp/verify", methods=["POST"])
@limiter.limit("10/minute")
def otp_verify():
    """Check a signup code. Returns a short-lived signed phone_token that
    /register requires, so the number on the account is one the person holds."""
    data = request.get_json(silent=True) or {}
    phone = normalize_phone(data.get("phone"))
    if not phone:
        return jsonify({"error": "Enter a valid 10-digit Indian mobile number."}), 400
    try:
        if widget_mode():
            proved = _widget_proof(phone, data.get("access_token")) and _user_by_phone(phone) is None
        else:
            proved = _consume_otp(phone, "signup", (data.get("code") or "").strip())
        if not proved:
            return jsonify({"error": "That code is incorrect or has expired.", "code": "OTP_INVALID"}), 400
        return jsonify({"phone": phone, "phone_token": generate_phone_token(phone)}), 200
    except Exception as e:
        db.session.rollback()
        print(f"[otp_verify] error: {e}")
        return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 500


@auth_bp.route("/otp/login", methods=["POST"])
@limiter.limit("10/minute")
def otp_login():
    """Sign in with mobile number + code (no password)."""
    data = request.get_json(silent=True) or {}
    phone = normalize_phone(data.get("phone"))
    if not phone:
        return jsonify({"error": "Enter a valid 10-digit Indian mobile number."}), 400
    try:
        user = _user_by_phone(phone)
        step = verify_login_step_token(data.get("login_token") or "") if data.get("login_token") else None
        if step:
            # Second request of a two-step sign-in: the SMS code was already spent, the token proves it.
            if not user or step != (user.id, phone):
                return jsonify({"error": "That sign-in has expired. Start again.", "code": "OTP_INVALID"}), 401
        elif not user or not (_widget_proof(phone, data.get("access_token")) if widget_mode()
                              else _consume_otp(phone, "login", (data.get("code") or "").strip())):
            # Same error for "no such account" and "wrong code".
            return jsonify({"error": "That code is incorrect or has expired.", "code": "OTP_INVALID"}), 401
        # Admin-set account hold: a blocked/suspended account cannot sign in.
        _status = (getattr(user, "status", None) or "active").lower()
        if _status in ("blocked", "suspended"):
            _msg = ("This account has been suspended. Please contact support."
                    if _status == "suspended"
                    else "This account has been blocked. Please contact support.")
            return jsonify({"error": _msg, "code": "ACCOUNT_" + _status.upper()}), 403
        # A phone code is one factor. Accounts that switched on authenticator two-step
        # sign-in must still pass it, or SIM-swap would bypass it entirely.
        gate = current_app.extensions.get("lpms_login_gate")
        if gate:
            blocked = _run_login_gate(gate, user, data.get("totp"))
            if blocked:
                body = dict(blocked[0])
                if body.get("code") == "MFA_REQUIRED":
                    body["login_token"] = generate_login_step_token(user.id, phone)
                return jsonify(body), blocked[1]
        _practice_event("lpms_login_event", user, True)
        _stamp_last_login(user)
        return _issue_session_response({"user": {"id": user.id, "email": user.email, "name": user.name}}, user.id)
    except Exception as e:
        db.session.rollback()
        print(f"[otp_login] error: {e}")
        return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 500


def _run_login_gate(gate, user, code):
    """Run the two-step gate. If the gate itself breaks, only let the person in when we can PROVE they have no two-step; if we cannot tell, refuse."""
    try:
        return gate(user, code)
    except Exception as exc:
        print(f"[login] two-step gate error: {exc}")
        probe = current_app.extensions.get("lpms_mfa_probe")
        try:
            has_mfa = bool(probe(user.id)) if probe else False
        except Exception as exc2:
            print(f"[login] could not tell whether two-step is on ({exc2}) - refusing")
            has_mfa = True
        if has_mfa:
            return ({"error": "Two-step sign-in could not be checked. Please contact your administrator.", "code": "MFA_UNAVAILABLE"}, 401)
        return None


def _issue_session_response(payload, user_id, status=200, remember=False, additional_claims=None):
    """Builds the JSON body first, then attaches HttpOnly access+refresh
    JWT cookies to it — the token itself never appears in `payload`.

    remember=True writes PERSISTENT cookies (an explicit Max-Age/Expires equal
    to each token's lifetime) so the session survives a browser restart — that
    is what the sign-in "Remember me" box means. Without it, JWT_SESSION_COOKIE
    defaults to True and the cookies are session cookies the browser drops when
    it closes, which silently logged "remembered" users out on every restart."""
    resp = jsonify(payload)
    _claims = additional_claims or None   # e.g. {"imp_by": admin_id, "imp_email": ...} for admin impersonation
    access_token = create_access_token(identity=str(user_id), additional_claims=_claims)
    refresh_token = create_refresh_token(identity=str(user_id), additional_claims=_claims)
    if remember:
        def _secs(v):
            if hasattr(v, "total_seconds"):
                return int(v.total_seconds())
            try:
                return int(v)
            except (TypeError, ValueError):
                return None
        acc = _secs(current_app.config.get("JWT_ACCESS_TOKEN_EXPIRES"))
        ref = _secs(current_app.config.get("JWT_REFRESH_TOKEN_EXPIRES"))
        set_access_cookies(resp, access_token, max_age=acc)
        set_refresh_cookies(resp, refresh_token, max_age=ref)
    else:
        set_access_cookies(resp, access_token)
        set_refresh_cookies(resp, refresh_token)
    return resp, status


def _stamp_last_login(user):
    """Record last_login_at / last_login_ip for the admin console. Best-effort:
    a genuine sign-in must never fail because this bookkeeping did."""
    try:
        from datetime import datetime as _dt
        user.last_login_at = _dt.utcnow()
        ip = (request.headers.get("X-Forwarded-For", "") or request.remote_addr or "").split(",")[0].strip()
        user.last_login_ip = ip[:64] if ip else None
        db.session.commit()
    except Exception:  # noqa: BLE001
        try:
            db.session.rollback()
        except Exception:  # noqa: BLE001
            pass


def _ensure_personal_firm(user):
    """Give a self-serve user their own practice (firm + senior membership) if
    they don't belong to one yet.

    The signup page promises "Start your chambers on Lexamplify", but
    registration historically created only the User row — no firm, no
    membership. That dead-ended every new account: the dashboard loads, but
    the moment they try to add a client / workspace the API returns
    "You must belong to a firm before creating a workspace." (E_NO_FIRM).

    This bootstraps a solo practice with the user as the senior advocate.
    Idempotent (skips if an active membership already exists) and best-effort —
    a failure here is logged but never blocks sign-in or registration. Called
    from both register (new users) and login (heals accounts created before
    this fix)."""
    try:
        from flask import current_app
        from utils import lpms_store as L
        db_path = current_app.extensions.get("lpms_db_path") or os.path.join("instance", "database.db")
        conn = L.connect(db_path)
        # Take explicit control of the transaction so the check-then-insert is
        # atomic: register and the SPA's immediate login can both call this for a
        # brand-new user at nearly the same time. BEGIN IMMEDIATE acquires the
        # write lock before the SELECT, so the second caller blocks, then sees the
        # membership the first committed and skips — no duplicate/orphan firm.
        conn.isolation_level = None
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id FROM lpms_members WHERE user_id = ? AND active = 1 LIMIT 1",
                (user.id,),
            ).fetchone()
            if existing:
                conn.execute("ROLLBACK")
                return
            name = (user.name or (user.email or "").split("@")[0] or "Advocate").strip()
            parts = name.split()
            firm_name = (f"{parts[0]} Chambers" if parts else "My Chambers")[:120]
            now = L.now_iso()
            fid = conn.execute(
                "INSERT INTO lpms_firms (name, owner_user_id, settings, created_at) VALUES (?,?,?,?)",
                (firm_name, user.id, "{}", now),
            ).lastrowid
            mid = conn.execute(
                "INSERT INTO lpms_members (firm_id, user_id, role, name, email, phone, active, email_notify, managed, created_by, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (fid, user.id, "senior", name[:120], user.email, getattr(user, "phone", None), 1, 1, 0, user.id, now),
            ).lastrowid
            L.set_current_practice(conn, user.id, mid)
            conn.execute("COMMIT")
            current_app.logger.info(f"ensure_personal_firm: bootstrapped firm {fid} (member {mid}) for user {user.id}")
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        try:
            from flask import current_app
            current_app.logger.warning(
                f"ensure_personal_firm skipped for user {getattr(user, 'id', None)}: {type(e).__name__}: {e}"
            )
        except Exception:
            pass


def _claim_pending_invites(user):
    """Turn any pending firm_invites for this user's email into active
    memberships, so an invited teammate JOINS the inviting firm on their first
    sign-in (native or Clerk) instead of only getting a solo practice. Lands
    them in the invited firm by default. Idempotent + best-effort — never blocks
    sign-in. Call this BEFORE _ensure_personal_firm (which then skips because an
    active membership now exists)."""
    try:
        from flask import current_app
        from utils import lpms_store as L
        email = (getattr(user, "email", "") or "").strip().lower()
        if not email:
            return
        db_path = current_app.extensions.get("lpms_db_path") or os.path.join("instance", "database.db")
        conn = L.connect(db_path)
        conn.isolation_level = None
        try:
            invites = L.rows(conn, "SELECT * FROM firm_invites WHERE lower(email) = ? AND accepted_at IS NULL", (email,))
            if not invites:
                return
            claimed_mid = None
            for inv in invites:
                now = L.now_iso()
                existing = L.one(conn, "SELECT id FROM lpms_members WHERE firm_id = ? AND user_id = ? AND active = 1",
                                 (inv["firm_id"], user.id))
                if existing:
                    claimed_mid = claimed_mid or existing["id"]
                else:
                    name = ((inv["name"] or getattr(user, "name", "") or email.split("@")[0]) or "Advocate").strip()[:120]
                    mid = conn.execute(
                        "INSERT INTO lpms_members (firm_id, user_id, role, name, email, active, email_notify, managed, created_by, created_at) "
                        "VALUES (?,?,?,?,?,1,1,0,?,?)",
                        (inv["firm_id"], user.id, inv["role"], name, user.email, inv["invited_by"], now),
                    ).lastrowid
                    claimed_mid = claimed_mid or mid
                conn.execute("UPDATE firm_invites SET accepted_at = ? WHERE id = ?", (now, inv["id"]))
            if claimed_mid:
                conn.execute(
                    "INSERT INTO lpms_current (user_id, member_id) VALUES (?, ?) "
                    "ON CONFLICT(user_id) DO UPDATE SET member_id = excluded.member_id",
                    (user.id, claimed_mid))
            conn.commit()
            current_app.logger.info(f"claimed {len(invites)} invite(s) for user {user.id} ({email})")
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        try:
            from flask import current_app
            current_app.logger.warning(f"_claim_pending_invites skipped for {getattr(user,'id',None)}: {type(e).__name__}: {e}")
        except Exception:
            pass


@auth_bp.route('/register', methods=['POST'])
@limiter.limit("10/hour")
def register_user():
    try:
        data = request.get_json(silent=True) or {}
        email = (data.get('email') or '').strip().lower()
        password = data.get('password') or ''
        name = (data.get('name') or data.get('full_name') or (email.split('@')[0] if email else '')).strip()

        if not email or not password:
            return jsonify({"error": "Email and password required"}), 400
        if not EMAIL_RE.match(email) or len(email) > 120:
            return jsonify({"error": "Enter a valid email address."}), 400
        if len(password) < 8:
            return jsonify({"error": "Password must be at least 8 characters."}), 400
        if len(password) > MAX_PASSWORD_LEN:
            return jsonify({"error": f"Password must be at most {MAX_PASSWORD_LEN} characters."}), 400
        if not name or len(name) > 120:
            return jsonify({"error": "Enter your full name (up to 120 characters)."}), 400

        # Mobile number: when SMS is live it must be the one the person just
        # verified with a code; otherwise it is stored as a normalised number.
        phone = normalize_phone(data.get('phone'))
        if data.get('phone') and not phone:
            return jsonify({"error": "Enter a valid 10-digit Indian mobile number."}), 400
        if _phone_otp_required():
            verified = verify_phone_token(data.get('phone_token') or '')
            if not phone or verified != phone:
                return jsonify({"error": "Please verify your mobile number with the code we send you.", "code": "PHONE_NOT_VERIFIED"}), 400

        if User.query.filter_by(email=email).first():
            # Generic + field-agnostic: does not reveal it was the email that collided.
            return jsonify(_DUPLICATE_ACCOUNT_ERROR), 409
        # Only a number somebody has already proved blocks a new claim. Anyone who
        # proves a number now takes it over from unverified entries (typos, squatting).
        phone_proved = bool(phone) and _phone_otp_required()
        if phone and _user_by_phone(phone):
            # Same generic response as the email collision above, so register
            # does not separately confirm a phone->account link.
            return jsonify(_DUPLICATE_ACCOUNT_ERROR), 409

        user = User(
            email=email,
            password=generate_password_hash(password),
            name=name,
            phone=phone,
            phone_verified=phone_proved,
        )
        try:
            if phone_proved:
                User.query.filter(User.phone.in_(_phone_variants(phone)), User.phone_verified.is_(False)).update(
                    {"phone": None}, synchronize_session=False)
            db.session.add(user)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print(f"[register] commit failed: {e}")
            return jsonify({"error": "Registration failed. Please try again.", "code": "INTERNAL_ERROR"}), 500

        # If they were invited to a firm, join it; otherwise a brand-new
        # advocate gets their own solo practice (E_NO_FIRM otherwise).
        _claim_pending_invites(user)
        _ensure_personal_firm(user)

        return _issue_session_response(
            {"message": "Account created.", "user": {"id": user.id, "email": user.email, "name": user.name, "phone": user.phone}},
            user.id, status=201,
        )
    except Exception as e:
        db.session.rollback()
        print(f"[register] error: {e}")
        return jsonify({"error": "Registration failed. Please try again.", "code": "INTERNAL_ERROR"}), 500


def _practice_event(name, user, ok, reason=None):
    """Tell the Practice module about a sign-in (it keeps the login history). Never raises."""
    fn = current_app.extensions.get(name)
    if fn and user is not None:
        try:
            fn(user, ok, reason)
        except Exception as exc:
            print(f"[login] practice log skipped: {exc}")


@auth_bp.route('/login', methods=['POST'])
@limiter.limit("10/minute")
def login_user():
    try:
        data = request.get_json(silent=True) or {}
        email = (data.get('email') or data.get('username') or '').strip().lower()
        password = data.get('password') or ''

        if not email or not password:
            return jsonify({"error": "Missing credentials"}), 400

        # A Neon database that went to sleep (or dropped an idle pooled connection) fails the first query
        # with an OperationalError; the same query a moment later succeeds. Retry once on a fresh
        # connection before giving up, so the person never sees that first failure.
        try:
            user = User.query.filter_by(email=email).first()
        except DBAPIError:
            db.session.rollback()
            db.session.remove()
            user = User.query.filter_by(email=email).first()

        # No auto-creation on login — an unrecognized email is a straight
        # 401, same message as a wrong password, so a brute-forcer can't
        # use this endpoint to enumerate which emails have accounts.
        if not user:
            # Run a dummy verification so an unknown email takes the same time as
            # a known one with a wrong password — no timing enumeration.
            check_password_hash(_DUMMY_PW_HASH, password)
            _practice_event("lpms_login_event", None, False, "No such user")
            return jsonify({"error": "Invalid email or password."}), 401
        if not check_password_hash(user.password, password):
            _practice_event("lpms_login_event", user, False, "Wrong password")
            return jsonify({"error": "Invalid email or password."}), 401

        # Admin-set account hold: a blocked/suspended account cannot sign in.
        _status = (getattr(user, "status", None) or "active").lower()
        if _status in ("blocked", "suspended"):
            _practice_event("lpms_login_event", user, False, f"Account {_status}")
            _msg = ("This account has been suspended. Please contact support."
                    if _status == "suspended"
                    else "This account has been blocked. Please contact support.")
            return jsonify({"error": _msg, "code": "ACCOUNT_" + _status.upper()}), 403

        # Practice module: two-step sign-in (TOTP) for accounts that turned it on. Only an explicit "code needed / wrong code"
        # stops the login; a problem inside the Practice module never locks anyone out of the app.
        gate = current_app.extensions.get("lpms_login_gate")
        if gate:
            blocked = _run_login_gate(gate, user, data.get("otp"))
            if blocked:
                return jsonify(blocked[0]), blocked[1]
        _practice_event("lpms_login_event", user, True)

        # Claim any firm invitations for this email, then heal accounts that
        # never had a practice so a returning user can still create clients.
        _claim_pending_invites(user)
        _ensure_personal_firm(user)
        _stamp_last_login(user)

        return _issue_session_response(
            {"user": {"id": user.id, "email": user.email, "name": user.name}},
            user.id,
            remember=bool(data.get("remember", False)),
        )
    except DBAPIError as e:
        # The database is still waking up: say so (503), which the login page retries by itself.
        db.session.rollback()
        print(f"[login] database not ready: {e}")
        return jsonify({"error": "The database is waking up. Please try again in a few seconds.", "code": "DB_WAKING"}), 503
    except Exception as e:
        print(f"[login] error: {e}")
        return jsonify({"error": "Sign-in failed. Please try again.", "code": "INTERNAL_ERROR"}), 500


@auth_bp.route('/logout', methods=['POST'])
def logout_user():
    # CSRF double-submit so a cross-site auto-submitting POST can't force-logout
    # the user (a nuisance denial). When a csrf cookie is present the
    # X-CSRF-TOKEN header must match it — a foreign origin can't read the cookie
    # value. With no csrf cookie there's nothing to protect, so just clear
    # whatever cookies exist (lets an already-expired session still sign out).
    cookie_csrf = request.cookies.get('csrf_access_token')
    header_csrf = request.headers.get('X-CSRF-TOKEN') or ''
    if cookie_csrf and not secrets.compare_digest(cookie_csrf, header_csrf):
        return jsonify({"error": True, "code": "CSRF",
                        "message": "Could not sign you out. Please refresh and try again."}), 403
    _revoke_cookie_tokens()
    resp = jsonify({"message": "Logged out."})
    unset_jwt_cookies(resp)
    return resp, 200


def _revoke_cookie_tokens():
    """Record the session's access and refresh tokens as revoked so a copied cookie stops working."""
    from datetime import datetime, timezone
    from flask import request
    from flask_jwt_extended import decode_token
    from database import db
    from models.revoked_token import RevokedToken
    try:
        for cookie in ("access_token_cookie", "refresh_token_cookie"):
            raw = request.cookies.get(cookie)
            if not raw:
                continue
            try:
                payload = decode_token(raw, allow_expired=True)
            except Exception:  # noqa: BLE001 - an invalid cookie has nothing to revoke
                continue
            jti = payload.get("jti")
            exp = datetime.fromtimestamp(payload["exp"], tz=timezone.utc).replace(tzinfo=None)
            if jti and not db.session.query(RevokedToken.id).filter_by(jti=jti).first():
                db.session.add(RevokedToken(jti=jti, expires_at=exp))
            # Mirror into the shared cache so every worker/box rejects this
            # token immediately (and the hot-path check can skip the DB).
            # No-op unless Redis is configured; never blocks sign-out.
            if jti:
                try:
                    from utils.scale_cache import mark_revoked
                    ttl = int((exp - datetime.utcnow()).total_seconds())
                    if ttl > 0:
                        mark_revoked(jti, ttl)
                except Exception:
                    pass
        RevokedToken.query.filter(RevokedToken.expires_at < datetime.utcnow()).delete(synchronize_session=False)
        db.session.commit()
    except Exception:  # noqa: BLE001 - signing out must never fail because bookkeeping did
        db.session.rollback()
        current_app.logger.exception("could not record revoked tokens")


@auth_bp.route('/refresh', methods=['POST'])
@jwt_required(refresh=True)
def refresh_token():
    identity = get_jwt_identity()
    resp = jsonify({"message": "Session refreshed."})
    access_token = create_access_token(identity=identity)
    set_access_cookies(resp, access_token)
    return resp, 200


def _user_payload(user):
    from utils.admin import is_admin_user
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "phone": user.phone,
        "role": user.role,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        # Admin portal: lets the frontend gate the /admin UI and show plan/status.
        "is_admin": is_admin_user(user),
        "status": getattr(user, "status", "active") or "active",
        "plan": getattr(user, "plan", "free") or "free",
        "plan_status": getattr(user, "plan_status", "none") or "none",
    }


@auth_bp.route('/me', methods=['GET'])
@jwt_required()
def current_user():
    """Cookie-derived identity check — lets the frontend confirm an
    existing session on page load without ever touching localStorage."""
    user_id = get_jwt_identity()
    try:
        user = User.query.get(int(user_id))
        if not user:
            return jsonify({"error": "Session user not found."}), 404
        payload = _user_payload(user)
        # If this session was minted by an admin "log in as user", surface who —
        # the frontend shows a persistent "Viewing as …" banner with a Stop action.
        try:
            claims = get_jwt() or {}
            if claims.get("imp_by"):
                payload["impersonated_by"] = claims.get("imp_email") or f"admin #{claims.get('imp_by')}"
        except Exception:  # noqa: BLE001
            pass
        return jsonify({"user": payload}), 200
    except Exception as e:
        print(f"[auth] unexpected error: {e}")
        return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 500


@auth_bp.route('/me', methods=['PATCH'])
@jwt_required()
def update_current_user():
    """Account Settings → Profile: updates the advocate's own display name
    and phone number. Email is intentionally read-only here — it is the
    sign-in identity, so changing it belongs in a dedicated, verified flow,
    not a quiet profile-form field."""
    user_id = get_jwt_identity()
    try:
        user = User.query.get(int(user_id))
        if not user:
            return jsonify({"error": "Session user not found."}), 404

        data = request.get_json(silent=True) or {}

        if 'name' in data:
            name = (data.get('name') or '').strip()
            if not name:
                return jsonify({"error": "Name cannot be empty."}), 400
            if len(name) > 120:
                return jsonify({"error": "Name is too long."}), 400
            user.name = name

        if 'phone' in data:
            phone = (data.get('phone') or '').strip()
            if phone and len(phone) > 20:
                return jsonify({"error": "Phone number is too long."}), 400
            if (phone or None) != user.phone:
                user.phone = phone or None
                user.phone_verified = False   # a changed number has not been proved

        db.session.commit()
        return jsonify({"user": _user_payload(user)}), 200
    except Exception as e:
        db.session.rollback()
        print(f"[auth] unexpected error: {e}")
        return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 500


@auth_bp.route('/change-password', methods=['POST'])
@jwt_required()
def change_password():
    """Account Settings → Security: change password while already signed
    in (requires the current password), as distinct from the existing
    signed-out forgot/reset-password email flow above."""
    user_id = get_jwt_identity()
    try:
        user = User.query.get(int(user_id))
        if not user:
            return jsonify({"error": "Session user not found."}), 404

        data = request.get_json(silent=True) or {}
        current_password = (data.get('current_password') or '').strip()
        new_password = (data.get('new_password') or '').strip()

        if not current_password or not new_password:
            return jsonify({"error": "Current and new password are required."}), 400
        if len(new_password) < 8:
            return jsonify({"error": "New password must be at least 8 characters."}), 400
        if not check_password_hash(user.password, current_password):
            return jsonify({"error": "Current password is incorrect."}), 401

        user.password = generate_password_hash(new_password)
        user.password_changed_at = int(time.time())  # evict sessions issued before now
        db.session.commit()
        # Reissue THIS session's cookies (fresh iat >= password_changed_at) so the
        # person who just changed their password stays signed in here, while every
        # OTHER outstanding token (older iat) is evicted by the blocklist loader.
        return _issue_session_response({"message": "Password updated."}, user.id)
    except Exception as e:
        db.session.rollback()
        print(f"[auth] unexpected error: {e}")
        return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 500


@auth_bp.route('/forgot-password', methods=['POST'])
@limiter.limit("3/hour")
def forgot_password():
    GENERIC_MESSAGE = {"message": "If an account exists for that email, a reset link has been sent."}
    is_dev = os.getenv('FLASK_ENV') != 'production'
    try:
        data = request.get_json(silent=True) or {}
        email = (data.get('email') or '').strip().lower()
        if not email:
            # Still generic — do not reveal that the request shape itself was wrong
            # in a way that would distinguish "no such field" from "no such user".
            return jsonify(GENERIC_MESSAGE), 200

        user = User.query.filter_by(email=email).first()

        if user:
            reset_token = generate_reset_token(email, user.password)
            frontend_origin = _frontend_origin(data.get('frontend_origin'))
            reset_link = f"{frontend_origin}/login?resetToken={reset_token}"
            _name = (getattr(user, 'full_name', None) or getattr(user, 'name', None) or '').strip() or None
            _mail = _mail_tpl.password_reset(reset_link, name=_name)
            _subject = _mail["subject"]
            _body = _mail["text"]       # plain-text fallback
            _html = _mail["html"]       # branded HTML
            _inline = _mail_tpl.inline_images()   # inline logo (CID)

            # PRODUCTION: send ASYNCHRONOUSLY so the handler returns in constant
            # time whether or not the account exists — a synchronous SMTP
            # round-trip only on the exists-path was a timing side-channel that
            # enumerated real accounts. (send_email logs its own failures.)
            # DEV/TEST (AUTH_EMAIL_ASYNC=false): send synchronously so we can
            # surface the SMTP-not-configured operational gap and so tests can
            # read the captured mail deterministically.
            if os.getenv("AUTH_EMAIL_ASYNC", "true").lower() != "false":
                import threading
                threading.Thread(target=send_email, args=(email, _subject, _body, _html, _inline), daemon=True).start()
            else:
                mail_sent = send_email(email, _subject, _body, _html, _inline)
                if not mail_sent and is_dev:
                    print(f"[forgot_password] SMTP not configured — reset link for {email} was only logged, not emailed.")
                    return jsonify({
                        "error": "Email delivery is not configured (SMTP_HOST unset). Reset link was logged server-side instead.",
                        "code": "MAILER_NOT_CONFIGURED",
                    }), 503

        # Same response, same latency profile whether or not the user exists.
        return jsonify(GENERIC_MESSAGE), 200
    except Exception as e:
        print(f"[forgot_password] internal error: {e}")
        if is_dev:
            print(f"[auth] unexpected error: {e}")
            return jsonify({"error": "Something went wrong. Please try again.", "code": "INTERNAL_ERROR"}), 503
        # Never leak internal errors in production either — an error state
        # must not become a third distinguishable response an enumeration
        # attack could key off.
        return jsonify(GENERIC_MESSAGE), 200


# ── Email template preview (temporary, for the founder demo) ─────────────────
# Sends the branded transactional templates with demo data to a SMALL fixed
# allowlist of addresses. Token-gated AND allowlisted, so even if the token
# leaks it can only ever email these known inboxes (no spam vector). Remove
# once the founder demo is done.
_EMAIL_PREVIEW_TOKEN = "lexamplify-founder-demo"
_EMAIL_PREVIEW_ALLOWLIST = {
    "sharan1114411@gmail.com",
    "saurabhbishnoi9@gmail.com",
}


@auth_bp.route('/email-preview', methods=['POST'])
@limiter.limit("20/hour")
def email_preview():
    data = request.get_json(silent=True) or {}
    if (data.get('token') or '') != _EMAIL_PREVIEW_TOKEN:
        return jsonify({"error": "forbidden"}), 403
    email = (data.get('email') or '').strip().lower()
    if email not in _EMAIL_PREVIEW_ALLOWLIST:
        return jsonify({"error": "email not allowlisted for preview"}), 403

    name = (data.get('name') or 'Counsel').strip()
    inline = _mail_tpl.inline_images()
    T = _mail_tpl
    demo_reset = "https://app.lexamplify.com/login?resetToken=DEMO.PREVIEW.TOKEN"
    demo_verify = "https://app.lexamplify.com/verify?token=DEMO.PREVIEW.TOKEN"
    demo_accept = "https://app.lexamplify.com/invite?token=DEMO.PREVIEW.TOKEN"
    builders = {
        # account / transactional
        'reset':    lambda: T.password_reset(demo_reset, name=name),
        'welcome':  lambda: T.welcome(name=name),
        'verify':   lambda: T.verify_email(demo_verify, name=name, code="482 139"),
        'password_changed': lambda: T.password_changed(name=name, when="2 Dec 2026, 7:40 PM IST"),
        # case / practice
        'case_assigned': lambda: T.case_assigned(
            matter="Mehta v. Union of India — W.P. 4421/2026", assigned_by="Adv. R. Khanna",
            client="Mehta Industries Pvt. Ltd.", role="Lead advocate", name=name),
        'hearing':  lambda: T.hearing_reminder(
            matter="State v. Verma — CC 118/2025", court="Saket District Court, Delhi — Court 12",
            date="Thu, 4 Dec 2026", time="11:30 AM", purpose="Framing of charges",
            before="Tomorrow", name=name),
        'document_ready': lambda: T.document_ready(
            doc_title="Written Statement — Mehta v. Union", matter="Mehta v. Union of India",
            kind="draft", name=name),
        'team_invite': lambda: T.team_invite(
            firm="Khanna & Associates", inviter="Adv. R. Khanna", accept_url=demo_accept, name=name),
        'weekly_digest': lambda: T.weekly_digest(
            week_of="1 Dec 2026", stats=[("7", "active matters"), ("4", "drafts ready"), ("3", "hearings")],
            upcoming=[("State v. Verma — CC 118/2025", "Tomorrow · Saket District Court, 11:30 AM"),
                      ("Mehta v. Union — W.P. 4421/2026", "Fri · Delhi High Court, 2:00 PM")], name=name),
        # billing
        'payment_receipt': lambda: T.payment_receipt(
            amount="₹2,499", plan="LexAmplify Pro (Monthly)", invoice_no="LX-2026-04417",
            paid_on="2 Dec 2026", period="2 Dec – 1 Jan 2027", name=name),
        'trial_ending': lambda: T.trial_ending(days_left=3, plan="Pro", name=name),
        # marketing
        'newsletter': lambda: T.newsletter(
            edition="December 2026",
            intro="This month: the Supreme Court tightens e-filing norms, three new drafting "
                  "templates land in the Studio, and a faster way to run conflict checks.",
            articles=[("Practice", "SC mandates e-filing for all commercial suits from Jan 2027",
                       "What the new procedure means for your filings, and how to stay ahead of the deadline.",
                       "https://lexamplify.com/blog/efiling-2027"),
                      ("Product", "Three new drafting templates in Auto-Draft Studio",
                       "Bail applications, written statements and legal notices — now one click away.",
                       "https://lexamplify.com/blog/new-templates"),
                      ("Tip", "Run a conflict check in under 10 seconds",
                       "A quick walkthrough of the fastest way to clear a new client.",
                       "https://lexamplify.com/blog/conflict-check")], name=name),
        'promotion': lambda: T.promotion(
            headline="Your chambers, fully staffed — 30% off Pro",
            body="For a limited time, upgrade to LexAmplify Pro and get unlimited drafting, "
                 "contract review and matter management for your whole practice.",
            offer="30% OFF — first 3 months", cta_label="Upgrade to Pro",
            cta_url="https://app.lexamplify.com/settings/billing", name=name),
        # demo booking
        'demo_booking_client': lambda: T.demo_booking_client(
            name=name, date="Fri, 5 Dec 2026", time="4:30 PM IST", duration="30 minutes",
            meeting_url="https://meet.google.com/lex-demo-abc", host="Priya Nair, LexAmplify"),
        'demo_booking_admin': lambda: T.demo_booking_admin(
            lead_name="Adv. Rohan Mehta", email="rohan.mehta@example.com",
            phone="+91 98200 11234", firm="Mehta & Associates", practice_area="Civil & commercial litigation",
            preferred="Weekday evenings, after 4 PM IST",
            message="We're a 6-advocate chamber in Mumbai. Keen to see the drafting studio and "
                    "how matter management works for a team. Can we also discuss pricing for 6 seats?",
            source="Website — /demo form"),
    }
    which = data.get('templates')
    if not which or which == 'all' or which == ['all']:
        which = list(builders.keys())
    sent = {}
    for key in which:
        b = builders.get(key)
        if not b:
            continue
        m = b()
        sent[key] = bool(send_email(email, m['subject'], m['text'], m['html'], inline,
                                    list_unsubscribe=m.get('list_unsubscribe')))
    return jsonify({"sent": sent, "count": len(sent), "to": email}), 200


@auth_bp.route('/reset-password', methods=['POST'])
@limiter.limit("5/hour")
def reset_password():
    try:
        data = request.get_json(silent=True) or {}
        token = data.get('token') or ''
        new_password = data.get('password') or ''

        if not token or not new_password:
            return jsonify({"error": "Token and new password are required."}), 400
        if len(new_password) < 8:
            return jsonify({"error": "Password must be at least 8 characters."}), 400
        if len(new_password) > MAX_PASSWORD_LEN:
            return jsonify({"error": f"Password must be at most {MAX_PASSWORD_LEN} characters."}), 400

        verified = verify_reset_token(token, max_age_seconds=3600)
        if not verified:
            return jsonify({"error": "This reset link is invalid or has expired."}), 400
        email, fingerprint = verified

        user = User.query.filter_by(email=email).first()
        # fingerprint check = single use: once the password changes, this link is dead.
        if not user or not reset_fingerprint_matches(fingerprint, user.password):
            return jsonify({"error": "This reset link is invalid or has expired."}), 400

        user.password = generate_password_hash(new_password)
        user.password_changed_at = int(time.time())  # evict any live session (e.g. a compromised one)
        db.session.commit()
        return jsonify({"message": "Password updated. You can now sign in."}), 200
    except Exception as e:
        db.session.rollback()
        print(f"[reset_password] error: {e}")
        return jsonify({"error": "Could not reset the password. Please try again.", "code": "INTERNAL_ERROR"}), 500
