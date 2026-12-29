"""처방전·약봉투 원본 파일 및 페이지 이미지 저장소 인터페이스. 담당: 재경

- 로컬 개발 환경은 LocalFileStore, 배포 환경(S3)은 S3FileStore가 같은 FileStore 프로토콜을 구현합니다.
- ScanRepository(read_file=store.read)에 그대로 주입할 수 있도록 read() 시그니처를 맞췄습니다.
- delete()와 delete_prefix()는 대상이 이미 없어도 에러 없이 통과(멱등성)하도록 처리합니다. 일부를 못 지우면 예외를 냅니다.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Protocol

_WINDOWS_DRIVE_RE = re.compile(r"^[a-zA-Z]:")


class FileStore(Protocol):
    """로컬 디스크 / AWS S3 공통 파일 저장소 인터페이스."""

    async def save(self, path: str, data: bytes, *, content_type: str | None = None) -> str:
        """바이트 데이터를 지정한 상대 경로(path)에 저장하고 저장된 경로(키)를 반환합니다."""
        ...

    async def read(self, path: str) -> bytes:
        """저장된 경로(path)의 파일 바이트를 읽어 반환합니다. 없으면 FileNotFoundError를 발생시킵니다."""
        ...

    async def delete(self, path: str) -> None:
        """저장된 경로(path)의 파일을 삭제합니다. 이미 없는 파일이면 조용히 무시합니다."""
        ...

    async def delete_prefix(self, prefix: str) -> None:
        """prefix 아래 파일을 모두 삭제합니다. 대상이 없으면 조용히 통과하고(멱등), 일부를 못 지우면 예외를 냅니다."""
        ...


def _validate_relative_key(path: str) -> str:
    """상대 저장소 키를 검증하고 정규화합니다. 절대 경로와 상위 경로(../) 이동을 차단합니다."""
    if not path or path.startswith(("/", "\\")) or _WINDOWS_DRIVE_RE.match(path):
        raise ValueError(f"허용되지 않은 파일 경로입니다: {path}")

    parts = [p for p in re.split(r"[/\\]+", path) if p and p != "."]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"허용되지 않은 파일 경로입니다: {path}")
    return "/".join(parts)


class LocalFileStore:
    """로컬 디스크 기반 FileStore 구현 (개발·테스트용)."""

    def __init__(self, base_dir: str | Path) -> None:
        self._base_dir = Path(base_dir).resolve()

    def _resolve_path(self, path: str) -> Path:
        clean = _validate_relative_key(path)  # OS와 상관없이 절대 경로·../를 같은 규칙으로 막음
        target = (self._base_dir / clean).resolve()
        if not target.is_relative_to(self._base_dir):
            raise ValueError(f"허용되지 않은 파일 경로입니다: {path}")
        return target

    async def save(self, path: str, data: bytes, *, content_type: str | None = None) -> str:
        del content_type  # 로컬 디스크 저장에서는 사용하지 않음
        target = self._resolve_path(path)
        if target == self._base_dir:
            raise ValueError(f"허용되지 않은 파일 경로입니다: {path}")

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                tmp_path.replace(target)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise

        await asyncio.to_thread(_write)
        return path

    async def read(self, path: str) -> bytes:
        target = self._resolve_path(path)
        return await asyncio.to_thread(target.read_bytes)

    async def delete(self, path: str) -> None:
        target = self._resolve_path(path)

        def _unlink() -> None:
            target.unlink(missing_ok=True)

        await asyncio.to_thread(_unlink)

    async def delete_prefix(self, prefix: str) -> None:
        target = self._resolve_path(prefix)
        if target == self._base_dir:
            raise ValueError(f"허용되지 않은 접두어 경로입니다: {prefix}")

        def _ignore_missing(func: Any, path: str, exc: BaseException) -> None:
            if not isinstance(exc, FileNotFoundError):  # 이미 없으면 멱등하게 통과, 나머지는 올림
                raise exc

        def _rmtree() -> None:
            shutil.rmtree(target, onexc=_ignore_missing)

        await asyncio.to_thread(_rmtree)


class S3FileStore:
    """AWS S3 기반 FileStore 구현 (배포용)."""

    def __init__(
        self,
        bucket: str,
        *,
        prefix: str = "",
        region_name: str = "ap-northeast-2",
        client: Any | None = None,
    ) -> None:
        if not bucket:
            raise ValueError("AWS_S3_BUCKET 설정이 비어 있습니다.")
        self._bucket = bucket
        self._prefix = prefix.strip("/")
        self._region_name = region_name
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3  # type: ignore[import-untyped]

            self._client = boto3.client("s3", region_name=self._region_name)
        return self._client

    def _build_key(self, path: str) -> str:
        clean = _validate_relative_key(path)
        return f"{self._prefix}/{clean}" if self._prefix else clean

    async def save(self, path: str, data: bytes, *, content_type: str | None = None) -> str:
        key = self._build_key(path)
        client = self._get_client()

        def _put() -> None:
            # 처방전 원본이라 버킷 기본 설정에 기대지 않고 SSE-S3로 암호화를 요청함(ARCHITECTURE D4)
            kwargs: dict[str, Any] = {
                "Bucket": self._bucket,
                "Key": key,
                "Body": data,
                "ServerSideEncryption": "AES256",
            }
            if content_type:
                kwargs["ContentType"] = content_type
            client.put_object(**kwargs)

        await asyncio.to_thread(_put)
        return path

    async def read(self, path: str) -> bytes:
        key = self._build_key(path)
        client = self._get_client()

        def _get() -> bytes:
            try:
                resp = client.get_object(Bucket=self._bucket, Key=key)
                return resp["Body"].read()
            except Exception as e:
                err_code = getattr(e, "response", {}).get("Error", {}).get("Code")
                if err_code in ("NoSuchKey", "404"):
                    raise FileNotFoundError(path) from None
                raise

        return await asyncio.to_thread(_get)

    async def delete(self, path: str) -> None:
        key = self._build_key(path)
        client = self._get_client()

        def _del() -> None:
            client.delete_object(Bucket=self._bucket, Key=key)

        await asyncio.to_thread(_del)

    async def delete_prefix(self, prefix: str) -> None:
        key = self._build_key(prefix)
        # scans/1 삭제 시 scans/10 이 함께 지워지지 않도록 디렉터리 경계(/)를 보장
        key_prefix = key if key.endswith("/") else f"{key}/"
        client = self._get_client()

        def _del_prefix() -> None:
            token: str | None = None
            while True:
                list_kwargs: dict[str, Any] = {"Bucket": self._bucket, "Prefix": key_prefix}
                if token:
                    list_kwargs["ContinuationToken"] = token
                resp = client.list_objects_v2(**list_kwargs)

                objects = [{"Key": obj["Key"]} for obj in resp.get("Contents", [])]
                if objects:
                    result = client.delete_objects(
                        Bucket=self._bucket,
                        Delete={"Objects": objects, "Quiet": True},
                    )
                    # 일부 실패는 예외 없이 Errors로만 옴. 예외로 올려 부른 쪽이 실패를 알게 함(NFR-004)
                    errors = (result or {}).get("Errors") or []
                    if errors:
                        codes = sorted({str(e.get("Code")) for e in errors})
                        raise RuntimeError(f"S3 파일 {len(errors)}개를 지우지 못했습니다: {', '.join(codes)}")

                if not resp.get("IsTruncated"):
                    break
                token = resp.get("NextContinuationToken")

        await asyncio.to_thread(_del_prefix)


def get_file_store(config: Any | None = None) -> FileStore:
    """환경 변수(FILE_STORE_BACKEND)에 따라 LocalFileStore 또는 S3FileStore를 반환합니다."""
    if config is None:
        from app.core.config import Config

        config = Config()

    backend = str(config.FILE_STORE_BACKEND).strip().lower()
    if backend == "local":
        return LocalFileStore(config.LOCAL_UPLOAD_DIR)
    if backend == "s3":
        return S3FileStore(
            bucket=config.AWS_S3_BUCKET,
            prefix=config.AWS_S3_PREFIX,
            region_name=config.AWS_REGION,
        )
    raise ValueError(f"지원하지 않는 FILE_STORE_BACKEND입니다: {config.FILE_STORE_BACKEND}")
