"""The teammate's money, estimated: player 2's minerals and gas are not in player 1's
observation, but what its probes take from the fields is.

  minerals = 50 (the start) + what the fields near its town halls lost
             - 5 a probe carrying minerals (7 from a rich field: taken, not yet returned)
             - what it spent + the correction
  gas      = what its assimilators lost - 4 a probe carrying gas - what it spent + correction

A teammate map shows player 2's bank itself: two marker units whose life the map script sets
to its minerals + 1 and gas + 1 every game loop (copilot/team_maps.py). `see_bank` takes those;
while it has them, `minerals` and `gas` are the bank as it is, and the estimate below is only
kept for a map without them. The estimate went wrong when the human player spent from player
2's bank (the game pays the player's order from it when their own is short), which the markers
show at once.

`allowance`: what the teammate may spend of the human player's money (teammate.borrow_above;
the map lets it: the game pays its order from its own bank first, the rest from the player's).

A spike checked the estimate against the game: one below a price the game answered
NotEnoughMinerals, at the price Success, at 75, 100 and 400, before and after spending.
Spending is counted when the game takes the money: a unit or research when the order is
accepted (`spend`, `refund` when it comes back refused), a building when it appears (the probe
pays when it places it); `reserve` keeps a building's price aside while its probe walks there.
A NotEnoughMinerals / NotEnoughVespene for a price the estimate covered pulls the estimate down
below that price (`too_high`).

Pure: tests/test_teammate.py.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

START_MINERALS = 50
TRIP_MINERALS = 5
TRIP_RICH = 7
TRIP_GAS = 4


@dataclass
class Bank:
    mined: int = 0  # minerals the fields near its town halls lost
    gassed: int = 0  # gas its assimilators lost
    spent_minerals: int = 0
    spent_gas: int = 0
    fix_minerals: int = 0  # corrections from the game's refusals (negative)
    fix_gas: int = 0
    reserved_minerals: int = 0  # buildings ordered, not placed yet
    reserved_gas: int = 0
    seen_minerals: int | None = None  # the bank markers this step; None: none
    seen_gas: int | None = None
    _fields: dict[int, int] = field(default_factory=dict)  # field tag -> its last contents
    _geysers: dict[int, int] = field(default_factory=dict)  # assimilator tag -> last contents

    def see_fields(self, contents: Mapping[int, int]) -> None:
        """The mineral fields near its town halls this step (tag -> contents; only fields in
        sight). A field seen for the first time counts from then on."""
        self.mined += _drop(self._fields, contents)

    def see_geysers(self, contents: Mapping[int, int]) -> None:
        """Its assimilators this step (tag -> vespene contents)."""
        self.gassed += _drop(self._geysers, contents)

    def see_bank(self, minerals: int | None, gas: int | None) -> None:
        """The bank markers' readings this step (None: the map has none)."""
        self.seen_minerals = minerals
        self.seen_gas = gas

    @property
    def exact(self) -> bool:
        return self.seen_minerals is not None and self.seen_gas is not None

    def minerals(self, carrying: int = 0, carrying_rich: int = 0) -> int:
        """In the bank now (`carrying`: its probes holding minerals), reservations not taken."""
        if self.seen_minerals is not None:
            return self.seen_minerals
        held = TRIP_MINERALS * carrying + TRIP_RICH * carrying_rich
        return START_MINERALS + self.mined - held - self.spent_minerals + self.fix_minerals

    def gas(self, carrying: int = 0) -> int:
        if self.seen_gas is not None:
            return self.seen_gas
        return self.gassed - TRIP_GAS * carrying - self.spent_gas + self.fix_gas

    def spend(self, minerals: int, gas: int) -> None:
        self.spent_minerals += minerals
        self.spent_gas += gas

    def refund(self, minerals: int, gas: int) -> None:
        self.spent_minerals -= minerals
        self.spent_gas -= gas

    def reserve(self, minerals: int, gas: int) -> None:
        self.reserved_minerals += minerals
        self.reserved_gas += gas

    def release(self, minerals: int, gas: int) -> None:
        self.reserved_minerals = max(0, self.reserved_minerals - minerals)
        self.reserved_gas = max(0, self.reserved_gas - gas)

    def too_high(self, resource: str, price: int, estimate: int) -> None:
        """The game refused an order costing `price` for want of `resource` ("minerals" or
        "gas") while the estimate was `estimate`: the bank is below the price, so the
        estimate drops to one trip under it. Nothing with the markers: the bank they show
        is right, and someone else (the human player) spent it."""
        if self.exact:
            return
        trip = TRIP_MINERALS if resource == "minerals" else TRIP_GAS
        cut = max(0, estimate - (price - trip))
        if resource == "minerals":
            self.fix_minerals -= cut
        else:
            self.fix_gas -= cut


def allowance(theirs: int, above: int, exact: bool) -> int:
    """What it may spend of the human player's `theirs`: what is over `above` (0: nothing), and
    only with the markers (an estimate too high would take the player's money unseen)."""
    if above <= 0 or not exact:
        return 0
    return max(0, theirs - above)


def _drop(last: dict[int, int], now: Mapping[int, int]) -> int:
    lost = 0
    for tag, amount in now.items():
        before = last.get(tag)
        if before is not None and amount < before:
            lost += before - amount
        last[tag] = amount
    return lost
