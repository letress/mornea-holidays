#!/usr/bin/env python3
"""Create and verify the signed manifest of the holiday data (Ed25519).

The app downloads `manifest.json` and `manifest.sig`, checks the signature with the public key that
is built into the app, and then checks every file it downloads against the SHA-256 listed in the
manifest. The host serving the files therefore does not have to be trusted.

    sign.py keygen   --private-out FILE --public-out FILE
    sign.py manifest --data DIR [--sequence N] [--checked YYYY-MM-DD]
    sign.py verify   --data DIR --public-key FILE

Keys are raw 32-byte values, base64 encoded. The private key is read from the environment variable
HOLIDAYS_SIGNING_KEY (CI) or from --private-key FILE. Run with `uv run --with cryptography`.

manifest.sig contains the base64 signature over the exact bytes of manifest.json.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

SCHEMA = 1
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sig"
# Files that are part of the data set. The manifest and its signature are not listed in themselves.
EXCLUDED = {MANIFEST, SIGNATURE}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def dump(value) -> bytes:
    """Canonical JSON: sorted keys, compact, UTF-8, trailing newline. The signature covers these bytes."""
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def load_private_key(path: Path | None) -> Ed25519PrivateKey:
    raw = os.environ.get("HOLIDAYS_SIGNING_KEY")
    if raw is None and path is not None:
        raw = path.read_text(encoding="ascii")
    if not raw:
        sys.exit("No signing key: set HOLIDAYS_SIGNING_KEY or pass --private-key FILE")
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw.strip()))


def public_raw(key: Ed25519PrivateKey | Ed25519PublicKey) -> bytes:
    public = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    return public.public_bytes(Encoding.Raw, PublicFormat.Raw)


def cmd_keygen(args: argparse.Namespace) -> int:
    for target in (args.private_out, args.public_out):
        if target.exists():
            sys.exit(f"Refusing to overwrite {target}")
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    args.private_out.parent.mkdir(parents=True, exist_ok=True)
    args.private_out.write_text(b64(seed) + "\n", encoding="ascii")
    args.private_out.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 0600
    args.public_out.write_text(b64(public_raw(key)) + "\n", encoding="ascii")
    print(f"private key: {args.private_out} (keep it secret, never commit it)")
    print(f"public key:  {args.public_out}")
    return 0


def file_digests(data: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(data.iterdir())
        if path.is_file() and path.name not in EXCLUDED
    }


def cmd_manifest(args: argparse.Namespace) -> int:
    key = load_private_key(args.private_key)
    index = json.loads((args.data / "index.json").read_text(encoding="utf-8"))
    previous = args.data / MANIFEST
    sequence = args.sequence
    if sequence is None:
        old = json.loads(previous.read_text(encoding="utf-8")) if previous.is_file() else {}
        sequence = int(old.get("sequence", 0)) + 1
    manifest = {
        "schema": SCHEMA,
        # Monotonic counter: the app refuses a manifest with a lower sequence than the one it has
        # (protects against being served an old, validly signed data set).
        "sequence": sequence,
        "version": index["version"],
        "generated": index["generated"],
        # Last time the workflow verified the data against the source, even if nothing changed.
        "checked": args.checked or datetime.date.today().isoformat(),
        "source": index["source"],
        "files": file_digests(args.data),
    }
    body = dump(manifest)
    (args.data / MANIFEST).write_bytes(body)
    (args.data / SIGNATURE).write_text(b64(key.sign(body)) + "\n", encoding="ascii")
    print(f"signed manifest sequence {sequence}, {len(manifest['files'])} files")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    public = Ed25519PublicKey.from_public_bytes(base64.b64decode(args.public_key.read_text(encoding="ascii").strip()))
    body = (args.data / MANIFEST).read_bytes()
    signature = base64.b64decode((args.data / SIGNATURE).read_text(encoding="ascii").strip())
    try:
        public.verify(signature, body)
    except InvalidSignature:
        print("INVALID signature", file=sys.stderr)
        return 1
    manifest = json.loads(body)
    actual = file_digests(args.data)
    problems = [name for name, digest in manifest["files"].items() if actual.get(name) != digest]
    problems += [name for name in actual if name not in manifest["files"]]
    if problems:
        print("Files do not match the manifest: " + ", ".join(sorted(set(problems))), file=sys.stderr)
        return 1
    print(f"OK: signature valid, {len(actual)} files match (sequence {manifest['sequence']})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    keygen = sub.add_parser("keygen")
    keygen.add_argument("--private-out", type=Path, required=True)
    keygen.add_argument("--public-out", type=Path, required=True)
    keygen.set_defaults(run=cmd_keygen)

    manifest = sub.add_parser("manifest")
    manifest.add_argument("--data", type=Path, required=True)
    manifest.add_argument("--private-key", type=Path)
    manifest.add_argument("--sequence", type=int)
    manifest.add_argument("--checked")
    manifest.set_defaults(run=cmd_manifest)

    verify = sub.add_parser("verify")
    verify.add_argument("--data", type=Path, required=True)
    verify.add_argument("--public-key", type=Path, required=True)
    verify.set_defaults(run=cmd_verify)

    args = parser.parse_args()
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
