from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import smtplib
import time
from email.message import EmailMessage
from typing import Any

import pyotp

GMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@gmail\.com$", re.IGNORECASE)


def is_gmail(address: str) -> bool:
    return bool(GMAIL_RE.match((address or "").strip()))


def normalize_gmail(address: str) -> str:
    return (address or "").strip().lower()


def password_ok(provided: str, expected: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256((provided or "").encode("utf-8")).digest(),
        hashlib.sha256((expected or "").encode("utf-8")).digest(),
    )


def ensure_totp_secret(cfg: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Ensure config has a TOTP secret. Returns (cfg, created_new)."""
    if cfg.get("totp_secret"):
        return cfg, False
    cfg = dict(cfg)
    cfg["totp_secret"] = pyotp.random_base32()
    cfg["totp_enabled"] = True
    return cfg, True


def totp_uri(cfg: dict[str, Any]) -> str:
    gmail = normalize_gmail(str(cfg.get("gmail") or "user@gmail.com"))
    secret = str(cfg.get("totp_secret") or "")
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=gmail, issuer_name="PC File Server")


def verify_totp(cfg: dict[str, Any], code: str) -> bool:
    secret = str(cfg.get("totp_secret") or "")
    if not secret:
        return False
    cleaned = re.sub(r"\s+", "", code or "")
    if not cleaned.isdigit():
        return False
    totp = pyotp.TOTP(secret)
    return bool(totp.verify(cleaned, valid_window=1))


def make_email_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def email_otp_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def verify_email_otp(session_data: dict[str, Any], code: str) -> bool:
    expected = session_data.get("email_otp_hash")
    expires = float(session_data.get("email_otp_expires") or 0)
    if not expected or time.time() > expires:
        return False
    cleaned = re.sub(r"\s+", "", code or "")
    got = email_otp_hash(cleaned)
    return hmac.compare_digest(got, expected)


def send_gmail_otp(cfg: dict[str, Any], code: str) -> None:
    gmail = normalize_gmail(str(cfg.get("gmail") or ""))
    app_password = str(cfg.get("gmail_app_password") or "").replace(" ", "")
    if not gmail or not app_password:
        raise RuntimeError(
            "Add your Gmail and a Gmail App Password in the control panel to email codes."
        )

    msg = EmailMessage()
    msg["Subject"] = f"{code} is your PC File Server verification code"
    msg["From"] = gmail
    msg["To"] = gmail
    msg.set_content(
        f"Your verification code is: {code}\n\n"
        f"It expires in 10 minutes.\n"
        f"If you did not try to sign in, change your password and App Password."
    )

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
        smtp.starttls()
        smtp.login(gmail, app_password)
        smtp.send_message(msg)
