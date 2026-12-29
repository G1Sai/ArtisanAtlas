"""Run on the authorized assistant's private machine, never commit its key.

Initialize once, then enroll only the printed public key in Atlas admin.
Use JSON on stdin; preserve request_id and JSON content when retrying.
"""

import argparse
import base64
import hashlib
import json
import os
import stat
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

PATH = "/staff/assistant-drafts/v1/"
VERSION = "atlas-dot-draft-v1"
MAX_BODY = 16 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "Redirect refused", headers, fp)


def generate(path):
    key = Ed25519PrivateKey.generate()
    # Exclusive creation and mode 0600 before writing any private bytes.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as output:
        output.write(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
    print(key.public_key().public_bytes_raw().hex())


def load_key(path):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError("Private key must be a regular, owner-only (0600) file.")
        secret = source.read(33)
    return Ed25519PrivateKey.from_private_bytes(secret)


def send(path, origin, credential, envelope=False):
    # Never send signed draft data to another origin or follow redirects.
    url = urlsplit(origin)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.netloc != url.hostname
        or not url.hostname.endswith((".up.railway.app", ".onrender.com"))
        or url.path
        or url.query
        or url.fragment
        or url.username
        or url.password
    ):
        raise ValueError("Use the exact HTTPS hosting origin without a trailing slash.")
    credential = str(uuid.UUID(credential))
    payload = json.loads(sys.stdin.buffer.read(MAX_BODY + 1))
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_BODY:
        raise ValueError("Draft exceeds request limit.")
    timestamp = str(int(time.time()))
    digest = hashlib.sha256(body).hexdigest()
    message = (f"{VERSION}\nPOST\n{origin}{PATH}\n{credential}\n{timestamp}\n{digest}").encode(
        "ascii"
    )
    signature = base64.b64encode(load_key(path).sign(message)).decode("ascii")
    headers = {"Content-Type": "application/json"}
    if envelope:
        wire = json.dumps({
            "credential": credential, "timestamp": timestamp, "signature": signature,
            "payload_b64": base64.b64encode(body).decode("ascii"),
        }, separators=(",", ":")).encode("utf-8")
    else:
        wire = body
        headers.update({
            "X-Atlas-Assistant-Key": credential,
            "X-Atlas-Assistant-Time": timestamp,
            "X-Atlas-Assistant-Signature": signature,
        })
    request = urllib.request.Request(origin + PATH, data=wire, method="POST", headers=headers)
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=20) as result:
            data = json.loads(result.read(MAX_BODY + 1))
            print(json.dumps(data, indent=2))
    except urllib.error.HTTPError as exc:
        # Server responses never echo request values; avoid dumping unexpected HTML.
        code = "request_failed"
        if exc.headers.get_content_type() == "application/json":
            try:
                data = json.loads(exc.read(MAX_BODY + 1))
                code = data.get("error", code)
            except (ValueError, AttributeError):
                pass
        print(json.dumps({"status": exc.code, "error": code}), file=sys.stderr)
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser(
        "init", help="Generate an owner-only key; print only the public key."
    )
    init.add_argument("--key", type=Path, required=True)
    request = commands.add_parser("request", help="Send one signed JSON operation from stdin.")
    request.add_argument("--key", type=Path, required=True)
    request.add_argument("--origin", required=True)
    request.add_argument("--credential", required=True)
    request.add_argument("--envelope", action="store_true", help="Use signed JSON envelope instead of extension headers.")
    args = parser.parse_args()
    try:
        if args.command == "init":
            generate(args.key)
        else:
            send(args.key, args.origin, args.credential, args.envelope)
    except (OSError, ValueError, urllib.error.URLError):
        print(
            "Local key, input, or connection error; no secret or request body logged.",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
