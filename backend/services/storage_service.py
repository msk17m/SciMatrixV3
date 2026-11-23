"""Storage abstraction (Local FS + AWS S3 / Cloudflare R2 via SigV4) and PDF retention cleanup."""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import logging
from pathlib import Path
import tempfile
from typing import Iterator, Optional
from urllib.parse import quote, urlparse

import httpx
from sqlalchemy.orm import Session

from backend import config
from backend.models import PaperModel, SessionModel, utcnow

logger = logging.getLogger("scimatrix.storage")


def visual_cache_prefix(file_sha256: str) -> str:
    return f"visual_cache/{file_sha256}"


def delete_visual_cache_for_paper(
    storage: "StorageBackend",
    file_sha256: Optional[str],
    visual_assets_json: Optional[str] = None,
) -> None:
    """Deletes any cached visual renders associated with a shredded/expired PDF."""
    if not file_sha256:
        return
    if visual_assets_json:
        try:
            import json
            assets = json.loads(visual_assets_json) or []
            for a in assets:
                aid = a.get("asset_id")
                if aid:
                    storage.delete(f"{visual_cache_prefix(file_sha256)}/{aid}_crop.png")
                    storage.delete(f"{visual_cache_prefix(file_sha256)}/{aid}_full.png")
        except Exception:
            pass


class StorageBackend:
    """Interface for storing, reading, and purging session PDFs and exports."""

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        raise NotImplementedError

    def get_bytes(self, key: str) -> bytes:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        raise NotImplementedError

    def delete(self, key: Optional[str]) -> None:
        raise NotImplementedError

    @contextmanager
    def local_path(self, key: str) -> Iterator[Path]:
        """Yields a local filesystem Path for libraries requiring a file path."""
        data = self.get_bytes(key)
        suffix = Path(key).suffix or ".pdf"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = Path(tmp.name)
        try:
            yield tmp_path
        finally:
            tmp_path.unlink(missing_ok=True)


