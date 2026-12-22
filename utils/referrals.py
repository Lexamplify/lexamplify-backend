"""
utils/referrals.py — the LexAmplify referral engine (backend core).

ONE module that powers the whole referral suite and can run any of three
program "modes" chosen from config, so the business switches program without a
redeploy:

    A  "Give a Month, Get a Month"  — double-sided credit (both sides +1 month)
    B  "Advocates' Circle"          — milestone ladder (credits + badges + perks)
    C  "Partner Payout"             — 25% revenue-share (cash or credit)

Design principles (mirrors utils/ai_events.py + utils/usage.py):
  * Lives in the main DB via utils.access._conn() with `?` placeholders.
  * Writes are BEST-EFFORT and never raise into the caller — a signup or a
    payment must never 500 because the referral ledger hiccuped.
  * The reward LEDGER (referral_rewards) is the source of truth. Applying a
    credit to a subscription is a *separate, flag-gated* effect
    (REFERRAL_APPLY_CREDIT_DIRECT) so we never mutate billing fields unless
    explicitly enabled; otherwise rewards sit 'unlocked' for the billing engine
    / an admin to apply. Cash rewards always queue as 'pending' for review.
  * The whole engine is dormant unless REFERRALS_ENABLED is on.

Tables (created by ensure_table(), also wired into the app.py bootstrap):
  referral_codes    one short code per user
  referrals         one row per invited person; walks invited→signed_up→
                    activated→paid→rewarded (or void)
  referral_rewards  the ledger: every credit/cash/perk/badge owed or applied
  referral_config   singleton row: active program_mode + rules + campaign knobs
"""
from __future__ import annotations

import os
import json
import secrets
import string
from datetime import datetime, timedelta

import utils.access as _access

# ── program defaults (overridable via referral_config / env) ──────────────────
DEFAULT_MODE = (os.getenv("REFERRAL_PROGRAM_MODE") or "B").strip().upper()

# Milestone ladder for Program B: {qualified_count: {months, badge, perk, note}}
DEFAULT_LADDER = {
    1:  {"months": 1,  "badge": None,              "perk": None,              "note": "First referral"},
    3:  {"months": 3,  "badge": "founding_advocate","perk": None,             "note": "Founding Advocate"},
    5:  {"months": 6,  "badge": None,              "perk": "premium_addon",   "note": "Premium add-on unlocked"},
    10: {"months": 12, "badge": "circle_member",   "perk": "advocates_circle","note": "Advocates' Circle"},
    25: {"months": 12, "badge": "ambassador",      "perk": "co_marketing",    "note": "Ambassador status"},
}

DEFAULT_CONFIG = {
    "program_mode": DEFAULT_MODE,
    "campaign_multiplier": 1.0,          # e.g. 2.0 for a January 2x push
    # Program A
    "a_months_referrer": 1,
    "a_months_referee": 1,
    # Program B
    "b_ladder": DEFAULT_LADDER,
    "b_months_referee": 1,               # welcome month for the invited person
    # Program C (revenue share)
    "c_percent": 25,                     # % of what the referee buys
    "c_mode": "one_time",                # 'one_time' | 'recurring_12m'
    "c_cash_allowed_for_advocates": False,  # advocates default to credit (Rule 36)
    # economics / guardrails
    "credit_month_value": 0.0,           # ₹ value of one free month, for ROI spend
    "currency": "INR",
    "stack_cap_months": 12,              # max free months a user can stack
    "refund_window_days": 14,            # cash unlocks only after this clears
}

_VOID = "void"
STATUSES = ("invited", "signed_up", "activated", "paid", "rewarded", _VOID)

