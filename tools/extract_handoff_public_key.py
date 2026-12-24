"""
Extract the hand-off verification public key from AcmeHR's PFX certificate,
and verify their sample token against it.

Run locally, ONCE, then destroy the PFX and forget the password. The PFX holds
AcmeHR's PRIVATE key — whoever has it can mint a token for any employee, so
it must never reach a server, a repo, or a .env file. Only the PEM this writes
is deployable; a public key is not secret.

    python tools/extract_handoff_public_key.py <cert.pfx|cert.b64> [-o out.pem]
                                               [--token-file sample.txt]

The password is prompted for, never passed as an argument (arguments land in
shell history and process lists). Neither it nor any private key is printed.

Signature verification here deliberately ignores exp: a 120s sample is always
expired by the time it is inspected, and the question being answered is only
"was this signed by the key in this PFX". The real verifier in app/auth/handoff.py
enforces every other check.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import datetime
import getpass
import json
import pathlib
import re
import sys

try:
    import jwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12
except ImportError as exc:
    sys.exit(f"Missing dependency ({exc.name}). Activate the venv and "
             f"pip install -r requirements.txt")

TOKEN_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def read_pfx_bytes(path: pathlib.Path) -> bytes:
    """Raw PFX bytes, whether the file is binary DER or base64 text."""
    raw = path.read_bytes()
    # A real PFX is DER and starts with a SEQUENCE tag (0x30).
    if raw[:1] == b"\x30":
        return raw
    text = "".join(raw.decode("ascii", "ignore").split())
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        sys.exit(f"{path.name} is neither a binary PFX nor valid base64.")


def b64url(segment: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pfx", type=pathlib.Path,
                    help="PFX file, or a text file holding the base64 PFX")
    ap.add_argument("-o", "--out", type=pathlib.Path,
                    default=pathlib.Path("AcmeHR_public.pem"),
                    help="output PEM path (default: AcmeHR_public.pem)")
    ap.add_argument("--token-file", type=pathlib.Path,
                    help="file containing a sample token to verify (e.g. client_jwt.txt)")
    args = ap.parse_args()

    if not args.pfx.is_file():
        sys.exit(f"Not found: {args.pfx}")
    if args.out.exists():
        sys.exit(f"Refusing to overwrite existing {args.out}. Move it aside first.")

    pfx_bytes = read_pfx_bytes(args.pfx)
    print(f"[1/4] read {args.pfx.name} ({len(pfx_bytes)} bytes)")

    password = getpass.getpass("      certificate password (blank if none): ")
    pw = password.encode() if password else None

    try:
        _private_key, cert, _chain = pkcs12.load_key_and_certificates(pfx_bytes, pw)
    except ValueError as exc:
        sys.exit(f"      Could not open the PFX: {exc}\n"
                 f"      Usually a wrong password or a corrupted base64 copy.")
    if cert is None:
        sys.exit("      PFX contains no certificate.")

    # _private_key is intentionally never used, written, or logged.
    print("[2/4] PFX opened")
    print(f"      subject     : {cert.subject.rfc4514_string()}")
    print(f"      issuer      : {cert.issuer.rfc4514_string()}")
    print(f"      serial      : {cert.serial_number:x}")
    print(f"      valid from  : {cert.not_valid_before_utc.isoformat()}")
    print(f"      valid until : {cert.not_valid_after_utc.isoformat()}")

    now = datetime.datetime.now(datetime.timezone.utc)
    if cert.not_valid_after_utc < now:
        print("      WARNING: this certificate has EXPIRED. Tokens will still "
              "verify (we check the token, not the cert) but ask the client to renew.")
    else:
        days = (cert.not_valid_after_utc - now).days
        print(f"      expires in  : {days} days")
        if days < 30:
            print("      WARNING: expires within 30 days — agree a rotation plan now.")

    public_key = cert.public_key()
    key_size = getattr(public_key, "key_size", None)
    if key_size:
        print(f"      key size    : RSA-{key_size}")
        if key_size < 2048:
            sys.exit("      RSA keys under 2048 bits are not acceptable. Stop and "
                     "ask the client to reissue.")

    pem = public_key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # Belt and braces: prove we are about to write nothing private.
    if b"PRIVATE" in pem.upper():
        sys.exit("      ABORT: serialised key contains private material.")

    args.out.write_bytes(pem)
    print(f"[3/4] wrote public key -> {args.out}  ({len(pem)} bytes, public only)")

    # --- verify the sample token, if one was supplied --------------------
    if not args.token_file:
        print("[4/4] no --token-file given; skipped signature verification")
    elif not args.token_file.is_file():
        print(f"[4/4] token file not found: {args.token_file}")
    else:
        text = args.token_file.read_text(encoding="utf-8", errors="replace")
        found = TOKEN_RE.findall(text)
        if not found:
            print(f"[4/4] no JWT found in {args.token_file.name}")
        else:
            token = max(found, key=len)
            header = b64url(token.split(".")[0])
            print(f"[4/4] verifying sample token ({len(token)} chars, "
                  f"alg={header.get('alg')})")
            try:
                claims = jwt.decode(
                    token,
                    key=pem.decode(),
                    algorithms=["RS256"],
                    options={
                        "verify_signature": True,
                        # exp/nbf off by design: an old sample is always expired.
                        "verify_exp": False,
                        "verify_nbf": False,
                        # A sample may predate the agreed aud/iss values.
                        "verify_aud": False,
                        "verify_iss": False,
                    },
                )
            except jwt.InvalidSignatureError:
                print("      SIGNATURE INVALID — the token was NOT signed by this "
                      "certificate. Wrong file, wrong environment, or the client "
                      "signs with a different key.")
                return 1
            except jwt.InvalidTokenError as exc:
                print(f"      token could not be parsed: {type(exc).__name__}: {exc}")
                return 1

            print("      SIGNATURE VALID — this certificate verifies the client's "
                  "tokens.")
            print(f"      claims: {json.dumps(claims, indent=8, sort_keys=True)}")

            for claim, expected in (("iss", "AcmeHR"),
                                    ("aud", "acmebank-kpi-dashboard")):
                actual = claims.get(claim)
                mark = "ok " if actual == expected else "DIFFERS"
                print(f"      {claim:3} : {actual!r} (expected {expected!r}) {mark}")

            ecode = claims.get("Ecode")
            print(f"      Ecode claim : {ecode!r}"
                  + ("" if ecode else "  <-- MISSING, check the claim name"))
            if "iat" not in claims:
                print("      note: no iat claim; the verifier will fall back to nbf.")

    print()
    print("NEXT STEPS")
    print(f"  1. Point the backend at the PEM:  HANDOFF_JWT_KEY_FILE={args.out.resolve()}")
    print("  2. Shred the PFX/base64 file and clear the password from anywhere it")
    print("     was pasted. This script kept no copy of either.")
    print("  3. Do not commit the PFX. The PEM is safe to commit.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
