"""POST /scans 파일 검사 (명세 6장, 6-3). 테스트 파일은 Pillow로 그때그때 만들고,
암호 PDF만 fixtures/upload/encrypted.pdf(암호 'pw', 2쪽)를 씁니다."""

import io
import zlib
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import ExifTags, Image, ImageCms

from app.core.exceptions import ErrorCode
from app.services import scan_upload as su
from app.services.scan_upload import UploadedFile, UploadError, detect_kind, prepare_pages, read_uploads

ENCRYPTED_PDF = (Path(__file__).parent / "fixtures" / "upload" / "encrypted.pdf").read_bytes()


def image_bytes(fmt: str = "PNG", size=(120, 80)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt)
    return buf.getvalue()


def pdf_bytes(pages: int) -> bytes:
    imgs = [Image.new("RGB", (100, 60), "white") for _ in range(pages)]
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def f(data: bytes, name: str = "x") -> UploadedFile:
    return UploadedFile(name, data)


def error_of(files) -> UploadError:
    with pytest.raises(UploadError) as e:
        prepare_pages(files)
    return e.value


# ---------------------------------------------------------------------------
# 통과
# ---------------------------------------------------------------------------
def test_photo_and_pdf_pages_numbered_in_upload_order():
    # 사진 1장 + 3쪽 PDF + 사진 1장 → 1, 2, 3, 4, 5 (PDF는 그 자리에 펼침)
    pages = prepare_pages([f(image_bytes("JPEG"), "앞.jpg"), f(pdf_bytes(3), "처방.pdf"), f(image_bytes(), "뒤.png")])
    assert [p.page_no for p in pages] == [1, 2, 3, 4, 5]
    assert [p.file_index for p in pages] == [0, 1, 1, 1, 2]
    assert [p.mime_type for p in pages] == ["image/jpeg"] + ["application/pdf"] * 3 + ["image/png"]
    assert [p.image_kind for p in pages] == ["jpg", "png", "png", "png", "png"]
    assert pages[1].original_name == "처방.pdf" and pages[1].file_size_bytes == pages[3].file_size_bytes


def test_photo_reencoded_but_original_size_kept():
    # 사진은 메타데이터를 지우려고 다시 저장하지만(#201), file_size_bytes는 ERD대로 원본 크기
    data = image_bytes("JPEG")
    (page,) = prepare_pages([f(data)])
    assert detect_kind(page.image) == "jpg" and page.image_kind == "jpg"
    assert page.file_size_bytes == len(data)
    with Image.open(io.BytesIO(page.image)) as img:
        assert img.size == (120, 80)


# ---------------------------------------------------------------------------
# 사진 메타데이터 지우기 (#201): 위치(GPS) 등 EXIF가 저장소·CLOVA로 가지 않게
# ---------------------------------------------------------------------------
GPS = {
    ExifTags.GPS.GPSLatitudeRef: "N",
    ExifTags.GPS.GPSLatitude: (37.0, 33.0, 59.0),
    ExifTags.GPS.GPSLongitudeRef: "E",
    ExifTags.GPS.GPSLongitude: (126.0, 58.0, 41.0),
}


def exif_with_gps(orientation: int) -> Image.Exif:
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = orientation
    exif[ExifTags.Base.Make] = "Apple"
    exif[ExifTags.Base.Model] = "iPhone 15"
    exif.get_ifd(ExifTags.IFD.GPSInfo).update(GPS)
    return exif


def photo_with_exif(fmt: str, orientation: int = 6, size=(120, 80), **save_kw) -> bytes:
    """가로 120×80 픽셀에 '오른쪽으로 90° 돌려 보라'(방향 6)와 위치를 붙인 사진. 아이폰 세로 사진과 같은 모양"""
    img = Image.new("RGB", size, "white")
    img.paste((255, 0, 0), (0, 0, 10, 10))  # 왼쪽 위 빨간 점: 돌린 방향 확인용
    buf = io.BytesIO()
    img.save(buf, fmt, exif=exif_with_gps(orientation), **save_kw)
    data = buf.getvalue()
    with Image.open(io.BytesIO(data)) as check:  # 만든 사진에 정말 위치·방향이 들어갔는지
        assert check.getexif()[ExifTags.Base.Orientation] == orientation
        assert check.getexif().get_ifd(ExifTags.IFD.GPSInfo)
    return data


