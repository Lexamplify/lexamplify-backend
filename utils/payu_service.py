"""
PayU payment service for LexAmplify subscriptions (SI / UPI AutoPay).

Ported from Sociovia's production-validated `payments/payu_service.py`
(hash formulae validated against PayU TEST 2026-07). Adapted for LexAmplify:
reads credentials from env (PAYU_MERCHANT_KEY / PAYU_MERCHANT_SALT / PAYU_ENV)
instead of a Config class, and drops the optional payu-websdk dependency in
favour of the manual (documented) implementation.

Covers the full recurring-UPI lifecycle:
  - standard checkout hash + form data
  - SI (Standing Instruction / autopay) registration checkout
  - recurring merchant-initiated debit            -> charge_si (si_transaction)
  - RBI-mandated pre-debit notification           -> pre_debit_notify (pre_debit_SI)
  - UPI mandate cancellation                      -> cancel_si (upi_mandate_revoke)
  - callback hash verification                    -> verify_response_hash
  - server-to-server verify / refund              -> verify_payment / refund_transaction

Credentials are the shared Sociovia PayU merchant account (per product decision
2026-12-12) — set PAYU_MERCHANT_KEY / PAYU_MERCHANT_SALT / PAYU_ENV in the
LexAmplify backend env; this module never hardcodes them.
"""

import os
import json
import logging
import hashlib

logger = logging.getLogger(__name__)


def _env(name, default=""):
    v = os.getenv(name)
    return v if v not in (None, "") else default


