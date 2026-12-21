"""Small, replayable population model. A real day is one season of a resident's life."""

# ruff: noqa: PLR2004  # Probabilities and resource thresholds.
from __future__ import annotations

from datetime import date, timedelta
from random import Random

from pydantic import BaseModel, Field

PLACES = ("Cove", "Orchard", "Ridge")
JOBS = ("fisher", "grower", "forester")
NAMES = (
    "Kit",
    "Alba",
    "Finn",
    "Cleo",
    "Esme",
    "Rio",
    "Lark",
    "Bea",
    "Milo",
    "Tess",
    "Sky",
    "Theo",
    "Nia",
    "Eli",
    "Iris",
    "Ari",
    "June",
    "Lin",
    "Wren",
    "Fox",
    "Pip",
    "Ollie",
    "Ruby",
    "Sage",
    "Felix",
    "Ada",
    "Luna",
    "Sam",
    "Max",
    "Cora",
    "Zoe",
    "Jo",
    "Leo",
    "Uma",
    "Ben",
    "Faye",
    "Sid",
    "Mae",
    "Bo",
    "Ray",
    "Eve",
    "Nell",
    "Noah",
    "Lily",
    "Rae",
    "Oak",
    "Ash",
    "Kai",
)
TRAITS = ("curious", "loyal", "restless", "patient")
DREAMS = ("raise a family", "build a house", "explore", "plant a grove")
ADULT, RETIRE, LIFE = 18 * 4, 45 * 4, 74 * 4
MAX_POPULATION = 36
MAX_HOUSES = 8
HISTORY_DAYS = 365 * 5


class Resident(BaseModel):
    uid: int
    name: str
    age: int
    home: int
    trait: str
    ambition: str
    generation: int = 0
    parents: list[int] = Field(default_factory=list)
    partner: int | None = None
    hunger: int = 0
    friend: int | None = None
    memories: list[str] = Field(default_factory=list)

    def remember(self, line: str) -> None:
        self.memories = [*self.memories[-4:], line]

    @property
    def job(self) -> str:
        return JOBS[self.home] if self.age >= ADULT else "apprentice"


