"""Jellyfin DB Editor portable backups, shared by desktop and Cockpit."""
import hashlib
import os
from pathlib import Path
import shutil
import sqlite3
import struct
import time
from contextlib import closing

MAGIC = b"JFBACKUP"
PREFIX = struct.Struct(">8sBB6xQQ")
HEADER_SIZE = PREFIX.size + 32
BLOCK = 1024 * 1024
ORIGINS = {1: "desktop", 2: "cockpit"}


def validate_database(path):
    path = Path(path).absolute()
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid database file")
    for suffix in ("-wal", "-journal"):
        side = Path(str(path) + suffix)
        if side.exists() and side.stat().st_size:
            raise ValueError("Expected a standalone database")
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='BaseItems'").fetchone():
            raise ValueError("Missing Jellyfin BaseItems table")
        db.execute("SELECT Id,Type,Name,Path FROM BaseItems LIMIT 0")
        size = db.execute("PRAGMA page_size").fetchone()[0] * db.execute("PRAGMA page_count").fetchone()[0]
        if size != path.stat().st_size or db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Invalid SQLite database")
    return size


def export_file(path, output, origin):
    if origin not in ORIGINS:
        raise ValueError("Unknown backup origin")
    size = validate_database(path)
    prefix = PREFIX.pack(MAGIC, 1, origin, int(time.time()), size)
    digest = hashlib.sha256(prefix)
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(BLOCK), b""):
            digest.update(chunk)
        if source.tell() != size:
            raise ValueError("Backup changed")
        source.seek(0)
        output.write(prefix + digest.digest())
        shutil.copyfileobj(source, output, BLOCK)
    return size + HEADER_SIZE


def receive(source, size, output, directory, portable=False):
    """Read exactly one framed file. The caller publishes only after validation."""
    if type(size) is not int or not 512 <= size <= 32 * 1024**3 or size % 512 not in (0, HEADER_SIZE):
        raise ValueError("Invalid SQLite file size")
    if size > shutil.disk_usage(directory).free - 64 * 1024**2:
        raise ValueError("Insufficient free space")
    remaining = size
    origin = "sqlite"
    digest = None
    while remaining:
        wanted = min(remaining, BLOCK)
        chunk = source.read(wanted)
        if len(chunk) != wanted:
            raise ValueError("Incomplete transfer")
        if remaining == size:
            if chunk.startswith(MAGIC):
                prefix = chunk[:PREFIX.size]
                magic, version, tag, created, length = PREFIX.unpack(prefix)
                if version != 1 or tag not in ORIGINS or length != size - HEADER_SIZE:
                    raise ValueError("Unsupported or incomplete .jfbackup")
                digest = hashlib.sha256(prefix)
                expected = chunk[PREFIX.size:HEADER_SIZE]
                origin = ORIGINS[tag]
                chunk = chunk[HEADER_SIZE:]
            elif portable:
                raise ValueError("Expected a .jfbackup file")
            if not chunk.startswith(b"SQLite format 3\0"):
                raise ValueError("Expected a standalone SQLite database")
        if digest:
            digest.update(chunk)
        output.write(chunk)
        remaining -= wanted
    if digest and digest.digest() != expected:
        raise ValueError("Invalid .jfbackup checksum")
    output.flush()
    os.fsync(output.fileno())
    return origin