# ── DDL ───────────────────────────────────────────────────────────────────────
_DDL_CODES = (
    "CREATE TABLE IF NOT EXISTS referral_codes ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  user_id INTEGER NOT NULL,"
    "  code TEXT NOT NULL,"
    "  program_mode TEXT,"
    "  created_at TEXT NOT NULL"
    ")"
)
_DDL_REFERRALS = (
    "CREATE TABLE IF NOT EXISTS referrals ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  created_at TEXT NOT NULL,"
    "  referrer_user_id INTEGER NOT NULL,"
    "  code TEXT,"
    "  referee_email TEXT,"
    "  referee_user_id INTEGER,"
    "  status TEXT NOT NULL,"
    "  source TEXT,"
    "  amount_paid REAL,"
    "  currency TEXT,"
    "  qualified_at TEXT,"
    "  updated_at TEXT"
    ")"
)
_DDL_REWARDS = (
    "CREATE TABLE IF NOT EXISTS referral_rewards ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  created_at TEXT NOT NULL,"
    "  referral_id INTEGER,"
    "  beneficiary_user_id INTEGER NOT NULL,"
    "  rtype TEXT NOT NULL,"            # credit_months | cash | perk | badge
    "  amount REAL,"
    "  currency TEXT,"
    "  status TEXT NOT NULL,"          # pending | unlocked | applied | clawed_back
    "  note TEXT,"
    "  unlocked_at TEXT,"
    "  applied_at TEXT"
    ")"
)
_DDL_CONFIG = (
    "CREATE TABLE IF NOT EXISTS referral_config ("
    "  id INTEGER PRIMARY KEY,"
    "  program_mode TEXT,"
    "  campaign_multiplier REAL,"
    "  config_json TEXT,"
    "  updated_at TEXT"
    ")"
)
_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_referral_codes_code ON referral_codes(code)",
    "CREATE INDEX IF NOT EXISTS ix_referral_codes_user ON referral_codes(user_id)",
    "CREATE INDEX IF NOT EXISTS ix_referrals_referrer ON referrals(referrer_user_id)",
    "CREATE INDEX IF NOT EXISTS ix_referrals_referee ON referrals(referee_user_id)",
    "CREATE INDEX IF NOT EXISTS ix_referrals_status ON referrals(status)",
    "CREATE INDEX IF NOT EXISTS ix_referral_rewards_benef ON referral_rewards(beneficiary_user_id)",
    "CREATE INDEX IF NOT EXISTS ix_referral_rewards_status ON referral_rewards(status)",
)


def enabled() -> bool:
    return (os.getenv("REFERRALS_ENABLED") or "0").strip().lower() not in ("0", "false", "no", "off")


def _apply_credit_direct() -> bool:
    return (os.getenv("REFERRAL_APPLY_CREDIT_DIRECT") or "0").strip().lower() in ("1", "true", "yes", "on")


def ensure_table() -> None:
    try:
        conn = _access._conn()
        try:
            for ddl in (_DDL_CODES, _DDL_REFERRALS, _DDL_REWARDS, _DDL_CONFIG):
                conn.execute(ddl)
            for ix in _INDEXES:
                try:
                    conn.execute(ix)
                except Exception:
                    pass
            try:
                conn.commit()
            except Exception:
                pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] ensure_table failed: {exc}")


def _now() -> str:
    return datetime.utcnow().isoformat()


# ── config ────────────────────────────────────────────────────────────────────
def get_config() -> dict:
    """Active config: DEFAULT_CONFIG overlaid with the stored singleton row."""
    cfg = dict(DEFAULT_CONFIG)
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                "SELECT program_mode, campaign_multiplier, config_json FROM referral_config WHERE id=1"
            ).fetchone()
            if row:
                if row[0]:
                    cfg["program_mode"] = str(row[0]).upper()
                if row[1] is not None:
                    cfg["campaign_multiplier"] = float(row[1])
                if row[2]:
                    try:
                        cfg.update(json.loads(row[2]))
                    except Exception:
                        pass
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] get_config failed: {exc}")
    return cfg


