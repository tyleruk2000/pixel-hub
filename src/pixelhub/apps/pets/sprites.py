"""Original half-sprites, reflected down the last column. Each head moves separately."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from PIL import Image, ImageDraw

Species = Literal[
    "cat",
    "corgi",
    "bunny",
    "fox",
    "panda",
    "penguin",
    "owl",
    "frog",
    "axolotl",
    "dragon",
    "sprout",
    "robot",
]
Habitat = Literal["meadow", "lagoon", "starlight"]


# # contour, x marking, + highlight, o fur, s shade, w bib, p blush,
# a accent, E eyes, * catchlight. Each row ends on the spine.
@dataclass(frozen=True)
class Friend:
    name: str
    habitat: Habitat
    palette: str
    face: str
    body: str


PAWS = """
....#sswwww
...#oowwwww
...#oo#wwww
...#ss#swww
....##oo###
......##...
"""

FRIENDS: dict[Species, Friend] = {
    "cat": Friend(
        "Miso",
        "meadow",
        "ffad53 ce563f ffdb7b a54241 78e7d1",
        """
...##......
...#+#.....
..#+oo#####
..#op+ooxox
..#opoooxox
..#+ooooooo
.#oooo*Eooo
.#ooooEEooo
.#wwppEEwww
..#wwwwwwwx
.#swww#ww#w
..##sww##ww
....#######
""",
        """
....#aaaaaa
...#oo#aaa+
...#ooowwwa
...#so#wwww
....##so#ww
......#####
""",
    ),
    "corgi": Friend(
        "Toast",
        "meadow",
        "ef8841 b7513a ffc76c 512d33 ff6a6a",
        """
..###......
.#+oo#.....
.#opo+#....
.#oppo#####
.#sppo+ooow
..#soooowww
..#+oowwoow
..#ooo*Eoow
.#ooooEEwww
.#soppEEw##
.#swwwwwww#
..#wwww##aa
...##wwww#a
.....######
""",
        PAWS,
    ),
    "bunny": Friend(
        "Lumi",
        "starlight",
        "ffe9ef ca98d4 fffeff d56594 fddb69",
        """
....###....
...#+++##..
...#oopo#..
...#oppo#..
...#oppo#..
....#opo###
....#o+o+++
...#+oooooo
..#+ooooooo
..#ooo*Eooo
..#oooEEooo
..#oppEEwoo
..#soowwwwx
...#sooow#w
....#######
""",
        """
.....#saa#a
....#oowwwa
....#so#www
.....##w###
""",
    ),
    "fox": Friend(
        "Ember",
        "meadow",
        "fc6d39 ac3036 ffb544 462035 36ccae",
        """
..##.......
..#x#......
..#xx#.....
..#xoo#####
..#oowo++oo
..#owwooooo
..#oowooows
...#ooo*Eoo
.##ooooEEoo
.#wwsppEEww
..#wwwwww##
.#swwwwww#w
..###wwwwws
.....######
""",
        """
.....#swwww
....#ooswww
....#ooowww
....#xx#sww
....#xx#oss
.....######
""",
    ),
    "panda": Friend(
        "Boba",
        "meadow",
        "fffdf2 b4c4e7 ffffff 41344f fddd77",
        """
...####....
..#xxxx#...
.#xx+xxx###
.#xxxxs++++
..#xx+ooooo
..#s+oooooo
..#oooxxooo
..#ooxx*Eoo
..#oxxxEEoo
..#oppxxxoo
..#soooooo#
...#sooow#w
....#######
""",
        """
....#xxxxxx
...#xxxxxxa
...#xxx#www
...#xxx#www
....###swww
.....#xx###
......##...
""",
    ),
    "penguin": Friend(
        "Pebble",
        "lagoon",
        "4568aa 233162 80bbdc 25305a ffa534",
        """
.........##
........#+x
......####o
....#+++ooo
...#+oooooo
..#+owwwwoo
..#owwwwwwo
..#oww*Ewww
..#owwEEwww
..#owpEEwaa
...#swwwwwa
....#swwwww
""",
        """
...#oowwwww
..#ooowwwww
..#oo#wwwww
..#ss#wwwww
..###swwwww
.....#swwww
....#aaa###
....####...
""",
    ),
    "owl": Friend(
        "Fig",
        "starlight",
        "c58877 8f4863 ffca86 663e55 ffbe3f",
        """
..##.......
..#x##.....
..#o+o#####
..#xo+ooooo
..#+xx++oxo
..#owwxx+oo
.#owwwwwxxo
.#oww*EEwxa
.#owwEEEwaa
.#oowEEEwwa
..#xwppwwwx
...#xxxxxxx
""",
        """
....#oowwww
...#+ooowxw
...#o+o#wwx
...#sox#xww
...#ss#wwxw
....##swwww
.....#aa###
......##...
""",
    ),
    "frog": Friend(
        "Pip",
        "lagoon",
        "85db6a 359c73 cdff84 4bb87b fffe8c",
        """
....####...
...#++++#..
..#+oowwo##
..#oow*Ewoo
..#oowEEwoo
..#oowEEwoo
..#oooowooo
.#oopp#oooo
.#sowww####
..#swwwwwww
...########
""",
        """
.....#oowww
...###oowww
..#+oo#ooww
..#ooo#oo#w
...#ss#ss#w
..#oo#ooo##
...######..
""",
    ),
    "axolotl": Friend(
        "Coral",
        "lagoon",
        "ffadce c862a6 ffe4e4 dc4682 fe4d80",
        """