class World(BaseModel):
    seed: int
    founded: date
    day: date
    serial: int = 0
    people: list[Resident] = Field(default_factory=list)
    houses: list[int] = Field(default_factory=lambda: [2, 1, 0])
    trees: list[int] = Field(default_factory=lambda: [32, 45, 90])
    food: list[int] = Field(default_factory=lambda: [10, 5, 3])
    timber: int = 4
    fish: int = 80
    rabbits: int = 16
    foxes: int = 3
    birds: int = 14
    chronicle: list[str] = Field(default_factory=list)
    births: int = 0
    deaths: int = 0

    @classmethod
    def found(cls, start: date, seed: int) -> World:
        w = cls(seed=seed, founded=start, day=start)
        rng = Random(seed)  # noqa: S311 - deterministic world
        for site in (0, 0, 0, 0, 1, 1):
            w.arrive(rng, site)
        w.record("Six neighbours founded a fishing village beside the forest.")
        return w

    def arrive(self, rng: Random, home: int, parents: tuple[Resident, ...] = ()) -> Resident:
        names = {p.name for p in self.people}
        self.serial += 1
        p = Resident(
            uid=self.serial,
            name=rng.choice([n for n in NAMES if n not in names]),
            age=0 if parents else rng.randrange(ADULT, ADULT + 40),
            home=home,
            trait=rng.choice(TRAITS),
            ambition=rng.choice(DREAMS),
            generation=max((a.generation for a in parents), default=-1) + 1,
            parents=[a.uid for a in parents],
        )
        p.remember("Born in " + PLACES[home] if parents else "Settled in " + PLACES[home])
        self.people.append(p)
        return p

    def record(self, line: str, *subjects: Resident) -> None:
        self.chronicle.append(f"{self.day.isoformat()} {line}")
        for person in subjects:
            person.remember(line)

    @property
    def population(self) -> tuple[int, int, int]:
        return (
            sum(p.home == 0 for p in self.people),
            sum(p.home == 1 for p in self.people),
            sum(p.home == 2 for p in self.people),
        )

    def ecology(self, rng: Random, season: str) -> None:
        cold = season == "winter"
        self.fish = min(120, self.fish + rng.randint(1, 5) + self.fish // 20)
        self.rabbits += rng.randint(0, 1 if cold else 4)
        if self.rabbits > sum(self.trees) // 6:
            self.rabbits -= 2
        hunt = min(self.rabbits, rng.randint(0, self.foxes))
        self.rabbits = max(2, self.rabbits - hunt)
        if hunt >= self.foxes and self.foxes < 8 and rng.random() < 0.25:
            self.foxes += 1
        elif not hunt and self.foxes > 1 and rng.random() < 0.3:
            self.foxes -= 1
        flock = 2 if cold else 18 if season == "spring" else 10
        if self.birds < flock:
            self.birds += 1
        elif self.birds > flock:
            self.birds -= 1
        for i, n in enumerate(self.population):
            self.trees[i] = min(100, self.trees[i] + (rng.randrange(2) if n else 3))
            if not n and self.houses[i] and self.trees[i] > 65 and rng.random() < 0.16:
                self.houses[i] -= 1
                self.record(f"The forest reclaimed an empty house in {PLACES[i]}.")

    def work(self, rng: Random, p: Resident) -> None:
        i = p.home
        if p.age >= ADULT:
            if i == 0:
                catch = min(self.fish, rng.randint(0, 4) if self.fish > 15 else rng.randrange(2))
                self.fish -= catch
                self.food[i] += catch
            elif i == 1:
                self.food[i] += rng.randint(1, 4)
            else:
                if self.trees[i] > 10:
                    self.trees[i] -= 2
                    self.timber += 1
                self.food[i] += rng.randrange(3)
            if p.ambition == "plant a grove" and self.trees[i] < 80:
                self.trees[i] += 1
        if self.food[i]:
            self.food[i] -= 1
            p.hunger = max(0, p.hunger - 1)
        else:
            p.hunger += 1
        if p.age < ADULT or p.partner:
            return
        restless = p.trait == "restless" or p.ambition == "explore"
        if not p.hunger and rng.random() > (0.045 if restless else 0.006):
            return
        sites = [self.food[0] + self.fish // 5, self.food[1] + 8, self.food[2] + self.trees[2] // 5]
        if not self.timber:
            sites[2] += 10
        j = max(range(3), key=lambda x: sites[x] - self.population[x] * 2 + rng.randrange(9))
        if j != i:
            p.home = j
            p.friend = None
            self.record(f"{p.name} left {PLACES[i]} to work as a {p.job} in {PLACES[j]}.", p)

    def social(self, p: Resident, rng: Random) -> None:
        neighbours = [n for n in self.people if n.home == p.home and n != p]
        if not neighbours or p.age < ADULT:
            return
        if not p.partner:
            possible = [
                n
                for n in neighbours
                if n.age >= ADULT
                and not n.partner
                and n.uid not in p.parents
                and p.uid not in n.parents
                and not set(p.parents).intersection(n.parents)
            ]
            if possible:
                other = rng.choice(possible)
                if p.friend == other.uid and rng.random() < 0.4:
                    p.partner, other.partner = other.uid, p.uid
                    self.record(
                        f"{p.name} and {other.name} became partners in {PLACES[p.home]}.", p, other
                    )
                else:
                    p.friend = other.uid
            return
        partner = next((n for n in neighbours if n.uid == p.partner), None)
        if not partner or partner.uid > p.uid or min(p.age, partner.age) >= RETIRE:
            return
        room = self.houses[p.home] * 4 > self.population[p.home]
        if (
            room
            and self.food[p.home] >= 2
            and len(self.people) < MAX_POPULATION
            and rng.random() < (0.09 if p.ambition == "raise a family" else 0.045)
        ):
            child = self.arrive(rng, p.home, (p, partner))
            self.births += 1
            self.record(
                f"{p.name} and {partner.name} welcomed {child.name} in {PLACES[p.home]}.",
                p,
                partner,
                child,
            )

    def step(self, rng: Random, season: str) -> None:
        self.ecology(rng, season)
        rng.shuffle(self.people)
        for p in self.people.copy():
            p.age += 1
            self.work(rng, p)
            if p.age > LIFE + rng.randrange(60) or p.hunger > 8:
                self.people.remove(p)
                self.deaths += 1
                self.record(f"{PLACES[p.home]} remembered {p.name}, aged {p.age // 4}.")
                for other in self.people:
                    if other.partner == p.uid:
                        other.partner = None
                        other.remember("Lost " + p.name)
                    if other.friend == p.uid:
                        other.friend = None
            else:
                self.social(p, rng)
        for i, n in enumerate(self.population):
            if not n:
                continue
            builder = next(p for p in self.people if p.home == i)
            if n >= 3 * self.houses[i] and self.houses[i] < MAX_HOUSES and self.timber >= 4:
                self.timber -= 4
                self.houses[i] += 1
                self.record(f"{builder.name} helped build a cottage in {PLACES[i]}.", builder)
            self.food[i] = min(25, self.food[i])
        if len(self.people) < MAX_POPULATION and rng.random() < (
            0.3 if len(self.people) < 8 else 0.025
        ):
            newcomer = self.arrive(rng, rng.randrange(3))
            self.record(f"{newcomer.name} arrived in {PLACES[newcomer.home]}.", newcomer)
        if not self.chronicle[-1].startswith(self.day.isoformat()):
            self.record(
                f"{len(self.people)} residents shared {sum(self.houses)} homes. "
                f"The lake held {self.fish} fish."
            )
        self.chronicle = self.chronicle[-HISTORY_DAYS:]

    def advance(self, until: date, *, south: bool = False) -> None:
        while self.day < until:
            self.day += timedelta(days=1)
            rng = Random(self.seed * 1000000 + self.day.toordinal())  # noqa: S311
            self.step(rng, season_at(self.day, south=south))


def season_at(day: date, *, south: bool) -> str:
    return ("winter", "spring", "summer", "autumn")[(day.month // 3 + 2 * int(south)) % 4]