def set_config(*, program_mode=None, campaign_multiplier=None, extra: dict | None = None) -> dict:
    """Upsert the singleton config row. Returns the new effective config."""
    cur = get_config()
    if program_mode:
        cur["program_mode"] = str(program_mode).upper()
    if campaign_multiplier is not None:
        cur["campaign_multiplier"] = float(campaign_multiplier)
    if extra:
        cur.update(extra)
    try:
        conn = _access._conn()
        try:
            # strip the two promoted columns out of the json blob
            blob = {k: v for k, v in cur.items() if k not in ("program_mode", "campaign_multiplier")}
            exists = conn.execute("SELECT 1 FROM referral_config WHERE id=1").fetchone()
            if exists:
                conn.execute(
                    "UPDATE referral_config SET program_mode=?, campaign_multiplier=?, config_json=?, updated_at=? WHERE id=1",
                    (cur["program_mode"], float(cur["campaign_multiplier"]), json.dumps(blob), _now()),
                )
            else:
                conn.execute(
                    "INSERT INTO referral_config (id, program_mode, campaign_multiplier, config_json, updated_at) VALUES (1,?,?,?,?)",
                    (cur["program_mode"], float(cur["campaign_multiplier"]), json.dumps(blob), _now()),
                )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] set_config failed: {exc}")
    return cur


# ── referral codes ────────────────────────────────────────────────────────────
_ALPHABET = string.ascii_uppercase + string.digits
_AMBIG = set("O0I1")  # drop ambiguous chars for human-typable codes


def _random_code(n: int = 7) -> str:
    pool = [c for c in _ALPHABET if c not in _AMBIG]
    return "".join(secrets.choice(pool) for _ in range(n))


def get_or_create_code(user_id) -> str | None:
    """The user's stable referral code; created on first use."""
    if not user_id:
        return None
    try:
        conn = _access._conn()
        try:
            row = conn.execute("SELECT code FROM referral_codes WHERE user_id=?", (int(user_id),)).fetchone()
            if row:
                return row[0]
            # generate a unique code
            for _ in range(8):
                code = _random_code()
                clash = conn.execute("SELECT 1 FROM referral_codes WHERE code=?", (code,)).fetchone()
                if not clash:
                    conn.execute(
                        "INSERT INTO referral_codes (user_id, code, program_mode, created_at) VALUES (?,?,?,?)",
                        (int(user_id), code, get_config().get("program_mode"), _now()),
                    )
                    conn.commit()
                    return code
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] get_or_create_code failed: {exc}")
    return None


def _referrer_for_code(conn, code: str):
    if not code:
        return None
    row = conn.execute("SELECT user_id FROM referral_codes WHERE code=?", (str(code).strip().upper(),)).fetchone()
    return int(row[0]) if row else None


# ── lifecycle: invited → signed_up → activated → paid ─────────────────────────
def record_signup(*, referee_user_id, referee_email=None, code=None, source="signup") -> None:
    """Call from the signup flow when a new account is created with a ref code.
    Attributes the new user to the referrer. Self-referral is ignored."""
    if not enabled() or not code or not referee_user_id:
        return
    try:
        conn = _access._conn()
        try:
            referrer = _referrer_for_code(conn, code)
            if not referrer or int(referrer) == int(referee_user_id):
                return  # unknown code or self-referral
            # de-dupe: one referral row per referee
            existing = conn.execute(
                "SELECT id FROM referrals WHERE referee_user_id=?", (int(referee_user_id),)
            ).fetchone()
            if existing:
                return
            conn.execute(
                "INSERT INTO referrals (created_at, referrer_user_id, code, referee_email, referee_user_id, status, source, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (_now(), int(referrer), str(code).strip().upper(), (referee_email or None),
                 int(referee_user_id), "signed_up", source, _now()),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] record_signup failed: {exc}")


def mark_activated(referee_user_id) -> None:
    """Optional 'aha moment' transition (e.g., first contract analysed)."""
    _advance_status(referee_user_id, "activated")


def _advance_status(referee_user_id, new_status: str) -> None:
    if not enabled() or not referee_user_id:
        return
    order = {s: i for i, s in enumerate(STATUSES)}
    try:
        conn = _access._conn()
        try:
            row = conn.execute("SELECT id, status FROM referrals WHERE referee_user_id=?", (int(referee_user_id),)).fetchone()
            if not row:
                return
            rid, cur = row[0], row[1]
            if order.get(new_status, 0) > order.get(cur, 0):
                conn.execute("UPDATE referrals SET status=?, updated_at=? WHERE id=?", (new_status, _now(), rid))
                conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] _advance_status failed: {exc}")


