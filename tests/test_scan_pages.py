"""Scans BP keeps one page per row, joined into one PDF (ADR-207). Invented images only."""
import io
import zipfile

import pytest
from flask import Flask

from app.services import scan_pages


@pytest.fixture(autouse=True)
def _app():
    with Flask(__name__).app_context():
        yield


def _bmp(shade: int = 0, size=(85, 117), dpi=(100, 100)) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new('1', size, 1)
    ImageDraw.Draw(img).rectangle([10, 10, 40 + shade, 30], fill=0)   # a different mark per page
    buf = io.BytesIO()
    img.save(buf, 'BMP', dpi=dpi)
    return buf.getvalue()


def _zipped(data: bytes, name='page.bmp') -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr(name, data)
    return buf.getvalue()


def _pdf_pages(data: bytes) -> int:
    import re
    return len(re.findall(rb'/Type\s*/Page\b', data))


def test_page_ids_keep_order_and_each_once():
    rows = [{'DOCUMENTPAGEID': 31}, {'DOCUMENTPAGEID': 32}, {'DOCUMENTPAGEID': 31}, {'DOCUMENTPAGEID': None}]
    assert scan_pages.page_ids(rows) == [31, 32]


def test_one_page_row_is_returned_as_it_is():
    raw = (_bmp(), 'BMP', 0)
    assert scan_pages.combine([raw]) is raw


def test_page_rows_become_one_pdf_with_every_page():
    raws = [(_bmp(0), 'BMP', 0), (_zipped(_bmp(5)), 'BMP', 1), (_bmp(10), 'BMP', 0)]
    pdf, doctype, compression = scan_pages.combine(raws)
    assert pdf[:4] == b'%PDF' and doctype == 'PDF' and compression == 0
    assert _pdf_pages(pdf) == 3


def test_the_same_pages_give_the_same_pdf():
    raws = [(_bmp(0), 'BMP', 0), (_bmp(5), 'BMP', 0)]
    assert scan_pages.combine(raws)[0] == scan_pages.combine(raws)[0]


def test_a_page_row_that_is_a_pdf_leaves_page_one_as_before():
    # Not seen in BP (page rows are images); Pillow can't read a PDF, so nothing is joined.
    first = (_bmp(0), 'BMP', 0)
    one = scan_pages.combine([(_bmp(0), 'BMP', 0), (_bmp(5), 'BMP', 0)])[0]
    assert scan_pages.combine([first, (one, 'PDF', 0)]) is first


def test_a_tiff_page_row_with_two_frames_gives_two_pages():
    from PIL import Image
    frames = [Image.new('1', (85, 117), 1), Image.new('1', (85, 117), 0)]
    buf = io.BytesIO()
    frames[0].save(buf, 'TIFF', save_all=True, append_images=frames[1:])
    pdf = scan_pages.combine([(_bmp(0), 'BMP', 0), (buf.getvalue(), 'TIFF', 0)])[0]
    assert _pdf_pages(pdf) == 3


def test_a_page_that_cant_be_read_leaves_page_one_as_before():
    first = (_bmp(), 'BMP', 0)
    assert scan_pages.combine([first, (b'not an image', 'BMP', 0)]) is first


def test_fetch_reads_every_page_row_in_order():
    pages = {31: (_bmp(0), 'BMP', 0), 32: (_bmp(5), 'BMP', 0)}
    asked = []

    def one(pid, stored):
        asked.append((pid, stored))
        return pages.get(pid)
    pdf = scan_pages.fetch([31, 32], 3, one)[0]
    assert asked == [(31, 3), (32, 3)] and _pdf_pages(pdf) == 2


def test_fetch_leaves_out_a_missing_later_page_and_gives_none_without_the_first():
    pages = {31: (_bmp(0), 'BMP', 0), 33: (_bmp(5), 'BMP', 0)}
    assert _pdf_pages(scan_pages.fetch([31, 32, 33], 3, lambda p, s: pages.get(p))[0]) == 2
    assert scan_pages.fetch([30, 31], 3, lambda p, s: pages.get(p)) is None
    assert scan_pages.fetch([], 3, lambda p, s: pages.get(p)) is None


def test_the_viewer_gets_every_page_of_the_scan(monkeypatch):
    from app.services.viewer_service import ViewerService
    pages = {31: (_bmp(0), 'BMP', 0), 32: (_bmp(5), 'BMP', 0)}
    monkeypatch.setattr(ViewerService, 'get_scan_binary', staticmethod(lambda pid, stored: pages.get(pid)))
    whole = ViewerService.get_scan_document({'STORED': 3, 'DOCUMENTPAGEID': 31, 'page_ids': [31, 32]})
    assert whole[1] == 'PDF' and _pdf_pages(whole[0]) == 2
    one = ViewerService.get_scan_document({'STORED': 3, 'DOCUMENTPAGEID': 31})     # one page row
    assert one == pages[31]
    assert ViewerService.get_scan_document({'STORED': 0, 'DOCUMENTPAGEID': 31}) is None
