"""LocalFileStore, S3FileStore, get_file_store 단위 테스트. 담당: 재경"""

from __future__ import annotations

import io
import os
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.file_store import LocalFileStore, S3FileStore, get_file_store


class _FakeS3Error(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class _FakeS3Client:
    """네트워크 호출 없이 S3FileStore 동작과 페이지네이션을 검증하는 인메모리 S3 모조 객체."""

    def __init__(self, *, page_size: int = 2) -> None:
        self.objects: dict[str, tuple[bytes, str | None]] = {}
        self.page_size = page_size
        self.fail_delete_keys: set[str] = set()  # delete_objects가 Errors로 돌려줄 키
        self.encryption: dict[str, str | None] = {}  # 키별 put_object의 ServerSideEncryption 값

    def put_object(self, **kwargs: Any) -> None:
        self.objects[kwargs["Key"]] = (kwargs["Body"], kwargs.get("ContentType"))
        self.encryption[kwargs["Key"]] = kwargs.get("ServerSideEncryption")

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        key = kwargs["Key"]
        if key not in self.objects:
            raise _FakeS3Error("NoSuchKey")
        body, _ = self.objects[key]
        return {"Body": io.BytesIO(body)}

    def delete_object(self, **kwargs: Any) -> None:
        self.objects.pop(kwargs["Key"], None)

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        prefix = kwargs["Prefix"]
        token = kwargs.get("ContinuationToken")
        matched = sorted(k for k in self.objects if k.startswith(prefix) and (token is None or k > token))
        chunk = matched[: self.page_size]
        is_truncated = len(matched) > self.page_size
        result: dict[str, Any] = {
            "Contents": [{"Key": k} for k in chunk],
            "IsTruncated": is_truncated,
        }
        if is_truncated:
            result["NextContinuationToken"] = chunk[-1]
        return result

    def delete_objects(self, **kwargs: Any) -> dict[str, Any]:
        """실제 S3처럼 일부 키가 실패해도 예외 없이 응답의 Errors에 담아 돌려줍니다."""
        errors = []
        for item in kwargs["Delete"].get("Objects", []):
            if item["Key"] in self.fail_delete_keys:
                errors.append({"Key": item["Key"], "Code": "AccessDenied", "Message": "Access Denied"})
                continue
            self.objects.pop(item["Key"], None)
        return {"Errors": errors} if errors else {}


# ---------------------------------------------------------------------------
# LocalFileStore 테스트
# ---------------------------------------------------------------------------
async def test_local_file_store_save_read_delete_and_idempotency(tmp_path) -> None:
    store = LocalFileStore(tmp_path)

    saved = await store.save("scans/10/original-0.pdf", b"%PDF-1.7", content_type="application/pdf")
    assert saved == "scans/10/original-0.pdf"
    assert await store.read("scans/10/original-0.pdf") == b"%PDF-1.7"

    await store.delete("scans/10/original-0.pdf")
    await store.delete("scans/10/original-0.pdf")  # 없는 파일 재삭제도 에러 없이 통과(멱등)

    with pytest.raises(FileNotFoundError):
        await store.read("scans/10/original-0.pdf")


async def test_local_file_store_delete_prefix_only_removes_target_scan(tmp_path) -> None:
    store = LocalFileStore(tmp_path)
    await store.save("scans/1/original-0.jpg", b"scan1-orig")
    await store.save("scans/1/page-1.jpg", b"scan1-p1")
    await store.save("scans/10/page-1.jpg", b"scan10-p1")

    await store.delete_prefix("scans/1/")
    await store.delete_prefix("scans/1/")  # 이미 지워진 접두어 재호출(멱등)

    with pytest.raises(FileNotFoundError):
        await store.read("scans/1/original-0.jpg")
    with pytest.raises(FileNotFoundError):
        await store.read("scans/1/page-1.jpg")
    # scans/10 은 영향을 받지 않아야 함
    assert await store.read("scans/10/page-1.jpg") == b"scan10-p1"


async def test_local_file_store_delete_prefix_raises_when_some_files_fail(tmp_path, monkeypatch) -> None:
    """S3와 같이, 일부 파일을 못 지우면 조용히 넘기지 않고 예외를 냅니다."""
    store = LocalFileStore(tmp_path)
    await store.save("scans/x/page-1.png", b"p1")
    await store.save("scans/x/page-2.png", b"p2")
    real_unlink = os.unlink

    def flaky_unlink(path, *args, **kwargs):
        if str(path).endswith("page-2.png"):
            raise PermissionError(path)
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", flaky_unlink)

    with pytest.raises(PermissionError):
        await store.delete_prefix("scans/x")

    assert await store.read("scans/x/page-2.png") == b"p2"


@pytest.mark.parametrize(
    "bad_path",
    [
        "../outside.txt",
        "scans/../../outside.txt",
        "/etc/passwd",
        "C:\\Windows\\System32\\drivers\\etc\\hosts",
    ],
)
async def test_local_file_store_blocks_traversal_and_absolute_paths(tmp_path, bad_path: str) -> None:
    store = LocalFileStore(tmp_path)

    with pytest.raises(ValueError):
        await store.save(bad_path, b"hack")
    with pytest.raises(ValueError):
        await store.read(bad_path)
    with pytest.raises(ValueError):
        await store.delete(bad_path)
    with pytest.raises(ValueError):
        await store.delete_prefix(bad_path)


async def test_local_file_store_blocks_root_delete_prefix(tmp_path) -> None:
    store = LocalFileStore(tmp_path)
    with pytest.raises(ValueError):
        await store.delete_prefix(".")


# ---------------------------------------------------------------------------
# S3FileStore 테스트
# ---------------------------------------------------------------------------
async def test_s3_file_store_save_read_delete_and_not_found() -> None:
    fake_client = _FakeS3Client()
    store = S3FileStore(bucket="daol-test-bucket", prefix="prod", client=fake_client)

    saved = await store.save("scans/7/page-1.png", b"png-bytes", content_type="image/png")
    assert saved == "scans/7/page-1.png"
    assert fake_client.objects["prod/scans/7/page-1.png"] == (b"png-bytes", "image/png")
    assert await store.read("scans/7/page-1.png") == b"png-bytes"

    await store.delete("scans/7/page-1.png")
    await store.delete("scans/7/page-1.png")  # 멱등 삭제

    with pytest.raises(FileNotFoundError):
        await store.read("scans/7/page-1.png")


async def test_s3_file_store_delete_prefix_paginates_and_preserves_siblings() -> None:
    fake_client = _FakeS3Client(page_size=2)
    store = S3FileStore(bucket="daol-test-bucket", client=fake_client)

    for i in range(1, 6):
        await store.save(f"scans/1/page-{i}.png", f"p{i}".encode())
    await store.save("scans/10/page-1.png", b"other-scan")

    await store.delete_prefix("scans/1")  # 슬래시 없이 넘겨도 scans/1/ 경계로 삭제

    assert all(not k.startswith("scans/1/") for k in fake_client.objects)
    assert await store.read("scans/10/page-1.png") == b"other-scan"


async def test_s3_file_store_save_requests_server_side_encryption() -> None:
    """처방전 원본은 버킷 설정과 상관없이 SSE-S3(AES256)로 암호화해 저장합니다."""
    fake_client = _FakeS3Client()
    store = S3FileStore(bucket="daol-test-bucket", client=fake_client)

    await store.save("scans/3/original-0.jpg", b"orig", content_type="image/jpeg")
    await store.save("scans/3/page-1.png", b"p1")  # content_type 없이 저장해도 같음

    assert fake_client.encryption == {"scans/3/original-0.jpg": "AES256", "scans/3/page-1.png": "AES256"}


async def test_s3_file_store_delete_prefix_raises_when_some_objects_fail() -> None:
    """delete_objects가 일부 실패를 Errors로 돌려주면 성공으로 넘기지 않고 예외를 냅니다."""
    fake_client = _FakeS3Client()
    store = S3FileStore(bucket="daol-test-bucket", client=fake_client)
    await store.save("scans/1/original-0.jpg", b"orig")
    await store.save("scans/1/page-1.jpg", b"p1")
    fake_client.fail_delete_keys = {"scans/1/page-1.jpg"}

    with pytest.raises(RuntimeError, match="AccessDenied"):
        await store.delete_prefix("scans/1")

    assert "scans/1/page-1.jpg" in fake_client.objects


@pytest.mark.parametrize("bad_path", ["../secret.txt", "/etc/passwd", "C:\\secret.txt"])
async def test_s3_file_store_blocks_unsafe_keys(bad_path: str) -> None:
    store = S3FileStore(bucket="daol-test-bucket", client=_FakeS3Client())
    with pytest.raises(ValueError):
        await store.save(bad_path, b"data")


# ---------------------------------------------------------------------------
# get_file_store 팩토리 테스트
# ---------------------------------------------------------------------------
def test_get_file_store_factory(tmp_path) -> None:
    local_cfg = SimpleNamespace(
        FILE_STORE_BACKEND="local",
        LOCAL_UPLOAD_DIR=str(tmp_path),
        AWS_S3_BUCKET="",
        AWS_S3_PREFIX="",
        AWS_REGION="ap-northeast-2",
    )
    assert isinstance(get_file_store(local_cfg), LocalFileStore)

    s3_cfg = SimpleNamespace(
        FILE_STORE_BACKEND="s3",
        LOCAL_UPLOAD_DIR=str(tmp_path),
        AWS_S3_BUCKET="daol-prod",
        AWS_S3_PREFIX="uploads",
        AWS_REGION="ap-northeast-2",
    )
    assert isinstance(get_file_store(s3_cfg), S3FileStore)

    missing_bucket_cfg = SimpleNamespace(
        FILE_STORE_BACKEND="s3",
        LOCAL_UPLOAD_DIR=str(tmp_path),
        AWS_S3_BUCKET="",
        AWS_S3_PREFIX="",
        AWS_REGION="ap-northeast-2",
    )
    with pytest.raises(ValueError):
        get_file_store(missing_bucket_cfg)
