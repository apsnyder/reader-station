"""Materialize or verify Reader file objects against a quiesced database.

Contains only objects referenced by PostgreSQL. Run alongside a PostgreSQL dump,
with all Reader web and worker writers stopped for the complete capture window.
"""
import argparse
import json
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import engine
from .document_storage import open_document, store_document
from .feed_models import FeedImage
from .library_models import DocumentObject

CHUNK = 1024 * 1024


def inventory():
    with Session(engine()) as db:
        rows = [*db.execute(select(DocumentObject.item_id, DocumentObject.size)),
                *db.execute(select(FeedImage.id, FeedImage.size))]
    sizes = dict(rows)
    if len(sizes) != len(rows) or any(size < 1 for size in sizes.values()):
        raise ValueError("Object inventory is inconsistent")
    return sizes


def fingerprint(stream, size, output=None):
    digest = sha256()
    remaining = size
    while remaining:
        block = stream.read(min(CHUNK, remaining))
        if not block:
            raise ValueError("Object is shorter than its database size")
        if output is not None:
            output.write(block)
        digest.update(block)
        remaining -= len(block)
    if stream.read(1):
        raise ValueError("Object is larger than its database size")
    return digest.hexdigest()


def capture(directory, sizes):
    directory.mkdir(mode=0o700)
    manifest = {}
    for item_id, size in sorted(sizes.items()):
        with open_document(item_id) as stream, (directory / str(item_id)).open("xb") as output:
            manifest[str(item_id)] = {"bytes": size, "sha256": fingerprint(stream, size, output)}
    # Write only after all objects have been copied successfully.
    with (directory / "manifest.json").open("x", encoding="utf-8") as output:
        json.dump(manifest, output, sort_keys=True, indent=2)


def validated_manifest(directory, sizes):
    with (directory / "manifest.json").open(encoding="utf-8") as source:
        manifest = json.load(source)
    if {str(item_id): size for item_id, size in sizes.items()} != {
        key: value["bytes"] for key, value in manifest.items()
    }:
        raise ValueError("Object manifest does not match the restored database")
    for name, entry in manifest.items():
        with (directory / name).open("rb") as source:
            if fingerprint(source, entry["bytes"]) != entry["sha256"]:
                raise ValueError("Object archive checksum mismatch")
    return manifest


def verify_storage(sizes, manifest):
    for item_id, size in sizes.items():
        with open_document(item_id) as source:
            if fingerprint(source, size) != manifest[str(item_id)]["sha256"]:
                raise ValueError("Restored object checksum mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "check-archive", "restore-empty", "verify-storage"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    sizes = inventory()
    if args.action == "capture":
        capture(args.directory, sizes)
    else:
        manifest = validated_manifest(args.directory, sizes)
        if args.action == "restore-empty":
            # The caller must supply an isolated, empty destination. Refuse
            # existing referenced keys before writing any content.
            from botocore.exceptions import ClientError

            for item_id in sizes:
                try:
                    with open_document(item_id):
                        pass
                except FileNotFoundError:
                    pass
                except ClientError as error:
                    if error.response["Error"]["Code"] not in {"NoSuchKey", "NotFound", "404"}:
                        raise
                else:
                    raise ValueError("Destination already has a Reader object; restore refused")
            for name, entry in manifest.items():
                with (args.directory / name).open("rb") as source:
                    store_document(UUID(name), source, entry["bytes"])
            verify_storage(sizes, manifest)
        elif args.action == "verify-storage":
            verify_storage(sizes, manifest)
    print(f"{args.action}: {len(sizes)} objects, {sum(sizes.values())} bytes")


if __name__ == "__main__":
    main()