class LocalStorageBackend(StorageBackend):
    """Path-traversal-hardened local filesystem storage backend."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe(self, key: str) -> Path:
        cleaned = (key or "").replace("\\", "/").strip().lstrip("/")
        if not cleaned or ".." in Path(cleaned).parts:
            raise ValueError("Invalid storage key.")
        candidate = (self.root_dir / cleaned).resolve()
        if not candidate.is_relative_to(self.root_dir):
            raise ValueError("Storage key escaped storage root.")
        return candidate

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:  # noqa: ARG002
        target = self._resolve_safe(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    def get_bytes(self, key: str) -> bytes:
        target = self._resolve_safe(key)
        if not target.is_file():
            raise FileNotFoundError(f"Stored object not found: {key}")
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self._resolve_safe(key).is_file()
        except ValueError:
            return False

    def delete(self, key: Optional[str]) -> None:
        if not key:
            return
        try:
            target = self._resolve_safe(key)
            target.unlink(missing_ok=True)
        except ValueError:
            return

    @contextmanager
    def local_path(self, key: str) -> Iterator[Path]:
        target = self._resolve_safe(key)
        if not target.is_file():
            raise FileNotFoundError(f"Stored object not found: {key}")
        yield target


class S3StorageBackend(StorageBackend):
    """Dependency-light S3 / Cloudflare R2 client using AWS Signature Version 4 over httpx."""

    def __init__(
        self,
        endpoint_url: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str = "auto",
    ) -> None:
        if not (endpoint_url and bucket and access_key and secret_key):
            raise RuntimeError("S3 storage backend requires S3_ENDPOINT_URL, S3_BUCKET, S3_ACCESS_KEY_ID, and S3_SECRET_ACCESS_KEY.")
        self.endpoint_url = endpoint_url.rstrip("/")
        self.bucket = bucket
        self.access_key = access_key
        self.secret_key = secret_key
        self.region = region or "auto"

    def _sign_headers(self, method: str, url: str, payload: bytes, content_type: Optional[str] = None) -> dict:
        parsed = urlparse(url)
        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(payload).hexdigest()

        headers = {
            "host": parsed.netloc,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if content_type:
            headers["content-type"] = content_type

        sorted_keys = sorted(headers.keys())
        canonical_headers = "".join(f"{k}:{headers[k].strip()}\n" for k in sorted_keys)
        signed_headers = ";".join(sorted_keys)
        canonical_uri = quote(parsed.path or "/", safe="/-_.~")
        canonical_request = "\n".join([
            method.upper(),
            canonical_uri,
            parsed.query or "",
            canonical_headers,
            signed_headers,
            payload_hash,
        ])

        credential_scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join([
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ])

        def _sign(k: bytes, msg: str) -> bytes:
            return hmac.new(k, msg.encode("utf-8"), hashlib.sha256).digest()

        k_date = _sign(("AWS4" + self.secret_key).encode("utf-8"), date_stamp)
        k_region = _sign(k_date, self.region)
        k_service = _sign(k_region, "s3")
        k_signing = _sign(k_service, "aws4_request")
        signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

        headers["Authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )
        return headers

    def _object_url(self, key: str) -> str:
        cleaned = key.strip().lstrip("/")
        if ".." in Path(cleaned).parts:
            raise ValueError("Invalid S3 object key.")
        return f"{self.endpoint_url}/{self.bucket}/{cleaned}"

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/pdf") -> str:
        url = self._object_url(key)
        headers = self._sign_headers("PUT", url, data, content_type=content_type)
        with httpx.Client(timeout=60.0) as client:
            resp = client.put(url, content=data, headers=headers)
            resp.raise_for_status()
        return key

    def get_bytes(self, key: str) -> bytes:
        url = self._object_url(key)
        headers = self._sign_headers("GET", url, b"")
        with httpx.Client(timeout=60.0) as client:
            resp = client.get(url, headers=headers)
            if resp.status_code == 404:
                raise FileNotFoundError(key)
            resp.raise_for_status()
            return resp.content

    def exists(self, key: str) -> bool:
        url = self._object_url(key)
        headers = self._sign_headers("HEAD", url, b"")
        with httpx.Client(timeout=20.0) as client:
            resp = client.head(url, headers=headers)
            return resp.status_code == 200

    def delete(self, key: Optional[str]) -> None:
        if not key:
            return
        url = self._object_url(key)
        headers = self._sign_headers("DELETE", url, b"")
        with httpx.Client(timeout=20.0) as client:
            client.delete(url, headers=headers)


def get_storage() -> StorageBackend:
    """Returns configured StorageBackend instance."""
    if config.STORAGE_BACKEND == "s3":
        return S3StorageBackend(
            endpoint_url=config.S3_ENDPOINT_URL,
            bucket=config.S3_BUCKET,
            access_key=config.S3_ACCESS_KEY_ID,
            secret_key=config.S3_SECRET_ACCESS_KEY,
            region=config.S3_REGION,
        )
    return LocalStorageBackend(config.STORAGE_DIR)


def purge_expired_session_pdfs(db: Session, storage: Optional[StorageBackend] = None) -> int:
    """
    Purges stored PDF binaries past their retention window while preserving
    extracted Study Matrices, Cross-Synthesis, Hypothesis reports, and page texts
    for lifetime history and Manuscript Studio citations.
    """
    store = storage or get_storage()
    now = utcnow()
    expired_sessions = (
        db.query(SessionModel)
        .filter(
            SessionModel.pdfs_purged.is_(False),
            SessionModel.pdf_expires_at.isnot(None),
            SessionModel.pdf_expires_at <= now,
        )
        .all()
    )
    purged_files = 0
    for sess in expired_sessions:
        for paper in sess.papers:
            if paper.storage_key:
                # Only delete shared library key if no other active PaperModel references it
                shared_lib = paper.storage_key.startswith("library/")
                other_ref = (
                    db.query(PaperModel)
                    .filter(
                        PaperModel.storage_key == paper.storage_key,
                        PaperModel.id != paper.id,
                    )
                    .first()
                    if shared_lib
                    else None
                )
                if not other_ref:
                    store.delete(paper.storage_key)
                    delete_visual_cache_for_paper(store, paper.file_sha256, paper.visual_assets_json)
                paper.storage_key = None
                purged_files += 1
        sess.pdfs_purged = True
    if expired_sessions:
        db.commit()
        logger.info("Purged %d expired PDF files across %d sessions", purged_files, len(expired_sessions))
    return purged_files


def shred_session_pdfs_now(
    db: Session,
    session_obj: SessionModel,
    storage: Optional[StorageBackend] = None,
) -> int:
    """Immediately shreds raw PDF binaries and cached visual renders for a session while preserving matrices and page texts."""
    store = storage or get_storage()
    shredded = 0
    for paper in session_obj.papers:
        if paper.storage_key:
            store.delete(paper.storage_key)
            paper.storage_key = None
            shredded += 1
        delete_visual_cache_for_paper(store, paper.file_sha256, paper.visual_assets_json)
    session_obj.pdfs_purged = True
    db.commit()
    return shredded

