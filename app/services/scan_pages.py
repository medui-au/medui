"""Scans BP keeps one page per row (ADR-207).

Most BP scans are one file holding every page. About 6,000 older ones (mostly 2001–2006, from an
earlier scanning set-up) are kept as one DOCUMENTPAGES row per page, each a single-page image
(BMP, sometimes JPEG). The viewer and the document store used to read only the first row.

``fetch`` reads every page row in page order and, when there is more than one, joins them into
one PDF with Pillow: the viewer shows it as any PDF, OCR reads every page, and the store's page
count and content hash describe the whole document. The PDF is built the same way every time
(fixed dates), so the same pages give the same hash.
"""
from __future__ import annotations

import io
import time
from typing import Callable, Iterable
from zipfile import BadZipFile, ZipFile

from flask import current_app

Raw = tuple[bytes, str, int]          # (content, DocType, Compression), as BP gives a page
_DEFAULT_DPI = 200.0
_FIXED_DATE = time.gmtime(946684800)       # 2000-01-01: the PDF carries no real date


def page_ids(rows: Iterable[dict]) -> list[int]:
    """The document's DOCUMENTPAGEIDs, in the order given (the SQL orders them by PAGENUMBER),
    each once."""
    out: list[int] = []
    for r in rows:
        pid = r.get('DOCUMENTPAGEID')
        if pid and pid not in out:
            out.append(int(pid))
    return out


def fetch(ids: list[int], stored: int, fetch_one: Callable[[int, int], Raw | None]) -> Raw | None:
    """The whole document: one page row as BP gives it; several joined into one PDF. None when
    the first page can't be fetched. A later page that can't be fetched is left out and logged."""
    if not ids:
        return None
    first = fetch_one(ids[0], stored)
    if len(ids) == 1 or first is None:
        return first
    raws = [first]
    for pid in ids[1:]:
        raw = fetch_one(pid, stored)
        if raw is None:
            current_app.logger.warning('scan_pages: page row %s could not be fetched; left out', pid)
            continue
        raws.append(raw)
    return combine(raws)


def combine(raws: list[Raw]) -> Raw | None:
    """Join page rows into one PDF, (pdf, 'PDF', 0). One row is returned as it is. If a page
    can't be joined (not an image Pillow reads, such as a page row that is itself a PDF), the
    first page alone is returned, as before, and it is logged.

    Pillow only: no GPL or AGPL library (medui_os keeps that option open, test_dependency_licences).
    The dates are fixed, so the same pages give the same bytes."""
    if not raws:
        return None
    if len(raws) == 1:
        return raws[0]
    from PIL import Image, ImageSequence
    try:
        pages, dpi = [], None
        for content, doctype, compression in raws:
            with Image.open(io.BytesIO(_unzip(content, doctype, compression))) as img:
                dpi = dpi or img.info.get('dpi')
                for frame in ImageSequence.Iterator(img):     # a TIFF may hold several pages
                    page = frame.copy()
                    pages.append(page if page.mode in ('1', 'L', 'RGB', 'CMYK') else page.convert('RGB'))
        buf = io.BytesIO()
        res = float(dpi[0]) if dpi and dpi[0] else _DEFAULT_DPI
        pages[0].save(buf, 'PDF', save_all=True, append_images=pages[1:], resolution=res,
                      creationDate=_FIXED_DATE, modDate=_FIXED_DATE)
        return buf.getvalue(), 'PDF', 0
    except (OSError, ValueError, SyntaxError) as exc:   # a page Pillow can't read: page 1, as before
        current_app.logger.warning('scan_pages: pages not joined (%s); first page only', type(exc).__name__)
        return raws[0]


def _unzip(data: bytes, doctype: str, compression: int) -> bytes:
    """A page's own bytes: BP zips some (Compression 1, or PK with no DocType)."""
    if compression == 1 or (not doctype and data[:2] == b'PK'):
        try:
            with ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if names:
                    return z.read(names[0])
        except (BadZipFile, NotImplementedError, RuntimeError, EOFError):
            pass
    return data
