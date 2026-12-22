from functools import lru_cache
from os import fsync
from pathlib import Path, PurePosixPath
from xml.etree.ElementTree import ParseError
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Literal
from uuid import UUID
from zipfile import BadZipFile, ZipFile

import boto3
from botocore.config import Config
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException

from .config import settings

MAX_DOCUMENT = 64 * 1024 * 1024
MAX_EPUB_EXPANDED = 160 * 1024 * 1024
MAX_EPUB_METADATA = 2 * 1024 * 1024
DocumentKind = Literal["pdf", "epub"]


def document_kind(file: BinaryIO) -> DocumentKind:
    prefix = file.read(1024)
    file.seek(0)
    if prefix.startswith(b"%PDF-"):
        return "pdf"
    if not prefix.startswith(b"PK\x03\x04"):
        raise ValueError("Choose a PDF or DRM-free EPUB.")
    try:
        with ZipFile(file) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            if (len(entries) > 10_000 or len(names) != len(entries)
                or sum(entry.file_size for entry in entries) > MAX_EPUB_EXPANDED
                or any(entry.file_size > MAX_DOCUMENT or entry.flag_bits & 1
                       or "\\" in entry.filename or entry.filename.startswith("/")
                       or ".." in PurePosixPath(entry.filename).parts for entry in entries)
                or "META-INF/container.xml" not in names
                or "META-INF/rights.xml" in names
                or archive.getinfo("mimetype").file_size != 20
                or archive.read("mimetype") != b"application/epub+zip"):
                raise ValueError("This EPUB is protected, invalid, or exceeds the archive limits.")
            container = epub_xml(archive, "META-INF/container.xml")
            root = container.find(".//{*}rootfile")
            if root is None or not root.get("full-path"):
                raise ValueError("The EPUB is missing its package document.")
            package = epub_xml(archive, root.get("full-path"))
            if package.find("{*}spine/{*}itemref") is None:
                raise ValueError("The EPUB has no reading order.")
    except (BadZipFile, KeyError, NotImplementedError, RuntimeError, ParseError, DefusedXmlException):
        raise ValueError("This EPUB is invalid or uses unsupported compression.") from None
    finally:
        file.seek(0)
    return "epub"


def epub_xml(archive: ZipFile, name: str):
    if archive.getinfo(name).file_size > MAX_EPUB_METADATA:
        raise ValueError("The EPUB package metadata exceeds 2 MiB.")
    return fromstring(archive.read(name), forbid_entities=True, forbid_external=True)


def document_storage_enabled() -> bool:
    config = settings()
    return bool(config.document_s3_bucket or config.document_directory)


@lru_cache
def s3():
    config = settings()
    return boto3.client(
        "s3", endpoint_url=config.document_s3_endpoint or None, region_name=config.document_s3_region or None,
        config=Config(connect_timeout=5, read_timeout=15, retries={"total_max_attempts": 3}),
    )


def object_key(item_id: UUID) -> str:
    return f"reader-station/documents/{item_id}"


def store_document(item_id: UUID, stream: BinaryIO, size: int):
    config = settings()
    if config.document_s3_bucket:
        s3().put_object(Bucket=config.document_s3_bucket, Key=object_key(item_id), Body=stream,
                       ContentLength=size, ContentType="application/octet-stream")
        return
    directory = Path(config.document_directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, delete=False) as temp:
        path = Path(temp.name)
        try:
            while chunk := stream.read(1024 * 1024):
                temp.write(chunk)
            temp.flush()
            fsync(temp.fileno())
            path.replace(directory / str(item_id))
        finally:
            path.unlink(missing_ok=True)


def open_document(item_id: UUID):
    config = settings()
    if config.document_s3_bucket:
        return s3().get_object(Bucket=config.document_s3_bucket, Key=object_key(item_id))["Body"]
    return (Path(config.document_directory) / str(item_id)).open("rb")


def remove_document(item_id: UUID):
    config = settings()
    if config.document_s3_bucket:
        s3().delete_object(Bucket=config.document_s3_bucket, Key=object_key(item_id))
    else:
        (Path(config.document_directory) / str(item_id)).unlink(missing_ok=True)