def mark_paid(*, referee_user_id, amount=0.0, currency=None) -> None:
    """The qualifying event. Marks the referral 'paid', then computes and writes
    rewards per the active program mode. Idempotent — only fires once."""
    if not enabled() or not referee_user_id:
        return
    try:
        conn = _access._conn()
        try:
            row = conn.execute(
                "SELECT id, referrer_user_id, status FROM referrals WHERE referee_user_id=?",
                (int(referee_user_id),),
            ).fetchone()
            if not row:
                return
            rid, referrer, status = row[0], int(row[1]), row[2]
            if status in ("paid", "rewarded"):
                return  # already processed
            cfg = get_config()
            conn.execute(
                "UPDATE referrals SET status=?, amount_paid=?, currency=?, qualified_at=?, updated_at=? WHERE id=?",
                ("paid", float(amount or 0), (currency or cfg.get("currency")), _now(), _now(), rid),
            )
            conn.commit()
        finally:
            conn.close()
        # reward computation runs on its own connection, best-effort
        _award_for_referral(rid, referrer, referee_user_id, float(amount or 0), cfg)
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] mark_paid failed: {exc}")


# ── reward computation ────────────────────────────────────────────────────────
def _write_reward(conn, *, referral_id, beneficiary_user_id, rtype, amount, currency, status, note):
    conn.execute(
        "INSERT INTO referral_rewards (created_at, referral_id, beneficiary_user_id, rtype, amount, currency, status, note, unlocked_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (_now(), referral_id, int(beneficiary_user_id), rtype,
         (float(amount) if amount is not None else None), currency, status, note,
         (_now() if status in ("unlocked", "applied") else None)),
    )


def _qualified_count(conn, referrer_user_id) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM referrals WHERE referrer_user_id=? AND status IN ('paid','rewarded')",
        (int(referrer_user_id),),
    ).fetchone()
    return int(row[0]) if row else 0


def _award_for_referral(referral_id, referrer_user_id, referee_user_id, amount, cfg) -> None:
    mode = (cfg.get("program_mode") or DEFAULT_MODE).upper()
    mult = float(cfg.get("campaign_multiplier") or 1.0)
    cur = cfg.get("currency", "INR")
    try:
        conn = _access._conn()
        try:
            if mode == "A":
                rm = int(round(cfg.get("a_months_referrer", 1) * mult))
                re = int(round(cfg.get("a_months_referee", 1) * mult))
                if rm:
                    _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referrer_user_id,
                                  rtype="credit_months", amount=rm, currency=cur, status="unlocked",
                                  note="Give-a-Month: referrer reward")
                if re:
                    _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referee_user_id,
                                  rtype="credit_months", amount=re, currency=cur, status="unlocked",
                                  note="Give-a-Month: welcome reward")

            elif mode == "B":
                # welcome month for the referee
                re = int(round(cfg.get("b_months_referee", 1) * mult))
                if re:
                    _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referee_user_id,
                                  rtype="credit_months", amount=re, currency=cur, status="unlocked",
                                  note="Circle: welcome reward")
                # milestone(s) crossed by this qualified referral
                n = _qualified_count(conn, referrer_user_id)
                ladder = cfg.get("b_ladder", DEFAULT_LADDER)
                tier = ladder.get(n) or ladder.get(str(n))
                if tier:
                    months = int(round((tier.get("months") or 0) * mult))
                    if months:
                        _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referrer_user_id,
                                      rtype="credit_months", amount=months, currency=cur, status="unlocked",
                                      note=f"Circle tier {n}: {tier.get('note','')}")
                    if tier.get("badge"):
                        _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referrer_user_id,
                                      rtype="badge", amount=None, currency=None, status="unlocked",
                                      note=tier["badge"])
                    if tier.get("perk"):
                        _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referrer_user_id,
                                      rtype="perk", amount=None, currency=None, status="unlocked",
                                      note=tier["perk"])

            elif mode == "C":
                pct = float(cfg.get("c_percent", 25))
                payout = round(amount * pct / 100.0 * mult, 2)
                if payout > 0:
                    # advocates default to credit unless cash explicitly allowed
                    is_adv = _is_advocate(referrer_user_id)
                    cash_ok = bool(cfg.get("c_cash_allowed_for_advocates")) or not is_adv
                    if cash_ok:
                        # cash queues as 'pending' until the refund window clears + admin approval
                        _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referrer_user_id,
                                      rtype="cash", amount=payout, currency=cur, status="pending",
                                      note=f"Partner payout {int(pct)}% of {amount} {cur}")
                    else:
                        # credit-equivalent for advocates (Rule 36 safe). Convert the
                        # cash payout into free months at credit_month_value; if that
                        # isn't configured (0), fall back to a flat 1 month rather
                        # than treating ₹1 = 1 month. Always capped by stack_cap_months.
                        val = float(cfg.get("credit_month_value") or 0)
                        cap = int(cfg.get("stack_cap_months", 12) or 12)
                        months = max(1, int(round(payout / val))) if val > 0 else 1
                        months = min(months, cap)
                        _write_reward(conn, referral_id=referral_id, beneficiary_user_id=referrer_user_id,
                                      rtype="credit_months", amount=months, currency=cur, status="unlocked",
                                      note=f"Partner payout as credit ({int(pct)}% of {amount})")

            # mark the referral as rewarded
            conn.execute("UPDATE referrals SET status='rewarded', updated_at=? WHERE id=?", (_now(), referral_id))
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] _award_for_referral failed: {exc}")

    # optionally push credit straight onto the subscription (flag-gated)
    if _apply_credit_direct():
        try:
            apply_unlocked_credits(referrer_user_id)
            apply_unlocked_credits(referee_user_id)
        except Exception:
            pass


