"""Scalable text must match the checked-in e-paper and colour images."""

from __future__ import annotations

import logging

import pytest
from PIL import ImageFont, features

from pixelhub.render import typeface


def test_high_resolution_reference_renderer_is_available() -> None:
    assert features.check_feature("raqm"), (
        "High-resolution golden tests require Pillow with RAQM. Install libfribidi0 on "
        "Debian or Ubuntu, then restart Python. See docs/development.md."
    )
    assert typeface.scalable_font(17).layout_engine == ImageFont.Layout.RAQM
    assert typeface.scalable_font(17, "semibold").layout_engine == ImageFont.Layout.RAQM


def test_missing_raqm_falls_back_with_one_actionable_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(features, "check_feature", lambda _name: False)
    typeface._layout_engine.cache_clear()
    typeface.scalable_font.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger=typeface.__name__):
            first = typeface.scalable_font(20)
            second = typeface.scalable_font(15, "semibold")
        assert first.layout_engine == ImageFont.Layout.BASIC
        assert second.layout_engine == ImageFont.Layout.BASIC
        warnings = [message for message in caplog.messages if "RAQM" in message]
        assert len(warnings) == 1
        assert "libfribidi0" in warnings[0]
        assert "Homebrew Python" in warnings[0]
    finally:
        typeface._layout_engine.cache_clear()
        typeface.scalable_font.cache_clear()
