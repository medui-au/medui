"""An outside source of document text before OCR: not part of this edition.

The upstream application can read text another of the practice's own services already holds. This
edition has no such service, so the source is always off and the reader always OCRs. The functions
are kept so the document store's code is the same in both editions.
"""
from __future__ import annotations

METHOD = 'summariser'


def configured() -> bool:
    return False


def switched_on() -> bool:
    return False


def state(now=None, clock=None) -> str:
    return 'off'


def text_for(source: str, bp_id: int, patient_id: int, clock=None):
    return None


def version_label(found) -> str:
    return ''


def close() -> None:
    return None


def reset_for_tests() -> None:
    return None
