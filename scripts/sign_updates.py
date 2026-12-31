"""Sign release assets offline with an existing encrypted Ed25519 PEM key."""
import argparse
from getpass import getpass
import hashlib
from pathlib import Path
import re
from cryptography.hazmat.primitives.serialization import load_pem_private_key, Encoding, PublicFormat
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


REPOS = {"desktop": "falezor/Jellyfin-Database-editor", "cockpit": "falezor/cockpit-jellyfin-db-editor"}


def sign(key, project, version, path):
    if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version) or version not in path.name:
        raise ValueError("Check stable release version and filename")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", path.name) or path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular release file")
    digest = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1048576), b""):
            digest.update(chunk)
        size = src.tell()
    message = f"JF-UPDATE-1\n{REPOS[project]}\n{version}\n{path.name}\n{size}\n{digest.hexdigest()}\n"
    signature = key.sign(message.encode("ascii"))
    with path.with_name(path.name + ".sig").open("xb") as out:
        out.write(signature)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=REPOS)
    parser.add_argument("version")
    parser.add_argument("key", type=Path)
    parser.add_argument("assets", type=Path, nargs="+")
    args = parser.parse_args()
    key = load_pem_private_key(args.key.read_bytes(), password=getpass("PEM password: ").encode())
    if not isinstance(key, Ed25519PrivateKey):
        parser.error("Expected Ed25519")
    print("Public key", key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex())
    for path in args.assets:
        sign(key, args.project, args.version, path)


if __name__ == "__main__":
    main()
