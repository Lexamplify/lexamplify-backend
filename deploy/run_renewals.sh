#!/usr/bin/env bash
# LexAmplify subscription auto-renew engine — daily IST run.
# Sources the backend env (PayU creds etc.), then runs the IST renewal jobs
# (pre-debit notices -> charges -> dunning -> expiry). Idempotent per cycle.
set -a
. /etc/lexamplify/backend.env 2>/dev/null
set +a
cd /opt/lexamplify || exit 9
exec /opt/lexamplify/venv/bin/python -m utils.subscription_renewal
