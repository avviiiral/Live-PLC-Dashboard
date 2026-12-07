"""Generate Django and Web Push secrets and update the root .env file.

Run from the repository root:
    python scripts/generate_secrets.py
"""
from __future__ import annotations

import base64
import secrets
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
PRIVATE_KEY_FILE = ROOT / "backend" / "vapid_private.pem"


def main() -> None:
    if not ENV_FILE.is_file():
        raise SystemExit(
            "ERROR: root .env file not found. Copy .env.example to .env first."
        )

    if PRIVATE_KEY_FILE.exists():
        answer = input(
            "A VAPID private key already exists. Regenerating it invalidates "
            "existing browser subscriptions. Continue? [y/N] "
        ).strip().lower()
        if answer not in {"y", "yes"}:
            print("Cancelled; existing keys were not changed.")
            return

    private_key = ec.generate_private_key(ec.SECP256R1())
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    PRIVATE_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    PRIVATE_KEY_FILE.write_bytes(private_pem)

    public_numbers = private_key.public_key().public_numbers()
    public_bytes = (
        b"\x04"
        + public_numbers.x.to_bytes(32, "big")
        + public_numbers.y.to_bytes(32, "big")
    )
    public_key = base64.urlsafe_b64encode(public_bytes).decode("ascii").rstrip("=")

    values = {
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
        "WEB_PUSH_VAPID_PUBLIC_KEY": public_key,
        "WEB_PUSH_VAPID_PRIVATE_KEY": str(PRIVATE_KEY_FILE.resolve()),
    }

    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines()
    for name, value in values.items():
        prefix = name + "="
        matching = [
            index for index, line in enumerate(lines)
            if line.strip().startswith(prefix)
        ]
        if matching:
            lines[matching[0]] = prefix + value
            for index in reversed(matching[1:]):
                lines.pop(index)
        else:
            lines.append(prefix + value)

    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("Generated Django SECRET_KEY and Web Push VAPID key pair.")
    print("Updated the root .env file.")
    print("VAPID private key saved to backend/vapid_private.pem.")
    print("Keep both .env and backend/vapid_private.pem private; never commit them.")
    print("Do not regenerate these keys after users subscribe unless they can resubscribe.")


if __name__ == "__main__":
    main()