class PayUService:
    def __init__(self):
        self.key = _env("PAYU_MERCHANT_KEY")
        self.salt = _env("PAYU_MERCHANT_SALT")
        # "TEST" -> test.payu.in ; anything else -> live endpoints.
        self.env = (_env("PAYU_ENV", "TEST") or "TEST").upper()

        if not self.key or not self.salt:
            logger.warning(
                "PayU credentials (PAYU_MERCHANT_KEY / PAYU_MERCHANT_SALT) are "
                "missing in env; PayU calls will fail until configured."
            )
        else:
            logger.info("PayU service initialized (env=%s).", self.env)

    @property
    def is_configured(self) -> bool:
        return bool(self.key and self.salt)

    @property
    def is_test(self) -> bool:
        return self.env == "TEST"

    def checkout_url(self) -> str:
        """The _payment form POST target for the current environment."""
        return "https://test.payu.in/_payment" if self.is_test else "https://secure.payu.in/_payment"

    def _postservice_url(self) -> str:
        return (
            "https://test.payu.in/merchant/postservice.php?form=2"
            if self.is_test
            else "https://info.payu.in/merchant/postservice.php?form=2"
        )

    # ------------------------------------------------------------------ #
    #  Amount / hash helpers
    # ------------------------------------------------------------------ #
    def _sanitize_amount(self, amount) -> str:
        try:
            val = float(amount)
            if val.is_integer():
                return str(int(val))
            return str(val)
        except Exception:
            return str(amount)

    @staticmethod
    def _s(val) -> str:
        return str(val) if val is not None else ""

    def generate_payment_hash(self, txnid, amount, productinfo, firstname, email,
                              udf1="", udf2="", udf3="", udf4="", udf5=""):
        """
        Standard PayU request hash:
          sha512(key|txnid|amount|productinfo|firstname|email|
                 udf1|udf2|udf3|udf4|udf5||||||SALT)
        """
        amount_str = self._sanitize_amount(amount)
        s = self._s
        hash_string = (
            f"{self.key}|{s(txnid)}|{amount_str}|{s(productinfo)}|{s(firstname)}|{s(email)}|"
            f"{s(udf1)}|{s(udf2)}|{s(udf3)}|{s(udf4)}|{s(udf5)}||||||{self.salt}"
        )
        generated_hash = hashlib.sha512(hash_string.encode("utf-8")).hexdigest()
        return generated_hash, amount_str

    def get_payment_form_data(self, txnid, amount, productinfo, firstname, email, phone,
                              surl, furl, udf1="", udf2="", udf3="", udf4="", udf5=""):
        """
        Build the dict for the HTML form POST to PayU (one-time checkout).
        udf1..udf5 are hash-protected and echoed back in the callback — the
        reliable channel for user_id / plan / amount-snapshot / autopay-flag.
        """
        s = self._s
        hash_value, result_amount = self.generate_payment_hash(
            txnid, amount, productinfo, firstname, email,
            udf1=s(udf1), udf2=s(udf2), udf3=s(udf3), udf4=s(udf4), udf5=s(udf5),
        )
        return {
            "key": self.key, "txnid": txnid, "amount": result_amount,
            "productinfo": productinfo, "firstname": firstname, "email": email,
            "phone": phone, "surl": surl, "furl": furl,
            "udf1": s(udf1), "udf2": s(udf2), "udf3": s(udf3),
            "udf4": s(udf4), "udf5": s(udf5), "hash": hash_value,
        }

    # ------------------------------------------------------------------ #
    #  Standing Instructions (SI / UPI AutoPay) — recurring INR mandates
    # ------------------------------------------------------------------ #
    @staticmethod
    def build_si_details(amount, start_date, end_date, *, billing_cycle="MONTHLY", billing_interval=1):
        """si_details for an SI checkout (posted as a form field, NOT hashed)."""
        def _d(v):
            return v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v)
        try:
            amount_str = f"{float(amount):.2f}"
        except (TypeError, ValueError):
            amount_str = str(amount)
        return {
            "billingAmount": amount_str,
            "billingCurrency": "INR",
            "billingCycle": billing_cycle,
            "billingInterval": billing_interval,
            "paymentStartDate": _d(start_date),
            "paymentEndDate": _d(end_date),
        }

    def generate_si_payment_hash(self, txnid, amount, productinfo, firstname, email,
                                 udf1="", udf2="", udf3="", udf4="", udf5="", si_details=None):
        """
        SI REGISTRATION checkout hash. Validated against PayU TEST 2026-07: the
        SI registration hash is the STANDARD request hash — si_details is POSTED
        as a form field but is NOT part of the hash. Returns
        (hash, amount_str, si_details_json); the form MUST post the exact
        si_details_json string returned here.
        """
        hash_value, amount_str = self.generate_payment_hash(
            txnid, amount, productinfo, firstname, email,
            udf1=udf1, udf2=udf2, udf3=udf3, udf4=udf4, udf5=udf5,
        )
        si_json = json.dumps(si_details or {}, separators=(",", ":"))
        return hash_value, amount_str, si_json

    def _postservice_request(self, command, var1, timeout=15):
        """
        Generic PayU merchant postservice (form=2) call.
        hash = sha512(key|command|var1|salt).
        """
        import requests
        hash_string = f"{self.key}|{command}|{var1}|{self.salt}"
        api_hash = hashlib.sha512(hash_string.encode("utf-8")).hexdigest()
        payload = {"key": self.key, "command": command, "var1": var1, "hash": api_hash}
        try:
            logger.info("PayU postservice command=%s", command)
            resp = requests.post(self._postservice_url(), data=payload, timeout=timeout)
            resp.raise_for_status()
            result = resp.json()
            logger.info("PayU postservice %s response: %s", command, result)
            return result
        except Exception as e:
            logger.error("PayU postservice %s failed: %s", command, e)
            return None

    def verify_payment(self, txnid):
        """Server-to-server verify of a transaction (command=verify_payment)."""
        return self._postservice_request("verify_payment", str(txnid))

    def refund_transaction(self, payu_id, token_id, amount):
        amt = self._sanitize_amount(amount)
        var1 = json.dumps(
            {"var1": str(payu_id), "var2": str(token_id), "var3": amt}, separators=(",", ":")
        )
        return self._postservice_request("cancel_refund_transaction", var1)

    def validate_vpa(self, vpa):
        return self._postservice_request("validateVPA", str(vpa))

    def charge_si(self, si_reference_or_token, txnid, amount, mandate_meta=None):
        """
        Debit a registered SI (recurring merchant-initiated charge) via the
        `si_transaction` postservice command. si_reference_or_token is the SI
        registration reference (explicit si_reference, else the mihpayid of the
        successful registration transaction). Only an explicit success response
        (see si_charge_succeeded) is a successful debit.
        """
        meta = mandate_meta or {}
        try:
            amount_str = f"{float(amount):.2f}"
        except (TypeError, ValueError):
            amount_str = str(amount)
        invoice = str(meta.get("invoiceDisplayNumber") or meta.get("invoice") or txnid)
        var1_payload = {
            "authpayuid": str(si_reference_or_token),
            "invoiceDisplayNumber": invoice,
            "amount": amount_str,
            "txnid": str(txnid),
            "phone": str(meta.get("phone", "") or ""),
            "email": str(meta.get("email", "") or ""),
        }
        for k in ("udf2", "udf3", "udf4", "udf5", "mandateSeqNo"):
            v = meta.get(k)
            if v not in (None, ""):
                var1_payload[k] = str(v)
        var1 = json.dumps(var1_payload, separators=(",", ":"))
        return self._postservice_request("si_transaction", var1)

    def cancel_si(self, si_reference, request_id=None):
        """Revoke a UPI SI / mandate (command=upi_mandate_revoke)."""
        req_id = str(request_id or f"revoke-{si_reference}")
        var1 = json.dumps(
            {"authPayuId": str(si_reference), "requestId": req_id}, separators=(",", ":")
        )
        return self._postservice_request("upi_mandate_revoke", var1)

    def pre_debit_notify(self, si_reference, amount, charge_date, request_id=None):
        """
        RBI-mandated pre-debit notification (command=pre_debit_SI). Must be
        delivered ahead of the debit (RBI floor 24h; PayU recommends 48h) or
        PayU will NOT execute the recurring charge.
        """
        def _d(v):
            return v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v)
        try:
            amount_str = f"{float(amount):.2f}"
        except (TypeError, ValueError):
            amount_str = str(amount)
        req_id = str(request_id or f"predebit-{si_reference}-{_d(charge_date)}")
        var1 = json.dumps({
            "authPayuId": str(si_reference), "requestId": req_id,
            "debitDate": _d(charge_date), "amount": amount_str,
        }, separators=(",", ":"))
        return self._postservice_request("pre_debit_SI", var1)

    @staticmethod
    def si_charge_succeeded(response) -> bool:
        """
        Conservative: only an explicit success reads as a successful debit.

        The OUTER status=1/"Transaction Processed successfully" only means PayU
        accepted the request — the authoritative per-transaction status is nested.
        PayU returns it under "details" (keyed by txnid); older shapes used
        "transaction_details"/"result". A nested status like "bounced" (e.g. the
        RBI pre-debit notice was not sent) MUST read as failure even though the
        outer status is 1.
        """
        if not isinstance(response, dict):
            return False
        if str(response.get("status")).lower() in ("1", "success"):
            details = (response.get("details")
                       or response.get("transaction_details")
                       or response.get("result"))
            if isinstance(details, dict):
                for v in details.values():
                    if isinstance(v, dict):
                        nested = str(v.get("status", "")).lower()
                        if nested and nested not in ("success", "1", "captured"):
                            return False
            return True
        return False

    # ------------------------------------------------------------------ #
    #  Callback verification
    # ------------------------------------------------------------------ #
    def verify_response_hash(self, data) -> bool:
        """
        Verify the reverse hash PayU sends in the surl/furl callback:
          sha512(SALT|status||||||udf5|udf4|udf3|udf2|udf1|email|firstname|
                 productinfo|amount|txnid|key)
        (prefixed with additionalCharges|... when that field is present).
        Fails closed on any mismatch.
        """
        try:
            status = data.get("status")
            firstname = data.get("firstname", "")
            amount = data.get("amount")
            txnid = data.get("txnid")
            productinfo = data.get("productinfo", "")
            email = data.get("email", "")
            key_received = data.get("key")
            hash_received = data.get("hash")

            if not hash_received:
                logger.warning("PayU callback: no hash present")
                return False
            if key_received != self.key:
                logger.warning("PayU callback: key mismatch")
                return False

            udf1 = data.get("udf1", "")
            udf2 = data.get("udf2", "")
            udf3 = data.get("udf3", "")
            udf4 = data.get("udf4", "")
            udf5 = data.get("udf5", "")
            additional_charges = data.get("additionalCharges")

            hash_string = (
                f"{self.salt}|{status}||||||{udf5}|{udf4}|{udf3}|{udf2}|{udf1}|"
                f"{email}|{firstname}|{productinfo}|{amount}|{txnid}|{key_received}"
            )
            if additional_charges:
                hash_string = f"{additional_charges}|{hash_string}"

            generated_hash = hashlib.sha512(hash_string.encode("utf-8")).hexdigest()
            if generated_hash == hash_received:
                return True
            logger.warning("PayU callback: hash mismatch (txnid=%s)", txnid)
            return False
        except Exception as e:
            logger.error("PayU callback hash verify error: %s", e)
            return False


# Module-level singleton accessor (lazy; picks up env at first use).
_service = None


def get_payu_service() -> "PayUService":
    global _service
    if _service is None:
        _service = PayUService()
    return _service
