from io import BytesIO
from uuid import uuid4

import pytest

from reader_station import recovery_objects


def test_capture_restore_inventory_and_hash_checks(tmp_path, monkeypatch):
    image_id, file_id = uuid4(), uuid4()
    payload = {image_id: b"synthetic image", file_id: b"synthetic document"}
    sizes = {key: len(value) for key, value in payload.items()}
    monkeypatch.setattr(recovery_objects, "open_document", lambda key: BytesIO(payload[key]))
    archive = tmp_path / "objects"
    recovery_objects.capture(archive, sizes)
    manifest = recovery_objects.validated_manifest(archive, sizes)
    recovery_objects.verify_storage(sizes, manifest)
    with pytest.raises(ValueError, match="database"):
        recovery_objects.validated_manifest(archive, {file_id: 2})
    (archive / str(image_id)).write_bytes(b"corrupt content")
    with pytest.raises(ValueError, match="checksum"):
        recovery_objects.validated_manifest(archive, sizes)


@pytest.mark.parametrize("body", [b"short", b"long body"])
def test_incomplete_capture_never_creates_manifest(tmp_path, monkeypatch, body):
    monkeypatch.setattr(recovery_objects, "open_document", lambda key: BytesIO(body))
    archive = tmp_path / "objects"
    with pytest.raises(ValueError, match=" database size"):
        recovery_objects.capture(archive, {uuid4(): 7})
    assert not (archive / "manifest.json").exists()