def _is_advocate(user_id) -> bool:
    """Best-effort: is this user an individual advocate (vs non-advocate partner)?
    Defaults True (safer: treat as advocate → credit) if unknown."""
    try:
        conn = _access._conn()
        try:
            # segment may live on the user row in some deployments; default advocate
            row = conn.execute("SELECT segment FROM users WHERE id=?", (int(user_id),)).fetchone()
            if row and row[0]:
                return str(row[0]).lower() not in ("partner", "consultant", "affiliate", "association")
        finally:
            conn.close()
    except Exception:
        pass
    return True


# ── applying credit to the subscription (flag-gated, ledger stays source of truth)
def apply_unlocked_credits(user_id) -> int:
    """Apply any 'unlocked' credit_months for this user by extending their
    subscription/trial expiry, capped by stack_cap_months. Returns months applied.
    Only runs when REFERRAL_APPLY_CREDIT_DIRECT is on; otherwise a no-op so the
    real billing engine can own application. Best-effort."""
    if not _apply_credit_direct() or not user_id:
        return 0
    cfg = get_config()
    cap = int(cfg.get("stack_cap_months", 12))
    applied_total = 0
    try:
        conn = _access._conn()
        try:
            rows = conn.execute(
                "SELECT id, amount FROM referral_rewards WHERE beneficiary_user_id=? AND rtype='credit_months' AND status='unlocked'",
                (int(user_id),),
            ).fetchall()
            months = sum(int(r[1] or 0) for r in rows)
            months = min(months, cap)
            if months <= 0:
                return 0
            # read current expiry
            urow = conn.execute("SELECT trial_ends_at FROM users WHERE id=?", (int(user_id),)).fetchone()
            base = datetime.utcnow()
            if urow and urow[0]:
                try:
                    cur_dt = urow[0] if isinstance(urow[0], datetime) else datetime.fromisoformat(str(urow[0]).replace("Z", ""))
                    if cur_dt > base:
                        base = cur_dt
                except Exception:
                    pass
            new_dt = base + timedelta(days=30 * months)
            conn.execute("UPDATE users SET trial_ends_at=? WHERE id=?", (new_dt.isoformat(), int(user_id)))
            for r in rows:
                conn.execute("UPDATE referral_rewards SET status='applied', applied_at=? WHERE id=?", (_now(), r[0]))
                applied_total += int(r[1] or 0)
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] apply_unlocked_credits failed: {exc}")
    return applied_total


