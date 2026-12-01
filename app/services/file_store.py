"""처방전·약봉투 원본 파일 및 페이지 이미지 저장소 인터페이스. 담당: 재경

- 로컬 개발 환경은 LocalFileStore, 배포 환경(S3)은 S3FileStore가 같은 FileStore 프로토콜을 구현합니다.
- ScanRepository(read_file=store.read)에 그대로 주입할 수 있도록 read() 시그니처를 맞췄습니다.
- delete()와 delete_prefix()는 대상이 이미 없어도 에러 없이 통과(멱등성)하도록 처리합니다.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from pathlib import Path
from typing import Protocol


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
        """prefix 아래 파일을 모두 삭제합니다. 대상이 없으면 조용히 통과합니다(멱등)."""
        ...


class LocalFileStore:
    """로컬 디스크 기반 FileStore 구현 (개발·테스트용)."""

    def __init__(self, base_dir: str | Path) -> None:
        self._base_dir = Path(base_dir).resolve()

    def _resolve_path(self, path: str) -> Path:
        target = (self._base_dir / path).resolve()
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

        def _rmtree() -> None:
            shutil.rmtree(target, ignore_errors=True)

        await asyncio.to_thread(_rmtree)


class S3FileStore:
    """AWS S3 기반 FileStore 구현 (배포용 — 구현 예정)."""

    def __init__(self, bucket: str, *, prefix: str = "") -> None:
        self._bucket = bucket
        self._prefix = prefix.strip("/")

    async def save(self, path: str, data: bytes, *, content_type: str | None = None) -> str:
        raise NotImplementedError("S3FileStore.save는 S3 설정 확정 후 구현 예정입니다.")

    async def read(self, path: str) -> bytes:
        raise NotImplementedError("S3FileStore.read는 S3 설정 확정 후 구현 예정입니다.")

    async def delete(self, path: str) -> None:
        raise NotImplementedError("S3FileStore.delete는 S3 설정 확정 후 구현 예정입니다.")

    async def delete_prefix(self, prefix: str) -> None:
        raise NotImplementedError("S3FileStore.delete_prefix는 S3 설정 확정 후 구현 예정입니다.")