.##........
.#a#...####
..#a###++++
...#x+ooooo
.###+oooooo
#aa#oo*Eooo
.##xooEEooo
..#oopEEooo
.#a#oooow#w
.##xsoowww#
..#.#######
""",
        """
.....#oswws
....#ooowww
...#oos#www
....###swww
....#oo#www
....#os#sww
.....######
""",
    ),
    "dragon": Friend(
        "Bramble",
        "starlight",
        "64d2b5 42739b acf4b7 277091 ffba56",
        """
....##....#
....#a#..#a
....#aa##aa
.##.#os++oo
.#o#+ooooxo
..#+ooooxoo
..#oooooo+o
.##ooo*Eooo
.#xoooEEooo
..#oppEEwww
..#soowwxww
...#swwwwww
....##w#ww#
......#####
""",
        """
....#oosaaa
...#oooowww
...#oso#aaa
....###owww
....#ooo#aa
....#aww###
.....###...
""",
    ),
    "sprout": Friend(
        "Moss",
        "meadow",
        "c2dc74 55a977 f5fc9b 399479 ffd565",
        """
....####...
....#++o#..
.....#ooo#.
......###x#
.......####
.....#+++++
....#++oooo
...#++ooooo
..#+oowwwww
..#oow*Ewww
..#oowEEwww
..#oswEEwww
...#swppw#w
....#sswww#
.....######
""",
        """
....#xxoxxo
...#o+#oo#o
...#os#wwww
....##sowww
.....#oo###
......##...
""",
    ),
    "robot": Friend(
        "Zip",
        "starlight",
        "82cdfa 4b5bc0 dbfeff 273163 68ffe8",
        """
.........##
.........#a
.........##
..........#
....#######
...#+++++++
..#+ooooooo
..#oo######
.##o#xxxxxx
.#so#x*aaxx
.#so#xaaaxx
.#so#xaaaax
.##o#xppxxa
..#os######
...########
""",
        """
....#o#ssss
...#so#oooa
...#xx#o#aa
....##sssss
.....#oo###
.....###...
""",
    ),
}


def swatches(friend: Friend, *, paper: bool) -> dict[str, str]:
    if paper:
        dark = "#000000"
        return {key: dark if key in "#xsEp" else "#ffffff" for key in "#oxs+wapE*"}
    colours = ("#" + v for v in friend.palette.split())
    return {
        "#": "#1e142e",
        "w": "#fff4d9",
        "p": "#fc7e91",
        "E": "#1e142e",
        "*": "#ffffff",
        **dict(zip("os+xa", colours, strict=True)),
    }


@lru_cache(maxsize=256)
def sprite(species: Species, *, blink: bool, breathe: bool, wag: bool, paper: bool) -> Image.Image:
    """Pose components on the same foot line, leaving space for wings and tail."""
    friend = FRIENDS[species]
    palette = swatches(friend, paper=paper)
    pet = Image.new("RGBA", (31, 23))
    pen = ImageDraw.Draw(pet)
    body = friend.body.strip().splitlines()
    face = friend.face.strip().splitlines()
    top = pet.height - len(body)
    if species in ("fox", "cat", "axolotl"):
        _tail(pen, palette, species, wag=wag)
    elif species == "dragon":
        _wings(pen, palette, wag=wag)
    _stamp(pen, body, top, palette)
    # A nod tucks the bottom of the chin into the bib.
    _stamp(
        pen, face, top - len(face) + int(breathe), palette, blink=blink, robot=species == "robot"
    )
    return pet


def _stamp(
    pen: ImageDraw.ImageDraw,
    rows: list[str],
    top: int,
    palette: dict[str, str],
    *,
    blink: bool = False,
    robot: bool = False,
) -> None:
    eyes = next((i for i, row in enumerate(rows, top) if "*" in row), -9)
    for y, row in enumerate(rows, top):
        for x, key in enumerate(row, 5):
            if key == ".":
                continue
            colour = palette[key]
            if blink and eyes <= y <= eyes + 2:
                if robot and key in "a*":
                    colour = palette["a"] if y == eyes + 1 else palette["x"]
                elif key in "*E":
                    colour = palette["E" if y == eyes + 1 else "w"]
            pen.point(((x, y), (30 - x, y)), colour)


def _tail(
    pen: ImageDraw.ImageDraw, palette: dict[str, str], species: Species, *, wag: bool
) -> None:
    width = 6 if species == "fox" else 4
    start = 9 if species == "fox" else 13
    points = [(19, 20), (24, 20), (27 + int(wag), 17), (26 + 2 * int(wag), start)]
    pen.line(points, palette["#"], width + 2, joint="curve")
    pen.line(points, palette["o"], width, joint="curve")
    tip = points[-1][0]
    pen.rectangle((tip - width // 2, start - 1, tip + width // 2 + 1, start + 2), palette["#"])
    pen.rectangle((tip - width // 2 + 1, start, tip + width // 2, start + 2), palette["w"])
    pen.line((25, 17, 28, 17), palette["s"])


def _wings(pen: ImageDraw.ImageDraw, palette: dict[str, str], *, wag: bool) -> None:
    for direction in (-1, 1):
        edge = 15 + direction * 13
        root = 15 + direction * 5
        top = 11 if wag else 14
        pen.polygon(
            [
                (root, 17),
                (edge, top),
                (edge - direction, 20),
                (edge - 3 * direction, 18),
                (root, 21),
            ],
            palette["s"],
            palette["#"],
        )
        pen.line((root, 18, edge - direction, top + 2, edge - direction, top + 4), palette["a"])