def assert_no_metadata(image: bytes) -> None:
    assert b"Exif" not in image and b"eXIf" not in image  # EXIF 묶음 자체가 없음
    with Image.open(io.BytesIO(image)) as img:
        exif = img.getexif()
        assert len(exif) == 0
        assert not exif.get_ifd(ExifTags.IFD.GPSInfo)
        assert "exif" not in img.info


def is_red(rgb) -> bool:
    return rgb[0] > 200 and rgb[1] < 80


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
@pytest.mark.parametrize(
    "orientation, size, red_at",
    [
        # 방향 정보를 지웠으니 픽셀을 먼저 세워 둬야 함. exif_transpose를 빼면 120×80 그대로라 실패
        (6, (80, 120), (75, 2)),  # 시계 방향 90°(아이폰 세로 사진): 왼쪽 위 빨간 점이 오른쪽 위로
        (3, (120, 80), (115, 75)),  # 180°(사진 앱에서 돌려 편집, #198 _edit_exif3): 오른쪽 아래로
        (8, (80, 120), (2, 115)),  # 반시계 방향 90°(#198 _edit_exif8): 왼쪽 아래로
    ],
)
def test_photo_exif_removed_and_turned_upright(fmt, orientation, size, red_at):
    (page,) = prepare_pages([f(photo_with_exif(fmt, orientation))])
    assert_no_metadata(page.image)
    with Image.open(io.BytesIO(page.image)) as img:
        rgb = img.convert("RGB")
        assert img.size == size
        assert is_red(rgb.getpixel(red_at)) and not is_red(rgb.getpixel((2, 2)))


def test_jpeg_comment_removed():
    # Pillow는 comment=를 안 넘기면 원본 JPEG 주석(COM)을 새 파일에 다시 씀. 주석에도 위치가 들어갈 수 있음
    (page,) = prepare_pages([f(photo_with_exif("JPEG", comment=b"GPS 37.56 126.97"))])
    assert b"GPS 37.56" not in page.image
    with Image.open(io.BytesIO(page.image)) as img:
        assert not img.info.get("comment")