# ── clawback (refund / chargeback) ────────────────────────────────────────────
def clawback_for_referee(referee_user_id, reason="refund") -> None:
    """Void a referral and claw back its not-yet-applied rewards."""
    if not referee_user_id:
        return
    try:
        conn = _access._conn()
        try:
            row = conn.execute("SELECT id FROM referrals WHERE referee_user_id=?", (int(referee_user_id),)).fetchone()
            if not row:
                return
            rid = row[0]
            conn.execute("UPDATE referrals SET status=?, updated_at=? WHERE id=?", (_VOID, _now(), rid))
            conn.execute(
                "UPDATE referral_rewards SET status='clawed_back' WHERE referral_id=? AND status IN ('pending','unlocked')",
                (rid,),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] clawback failed: {exc}")


# ── read helpers: member dashboard ────────────────────────────────────────────
def _share_base() -> str:
    return (os.getenv("REFERRAL_SHARE_BASE") or "https://lexamplify.com").rstrip("/")


def my_summary(user_id) -> dict:
    """Everything the in-app referral dashboard needs for one user."""
    out = {
        "enabled": enabled(),
        "program_mode": get_config().get("program_mode"),
        "code": None, "link": None,
        "funnel": {"invited": 0, "signed_up": 0, "activated": 0, "paid": 0},
        "rewards": {"credit_months_unlocked": 0, "credit_months_applied": 0,
                    "cash_pending": 0.0, "cash_paid": 0.0, "badges": [], "perks": []},
        "milestone": None,
    }
    if not user_id:
        return out
    code = get_or_create_code(user_id)
    out["code"] = code
    out["link"] = f"{_share_base()}/?ref={code}" if code else None
    try:
        conn = _access._conn()
        try:
            # Cumulative funnel (invited ≥ signed_up ≥ activated ≥ paid): a
            # referral that has progressed to 'rewarded' still counts as having
            # reached every earlier stage, so count "reached at least" not exact.
            def _reached(where):
                r = conn.execute(
                    "SELECT COUNT(*) FROM referrals WHERE referrer_user_id=? " + where,
                    (int(user_id),),
                ).fetchone()
                return int(r[0]) if r else 0
            out["funnel"]["invited"] = _reached("")
            out["funnel"]["signed_up"] = _reached("AND status IN ('signed_up','activated','paid','rewarded')")
            out["funnel"]["activated"] = _reached("AND status IN ('activated','paid','rewarded')")
            out["funnel"]["paid"] = _reached("AND status IN ('paid','rewarded')")
            # rewards
            for r in conn.execute(
                "SELECT rtype, status, COALESCE(SUM(amount),0), COUNT(*) FROM referral_rewards "
                "WHERE beneficiary_user_id=? GROUP BY rtype, status", (int(user_id),),
            ).fetchall():
                rtype, status, amt, cnt = r[0], r[1], float(r[2] or 0), int(r[3] or 0)
                if rtype == "credit_months" and status == "unlocked":
                    out["rewards"]["credit_months_unlocked"] += int(amt)
                elif rtype == "credit_months" and status == "applied":
                    out["rewards"]["credit_months_applied"] += int(amt)
                elif rtype == "cash" and status in ("pending", "unlocked"):
                    out["rewards"]["cash_pending"] += amt
                elif rtype == "cash" and status == "applied":
                    out["rewards"]["cash_paid"] += amt
            out["rewards"]["badges"] = [
                r[0] for r in conn.execute(
                    "SELECT DISTINCT note FROM referral_rewards WHERE beneficiary_user_id=? AND rtype='badge'",
                    (int(user_id),)).fetchall()
            ]
            out["rewards"]["perks"] = [
                r[0] for r in conn.execute(
                    "SELECT DISTINCT note FROM referral_rewards WHERE beneficiary_user_id=? AND rtype='perk'",
                    (int(user_id),)).fetchall()
            ]
            # milestone progress (Program B)
            cfg = get_config()
            if (cfg.get("program_mode") or "").upper() == "B":
                done = out["funnel"]["paid"]
                ladder = cfg.get("b_ladder", DEFAULT_LADDER)
                tiers = sorted(int(k) for k in ladder.keys())
                nxt = next((t for t in tiers if t > done), None)
                out["milestone"] = {
                    "qualified": done,
                    "next_tier": nxt,
                    "to_next": (nxt - done) if nxt else 0,
                    "ladder": {str(k): ladder[k] for k in ladder},
                }
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] my_summary failed: {exc}")
    return out


