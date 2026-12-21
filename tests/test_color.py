from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from pixelhub.render.color import AMBER, ColorValue, parse_color, scale, to_hex


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("amber", AMBER),
        (" Amber ", AMBER),
        ("#ff0080", (255, 0, 128)),
        ("00ff10", (0, 255, 16)),
        ([1, 2, 3], (1, 2, 3)),
        ((255, 255, 255), (255, 255, 255)),
    ],
)
def test_parse_color(raw: object, expected: tuple[int, int, int]) -> None:
    assert parse_color(raw) == expected


@pytest.mark.parametrize("raw", ["chartreuse-ish", "#ff00", [1, 2], [1, 2, 300], [True, 0, 0], 7])
def test_parse_color_rejects(raw: object) -> None:
    with pytest.raises(ValueError, match="colour"):
        parse_color(raw)


def test_scale_and_hex() -> None:
    assert scale((200, 100, 0), 0.5) == (100, 50, 0)
    assert scale((200, 100, 0), 2) == (255, 200, 0)
    assert to_hex((255, 176, 0)) == "#ffb000"


class _Model(BaseModel):
    color: ColorValue


def test_color_value_field_round_trip() -> None:
    model = _Model.model_validate({"color": "amber"})
    assert model.color == AMBER
    assert model.model_dump(mode="json") == {"color": "#ffb000"}
    schema = _Model.model_json_schema()["properties"]["color"]
    assert schema["type"] == "string"
    with pytest.raises(ValidationError):
        _Model.model_validate({"color": "nope"})