def test_reencode_one_photo_at_a_time(monkeypatch):
    # 업로드는 run_in_threadpool에서 돌아 요청마다 스레드가 다름. 사진 다시 저장은 프로세스 안에서 한 번에 한 장만(#201 리뷰)
    import threading
    import time

    real = su.ImageOps.exif_transpose
    running, peak, lock = 0, 0, threading.Lock()

    def slow_transpose(img, **kw):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return real(img, **kw)

    monkeypatch.setattr(su.ImageOps, "exif_transpose", slow_transpose)
    data = photo_with_exif("JPEG")
    threads = [threading.Thread(target=prepare_pages, args=([f(data)],)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1


def test_photo_without_orientation_keeps_size_and_drops_exif():
    (page,) = prepare_pages([f(photo_with_exif("JPEG", orientation=1))])
    assert_no_metadata(page.image)
    with Image.open(io.BytesIO(page.image)) as img:
        assert img.size == (120, 80)


def test_photo_keeps_color_profile():
    # 아이폰 사진의 색 정보(ICC, Display P3)는 위치가 없으니 남김. 빠지면 확인 화면 사진 색이 바래 보임
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    (page,) = prepare_pages([f(photo_with_exif("JPEG", icc_profile=icc))])
    assert_no_metadata(page.image)
    with Image.open(io.BytesIO(page.image)) as img:
        assert img.info.get("icc_profile") == icc


def test_png_text_chunks_removed():
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("Comment", "촬영 위치 메모")
    img = Image.new("RGB", (30, 20), "white")
    buf = io.BytesIO()
    img.save(buf, "PNG", pnginfo=info)
    (page,) = prepare_pages([f(buf.getvalue())])
    with Image.open(io.BytesIO(page.image)) as out:
        assert "Comment" not in out.info


def test_prepare_pages_does_not_render_pdf(monkeypatch):
    # PDF 그리기는 읽기 작업(워커)에서 함(NFR-002). 업로드는 열기·페이지 수 검사까지만
    monkeypatch.setattr(su, "_render_pdf", lambda pdf, i: pytest.fail("업로드에서 PDF를 그리면 안 됨"))
    pages = prepare_pages([f(image_bytes("JPEG"), "a.jpg"), f(pdf_bytes(3), "b.pdf")])
    assert [p.page_no for p in pages] == [1, 2, 3, 4]
    assert detect_kind(pages[0].image) == "jpg"
    assert [(p.image, p.image_kind, p.file_index) for p in pages[1:]] == [(None, "png", 1)] * 3


# ---------------------------------------------------------------------------
# render_pdf: 워커가 읽기 전에 원본 PDF를 페이지 PNG로 그림 (NFR-002)
# ---------------------------------------------------------------------------
def test_render_pdf_returns_png_per_page():
    pages = su.render_pdf(pdf_bytes(3))
    assert len(pages) == 3 and all(detect_kind(p) == "png" for p in pages)
    with Image.open(io.BytesIO(pages[0])) as img:
        assert img.size == (round(100 * su.PDF_RENDER_SCALE), round(60 * su.PDF_RENDER_SCALE))


def test_render_pdf_broken_is_invalid_file():
    with pytest.raises(UploadError) as e:
        su.render_pdf(b"%PDF-1.4 broken")
    assert e.value.code == ErrorCode.INVALID_FILE


def test_render_pdf_holds_pdfium_lock(monkeypatch):
    # pdfium은 스레드에 안전하지 않아, 업로드 그리기·전자 PDF 글자 읽기(#268)와 같은 잠금 안에서 그림
    from app.services.pdf_text import PDFIUM_LOCK

    real, held = su._render_scale, []

    def spy(page):
        held.append(PDFIUM_LOCK.locked())
        return real(page)

    monkeypatch.setattr(su, "_render_scale", spy)
    su.render_pdf(pdf_bytes(1))
    assert held == [True]


def test_render_pdf_one_file_at_a_time(monkeypatch):
    # 워커가 PDF 여러 건을 동시에 그리면 메모리를 다 쓸 수 있어, 사진 다시 저장처럼 프로세스 안에서 한 번에 한 파일만
    import threading
    import time

    real = su._render_scale
    running, peak, lock = 0, 0, threading.Lock()

    def slow_scale(page):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return real(page)

    monkeypatch.setattr(su, "_render_scale", slow_scale)
    data = pdf_bytes(1)
    threads = [threading.Thread(target=su.render_pdf, args=(data,)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1


def test_exactly_max_pages_is_ok():
    assert len(prepare_pages([f(pdf_bytes(su.MAX_PAGES))])) == su.MAX_PAGES


# ---------------------------------------------------------------------------
# 실패 (6-3)
# ---------------------------------------------------------------------------
def test_one_file_too_large(monkeypatch):
    small = image_bytes(size=(1, 1))
    monkeypatch.setattr(su, "MAX_FILE_BYTES", len(small) + 10)
    e = error_of([f(small), f(b"\xff\xd8\xff" + b"0" * (len(small) + 50))])
    assert e.code == ErrorCode.FILE_TOO_LARGE and e.status_code == 413 and e.file_index == 1


def test_total_too_large(monkeypatch):
    data = image_bytes()
    monkeypatch.setattr(su, "MAX_TOTAL_BYTES", len(data) * 2)  # 하나씩은 괜찮지만 셋을 합치면 넘음
    e = error_of([f(data), f(data), f(data)])
    assert e.code == ErrorCode.FILE_TOO_LARGE and e.file_index is None


@pytest.mark.parametrize("data", [b"GIF89a....", b"hello", b"", b"PK\x03\x04 zip"])
def test_unsupported_type_by_content(data):
    e = error_of([f(data, "이름만.jpg")])  # 확장자가 jpg여도 내용으로 판단
    assert e.code == ErrorCode.UNSUPPORTED_FILE_TYPE and e.status_code == 415


def test_encrypted_pdf():
    e = error_of([f(image_bytes()), f(ENCRYPTED_PDF)])
    assert e.code == ErrorCode.ENCRYPTED_PDF and e.status_code == 422 and e.file_index == 1


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.4 broken",  # 앞부분만 PDF
        image_bytes()[:40],  # 잘린 PNG
        b"\xff\xd8\xff\xe0" + b"\x00" * 30,  # 앞부분만 JPEG
    ],
)
def test_invalid_file(data):
    e = error_of([f(data)])
    assert e.code == ErrorCode.INVALID_FILE and e.status_code == 422


def test_too_many_pages_counted_before_rendering(monkeypatch):
    rendered = []
    monkeypatch.setattr(su, "_render_pdf", lambda pdf, i: rendered.append(i) or [])
    e = error_of([f(image_bytes()), f(pdf_bytes(su.MAX_PAGES))])  # 1 + 10 = 11장
    assert e.code == ErrorCode.TOO_MANY_PAGES and e.file_index is None
    assert rendered == []  # 넘는 걸 알면 PDF를 그리지 않음


def test_error_message_is_screen_text():
    e = error_of([f(ENCRYPTED_PDF)])
    assert e.message == "암호가 걸린 PDF는 읽을 수 없어요. 암호를 푼 파일이나 사진으로 올려 주세요"


# ---------------------------------------------------------------------------
# 위험한 파일 (#86 리뷰): 작은 파일이 열면 엄청 커지는 경우
# ---------------------------------------------------------------------------
def png_with_header_size(width: int, height: int) -> bytes:
    """1×1 PNG의 머리 부분(IHDR)만 큰 크기로 바꾼 파일. 픽셀은 만들지 않아 테스트가 메모리를 쓰지 않음."""
    data = bytearray(image_bytes(size=(1, 1)))
    ihdr = 8 + 8  # PNG 서명 8바이트 + 길이·종류 8바이트 뒤가 IHDR 내용
    data[ihdr : ihdr + 8] = width.to_bytes(4, "big") + height.to_bytes(4, "big")
    data[ihdr + 13 : ihdr + 17] = zlib.crc32(bytes(data[ihdr - 4 : ihdr + 13])).to_bytes(4, "big")
    return bytes(data)


@pytest.mark.parametrize(
    "width, height",
    [
        (20_000, 20_000),  # 4억 픽셀: Pillow가 열기부터 거절(DecompressionBombError)
        (10_000, 10_000),  # 1억 픽셀: Pillow는 경고만 하고 통과시키는 구간
        (7_000, 7_000),  # 4900만 픽셀: 우리 상한(MAX_IMAGE_PIXELS) 초과
    ],
)
def test_decompression_bomb_image_is_invalid(width, height):
    e = error_of([f(png_with_header_size(width, height))])
    assert e.code == ErrorCode.INVALID_FILE and e.file_index == 0


def test_large_but_normal_photo_passes():
    # 휴대폰 사진 정도(4000×3000 = 1200만 픽셀)는 통과. 메타데이터를 지우며 픽셀을 풀어 다시 저장하므로(#201)
    # 진짜 픽셀이 있는 사진으로 확인(흑백이라 메모리 12MB)
    buf = io.BytesIO()
    Image.new("L", (4000, 3000), 255).save(buf, "PNG")
    (page,) = prepare_pages([f(buf.getvalue())])
    with Image.open(io.BytesIO(page.image)) as img:
        assert img.size == (4000, 3000)


def test_photo_with_header_only_is_invalid():
    # 머리 부분만 멀쩡하고 픽셀이 없는 사진: 다시 저장하려고 풀 때 걸러짐
    e = error_of([f(png_with_header_size(400, 300))])
    assert e.code == ErrorCode.INVALID_FILE and e.file_index == 0


def huge_page_pdf(side_pt: float) -> bytes:
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(side_pt, side_pt)
    buf = io.BytesIO()
    pdf.save(buf)
    pdf.close()
    return buf.getvalue()


def test_huge_pdf_page_rendered_within_max_side(monkeypatch):
    monkeypatch.setattr(su, "MAX_RENDER_SIDE", 500)  # 테스트를 가볍게. 실제 값은 4000
    data = huge_page_pdf(200 * 72)  # 200인치 × 200인치, 파일은 수백 바이트
    (page,) = su.render_pdf(data)
    with Image.open(io.BytesIO(page)) as img:
        assert max(img.size) <= 500


def test_normal_pdf_page_keeps_render_scale():
    # A4(595×842pt)는 2배율이면 긴 변 1684로 상한(4000)보다 작아 배율을 줄이지 않음
    (page,) = su.render_pdf(huge_page_pdf(842))
    with Image.open(io.BytesIO(page)) as img:
        assert max(img.size) == round(842 * su.PDF_RENDER_SCALE)


def empty_pdf() -> bytes:
    empty = pdfium.PdfDocument.new()
    buf = io.BytesIO()
    empty.save(buf)
    empty.close()
    return buf.getvalue()


def test_empty_pdf_reports_its_file_index():
    e = error_of([f(image_bytes()), f(empty_pdf())])  # 사진 + 쪽이 없는 PDF
    assert e.code == ErrorCode.INVALID_FILE and e.file_index == 1


def test_broken_pdf_after_encrypted_pdf_is_not_called_encrypted():
    # PDFium이 이전 호출의 '비밀번호 오류' 코드를 그대로 돌려주는 경우가 있어, 순서와 상관없이 맞게 나와야 함
    assert error_of([f(ENCRYPTED_PDF)]).code == ErrorCode.ENCRYPTED_PDF
    assert error_of([f(empty_pdf())]).code == ErrorCode.INVALID_FILE
    assert error_of([f(b"%PDF-1.4 broken")]).code == ErrorCode.INVALID_FILE


# ---------------------------------------------------------------------------
# read_uploads: 한도까지만 읽기
# ---------------------------------------------------------------------------
class FakeUpload:
    def __init__(self, name: str, data: bytes):
        self.filename = name
        self._buf = io.BytesIO(data)
        self.asked: list[int] = []

    async def read(self, size: int = -1) -> bytes:
        self.asked.append(size)
        return self._buf.read(size)


async def test_read_uploads_reads_at_most_limit_plus_one(monkeypatch):
    monkeypatch.setattr(su, "MAX_FILE_BYTES", 10)
    big = FakeUpload("big.jpg", b"x" * 1000)
    with pytest.raises(su.UploadError) as e:
        await read_uploads([big])
    assert e.value.code == ErrorCode.FILE_TOO_LARGE and e.value.file_index == 0
    assert big.asked == [11]  # 전체를 읽지 않고 한도 + 1바이트만


async def test_read_uploads_stops_when_total_exceeded(monkeypatch):
    monkeypatch.setattr(su, "MAX_TOTAL_BYTES", 15)
    first, second, third = FakeUpload("a", b"x" * 10), FakeUpload("b", b"x" * 10), FakeUpload("c", b"x")
    with pytest.raises(su.UploadError) as e:
        await read_uploads([first, second, third])
    assert e.value.code == ErrorCode.FILE_TOO_LARGE and e.value.file_index is None
    assert third.asked == []  # 합계를 넘으면 남은 파일은 읽지 않음


async def test_read_uploads_keeps_names_and_order():
    files = await read_uploads([FakeUpload("앞.jpg", b"1"), FakeUpload("뒤.jpg", b"2")])
    assert [(f.name, f.data) for f in files] == [("앞.jpg", b"1"), ("뒤.jpg", b"2")]