# ── read helpers: admin ROI dashboard ─────────────────────────────────────────
def admin_overview(days: int = 90) -> dict:
    """Economics + funnel + program comparison + integrity, for /admin/referrals."""
    cutoff = (datetime.utcnow() - timedelta(days=int(days))).isoformat()
    cfg = get_config()
    month_val = float(cfg.get("credit_month_value") or 0)
    out = {
        "days": int(days), "program_mode": cfg.get("program_mode"),
        "campaign_multiplier": cfg.get("campaign_multiplier"),
        "economics": {}, "funnel": {}, "virality": {}, "top_referrers": [],
        "integrity": {}, "config": cfg,
    }
    try:
        conn = _access._conn()
        try:
            # ---- spend ----
            credit_months = conn.execute(
                "SELECT COALESCE(SUM(amount),0) FROM referral_rewards WHERE rtype='credit_months' AND status IN ('unlocked','applied') AND created_at>=?",
                (cutoff,)).fetchone()[0] or 0
            cash_paid = conn.execute(
                "SELECT COALESCE(SUM(amount),0) FROM referral_rewards WHERE rtype='cash' AND status='applied' AND created_at>=?",
                (cutoff,)).fetchone()[0] or 0
            cash_pending = conn.execute(
                "SELECT COALESCE(SUM(amount),0) FROM referral_rewards WHERE rtype='cash' AND status IN ('pending','unlocked') AND created_at>=?",
                (cutoff,)).fetchone()[0] or 0
            credit_cost = float(credit_months) * month_val
            spend = credit_cost + float(cash_paid)
            # ---- gain ----
            gain = conn.execute(
                "SELECT COALESCE(SUM(amount_paid),0) FROM referrals WHERE status IN ('paid','rewarded') AND created_at>=?",
                (cutoff,)).fetchone()[0] or 0
            paid_cnt = conn.execute(
                "SELECT COUNT(*) FROM referrals WHERE status IN ('paid','rewarded') AND created_at>=?",
                (cutoff,)).fetchone()[0] or 0
            net = float(gain) - spend
            out["economics"] = {
                "credit_months_granted": int(credit_months),
                "credit_month_value": month_val,
                "credit_cost": round(credit_cost, 2),
                "cash_paid": round(float(cash_paid), 2),
                "cash_pending_liability": round(float(cash_pending), 2),
                "total_spend": round(spend, 2),
                "attributed_revenue": round(float(gain), 2),
                "net_roi": round(net, 2),
                "roi_ratio": round((float(gain) / spend), 2) if spend > 0 else None,
                "referral_cac": round(spend / paid_cnt, 2) if paid_cnt else None,
                "currency": cfg.get("currency"),
            }
            # ---- funnel ----
            def _cnt(where, args=()):
                return int(conn.execute(f"SELECT COUNT(*) FROM referrals WHERE created_at>=? {where}", (cutoff, *args)).fetchone()[0] or 0)
            invited = _cnt("")
            signed = _cnt("AND status IN ('signed_up','activated','paid','rewarded')")
            activated = _cnt("AND status IN ('activated','paid','rewarded')")
            paid = _cnt("AND status IN ('paid','rewarded')")
            out["funnel"] = {"invited": invited, "signed_up": signed, "activated": activated, "paid": paid,
                             "signup_to_paid_pct": round(100.0 * paid / signed, 1) if signed else 0.0}
            # ---- virality ----
            referrers = int(conn.execute("SELECT COUNT(DISTINCT referrer_user_id) FROM referrals WHERE created_at>=?", (cutoff,)).fetchone()[0] or 0)
            out["virality"] = {
                "active_referrers": referrers,
                "referrals_per_referrer": round(invited / referrers, 2) if referrers else 0.0,
                "k_factor": round(paid / referrers, 2) if referrers else 0.0,
            }
            # ---- top referrers ----
            out["top_referrers"] = [
                {"user_id": r[0], "referrals": int(r[1] or 0), "paid": int(r[2] or 0), "revenue": round(float(r[3] or 0), 2)}
                for r in conn.execute(
                    "SELECT referrer_user_id, COUNT(*), "
                    "SUM(CASE WHEN status IN ('paid','rewarded') THEN 1 ELSE 0 END), "
                    "COALESCE(SUM(amount_paid),0) FROM referrals WHERE created_at>=? "
                    "GROUP BY referrer_user_id ORDER BY 3 DESC, 4 DESC LIMIT 25", (cutoff,)).fetchall()
            ]
            # ---- integrity ----
            out["integrity"] = {
                "void": int(conn.execute("SELECT COUNT(*) FROM referrals WHERE status='void' AND created_at>=?", (cutoff,)).fetchone()[0] or 0),
                "clawed_back_rewards": int(conn.execute("SELECT COUNT(*) FROM referral_rewards WHERE status='clawed_back' AND created_at>=?", (cutoff,)).fetchone()[0] or 0),
                "cash_pending_count": int(conn.execute("SELECT COUNT(*) FROM referral_rewards WHERE rtype='cash' AND status IN ('pending','unlocked') AND created_at>=?", (cutoff,)).fetchone()[0] or 0),
            }
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] admin_overview failed: {exc}")
    return out


