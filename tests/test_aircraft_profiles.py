"""The aircraft side elevations: catalogue, geometry and the two looks."""

from __future__ import annotations

import itertools

import pytest
from PIL import Image

from pixelhub.apps.aircraft_profiles import BASE, Family, extent, fit_length, profile_for, render
from pixelhub.apps.aircraft_profiles import geometry as g
from pixelhub.providers.adsb import Aircraft

TYPES = (
    "A319",
    "A321",
    "B738",
    "B789",
    "B77W",
    "A359",
    "A388",
    "B748",
    "E175",
    "CRJ9",
    "AT72",
    "DH8D",
    "CL35",
    "GLF5",
    "EC35",
    "C172",
    "PA28",
)


@pytest.mark.parametrize("code", TYPES)
@pytest.mark.parametrize("length", [60, 150, 320, 700])
def test_paper_is_one_bit_at_every_size(code: str, length: int) -> None:
    """Ink or paper, fully opaque or absent: nothing for the MONO1 threshold to decide."""
    p = profile_for(Aircraft(hex="abc123", latitude=0, longitude=0, type_code=code))
    image = render(p, length, (200, 16, 46), paper=True)
    assert set(image.getchannel("A").get_flattened_data()) <= {0, 255}
    flat = Image.new("RGB", image.size, (255, 255, 255))
    flat.paste(image, (0, 0), image)
    assert set(flat.convert("L").get_flattened_data()) <= {0, 255}
    colour = render(p, length, (200, 16, 46), paper=False)
    assert colour.size == image.size
    assert colour.getbbox() is not None


@pytest.mark.parametrize("code", TYPES)
def test_drawing_fills_its_sprite_and_fits_a_box(code: str) -> None:
    p = profile_for(Aircraft(hex="abc123", latitude=0, longitude=0, type_code=code))
    x0, y0, x1, y1 = extent(p)
    assert x0 <= 0.0 < p.length_m <= x1 + 0.2  # tail tip to nose (a rotor may overhang)
    assert y0 < 0 < y1
    length = fit_length(p, 300, 90)
    image = render(p, length, None, paper=False)
    assert image.width <= 300
    assert image.height <= 90
    box = image.getbbox()
    assert box is not None
    assert box[0] <= 4  # nothing is cut off: the drawing sits inside a small margin
    assert box[2] >= image.width - 4


def test_series_share_a_section_across_stretches() -> None:
    def of(code: str) -> g.Frame:
        return g.frame(profile_for(Aircraft(hex="a", latitude=0, longitude=0, type_code=code)))

    assert of("A319").depth == of("A321").depth  # same tube ...
    assert of("A321").length > of("A319").length  # ... on a longer fuselage
    assert of("B77W").depth > of("B738").depth > of("CRJ9").depth
    assert of("B748").hump > 0  # the forward upper deck
    assert of("A388").hump == 0


def test_wing_projects_as_a_swept_blade() -> None:
    """Root low on the body; the tip well aft of the root and above it (sweep, dihedral)."""
    p = profile_for(Aircraft(hex="a", latitude=0, longitude=0, type_code="A320"))
    w, f = g.wing(p), g.frame(p)
    assert 0 < w.root_le[1] < f.bottom
    assert w.tip_le[0] < w.root_le[0] - w.root_chord  # the tip clears the root chord
    assert w.tip_le[1] < w.root_le[1]
    assert g.winglet(p) is not None
    turboprop = profile_for(Aircraft(hex="a", latitude=0, longitude=0, type_code="AT72"))
    high = g.wing(turboprop)
    assert high.root_le[1] <= g.frame(turboprop).top  # on the crown
    assert g.prop_engine(turboprop) is not None
    assert g.winglet(turboprop) is None


def test_engines_sit_where_the_type_carries_them() -> None:
    def pods(code: str) -> list[g.Nacelle]:
        return g.nacelles(profile_for(Aircraft(hex="a", latitude=0, longitude=0, type_code=code)))

    (twin,) = pods("B738")
    p = profile_for(Aircraft(hex="a", latitude=0, longitude=0, type_code="B738"))
    assert twin.x > g.wing(p).le(0.31)[0]  # the intake is ahead of the leading edge
    assert twin.cy > 0  # below the centre line
    inboard, outboard = pods("B748")
    assert outboard.x < inboard.x  # further aft
    assert outboard.cy < inboard.cy  # higher (dihedral)
    assert outboard.r < inboard.r
    (rear,) = pods("CRJ9")
    crj = profile_for(Aircraft(hex="a", latitude=0, longitude=0, type_code="CRJ9"))
    assert rear.x < crj.length_m * 0.4
    assert rear.cy < 0  # on the upper rear fuselage
    assert crj.t_tail
    # widebody engines are larger in diameter but shorter for it
    wide, narrow = pods("B789")[0], pods("A320")[0]
    assert wide.r > narrow.r
    assert wide.n / wide.r < narrow.n / narrow.r


def test_detail_drops_out_with_size() -> None:
    """Small drawings carry less ink than large ones in proportion (no dotted window rows)."""
    p = BASE[Family.WIDEBODY]

    def ink_rows(length: int) -> int:
        image = render(p, length, None, paper=True)
        f = g.frame(p)
        ppm = length / p.length_m
        x0, y0, _, _ = extent(p)
        y = round((-f.depth * 0.11 - y0) * ppm) + 2  # the window row
        lo, hi = round((f.tail + 6 - x0) * ppm), round((f.length * 0.55 - x0) * ppm)
        red = image.getchannel("R")
        row = [red.getpixel((x, y)) == 0 for x in range(lo, hi)]
        return sum(1 for a, b in itertools.pairwise(row) if a != b)

    assert ink_rows(150) <= 4  # a clean line or nothing: no dots
    assert ink_rows(900) > 20  # individual windows


def test_family_defaults_cover_every_family() -> None:
    for family in Family:
        assert BASE[family].family is family
        assert BASE[family].length_m > 0