def list_referrals(limit: int = 200, status: str | None = None) -> list[dict]:
    rows_out = []
    try:
        conn = _access._conn()
        try:
            if status:
                q = ("SELECT id, created_at, referrer_user_id, referee_email, referee_user_id, status, amount_paid, currency, code "
                     "FROM referrals WHERE status=? ORDER BY id DESC LIMIT ?")
                rows = conn.execute(q, (status, int(limit))).fetchall()
            else:
                q = ("SELECT id, created_at, referrer_user_id, referee_email, referee_user_id, status, amount_paid, currency, code "
                     "FROM referrals ORDER BY id DESC LIMIT ?")
                rows = conn.execute(q, (int(limit),)).fetchall()
            for r in rows:
                rows_out.append({
                    "id": r[0], "created_at": r[1], "referrer_user_id": r[2], "referee_email": r[3],
                    "referee_user_id": r[4], "status": r[5], "amount_paid": r[6], "currency": r[7], "code": r[8],
                })
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] list_referrals failed: {exc}")
    return rows_out


def list_pending_payouts(limit: int = 200) -> list[dict]:
    out = []
    try:
        conn = _access._conn()
        try:
            for r in conn.execute(
                "SELECT id, created_at, referral_id, beneficiary_user_id, amount, currency, status, note "
                "FROM referral_rewards WHERE rtype='cash' AND status IN ('pending','unlocked') ORDER BY id DESC LIMIT ?",
                (int(limit),)).fetchall():
                out.append({"id": r[0], "created_at": r[1], "referral_id": r[2], "beneficiary_user_id": r[3],
                            "amount": r[4], "currency": r[5], "status": r[6], "note": r[7]})
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] list_pending_payouts failed: {exc}")
    return out


_PAYOUT_ALIASES = {
    "paid": "applied", "approve": "applied", "approved": "applied", "pay": "applied",
    "void": "clawed_back", "reject": "clawed_back", "rejected": "clawed_back", "clawback": "clawed_back",
    "hold": "pending",
}


def set_payout_status(reward_id, status: str) -> bool:
    """Admin: approve ('applied'/'paid'), hold ('pending'/'hold'), or void
    ('clawed_back'/'void') a cash payout. Friendly aliases are accepted so the
    admin UI and API can use either vocabulary."""
    status = (status or "").strip().lower()
    status = _PAYOUT_ALIASES.get(status, status)
    if status not in ("applied", "pending", "clawed_back"):
        return False
    try:
        conn = _access._conn()
        try:
            stamp = _now() if status == "applied" else None
            conn.execute("UPDATE referral_rewards SET status=?, applied_at=? WHERE id=? AND rtype='cash'",
                         (status, stamp, int(reward_id)))
            conn.commit()
            return True
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"[referrals] set_payout_status failed: {exc}")
        return False
