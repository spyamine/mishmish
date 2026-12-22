"""When something is due: a named timezone, active hours, and the next time of a schedule.

Schedules are written in wall-clock time and kept as instants. When the clocks change, a time that is skipped happens as much
later as the clocks moved (02:30 becomes 03:30), and a time that comes twice happens once, the first time.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Zone:
    name: str
    info: ZoneInfo | None  # None: this computer's own rules, when it doesn't say what they are called

    def at(self, moment: float) -> dt.datetime:
        return dt.datetime.fromtimestamp(moment, self.info) if self.info else dt.datetime.fromtimestamp(moment).astimezone()

    def instant(self, wall: dt.datetime) -> float:
        """The moment this zone's clocks show `wall`, which has no zone of its own."""
        return wall.replace(tzinfo=self.info, fold=0).timestamp()

    def text(self, moment: float | None) -> str:
        if moment is None:
            return "never"
        wall = self.at(moment)
        plain = wall.replace(tzinfo=None)
        first, second = (plain.replace(tzinfo=self.info, fold=n) if self.info else plain.replace(fold=n).astimezone() for n in (0, 1))
        twice = first.utcoffset() != second.utcoffset()  # the hour the clocks go through again: say which of the two
        return f"{wall.strftime('%Y-%m-%d %H:%M')} {self.name}" + (f" (UTC{wall.isoformat()[-6:]})" if twice else "")


def zone(name: str) -> Zone:
    try:
        return Zone(name, ZoneInfo(name))
    except (KeyError, ValueError, OSError):  # an unknown name is a KeyError, an odd one like ../x a ValueError
        raise ValueError(f"I don't know the timezone {name[:60]!r}. Write it like Africa/Casablanca or Europe/Paris.") from None


def computer_zone() -> Zone:
    """Looked up each time, since a laptop travels."""
    names = [os.environ.get("TZ", "").lstrip(":")]
    try:
        names.append(os.path.realpath("/etc/localtime").rpartition("zoneinfo/")[2])
        names.append(Path("/etc/timezone").read_text(encoding="utf-8").strip())
    except OSError:
        pass
    for name in names:
        if name and not name.startswith("/"):
            try:
                return zone(name)
            except ValueError:
                continue
    offset = dt.datetime.now().astimezone().strftime("%z")
    return Zone(f"computer time (UTC{offset[:3]}:{offset[3:5]})", None)


def zone_of(ws) -> Zone:
    """The one set for this mishmish, else the computer's."""
    name = str(ws.config["heartbeat"].get("timezone") or "")
    return zone(name) if name else computer_zone()


# ----------------------------------------------------------------------------- active hours
def parse_active_hours(spec: str | None) -> tuple[dt.time, dt.time] | None:
    """"08:00-22:00" -> (08:00, 22:00). Empty/None means always active. Overnight ranges wrap."""
    if not spec or not str(spec).strip():
        return None
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", str(spec))
    if not m:
        raise ValueError(f"active_hours must look like 08:00-22:00, got {spec!r}")
    h1, m1, h2, m2 = map(int, m.groups())
    start, end = dt.time(h1 % 24, m1), dt.time(h2 % 24, m2)
    if start == end:
        raise ValueError("Active hours that start and end at the same time are never active. Use 'all' for all day.")
    return start, end


def in_active_hours(spec: str | None, now: dt.datetime) -> bool:
    window = parse_active_hours(spec)
    if window is None:
        return True
    start, end = window
    t = now.time()
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # overnight, e.g. 22:00-06:00


# ----------------------------------------------------------------------------- schedules
@dataclass(frozen=True)
class Schedule:
    """Every so many minutes within active hours, or at a time of day on some days."""
    zone: Zone
    every: float = 0  # minutes
    hours: str = ""
    at: str = ""  # "09:00"
    days: tuple[str, ...] = DAYS

    @property
    def stamp(self) -> str:
        """Changes when the schedule does."""
        return f"{self.zone.name}|{self.every}|{self.hours}|{self.at}|{','.join(self.days)}"

    @classmethod
    def of(cls, stamp: str) -> Schedule | None:
        """The schedule a stamp was made from, or None if it can't be told, like a computer's zone that has no name."""
        try:
            name, every, hours, at, days = stamp.split("|")
            return cls(zone(name), float(every), hours, at, tuple(days.split(",")))
        except ValueError:
            return None

    def next(self, after: float) -> float:
        """The first time it is due after that moment. The same for whoever works it out."""
        if self.at:
            hour, minute = map(int, self.at.split(":"))
            first = self.zone.at(after).date()
            return next(moment for moment in (
                self.zone.instant(dt.datetime.combine(first + dt.timedelta(days=n), dt.time(hour, minute)))
                for n in range(9) if DAYS[(first + dt.timedelta(days=n)).weekday()] in self.days) if moment > after)
        due = after + self.every * 60
        window = parse_active_hours(self.hours)
        wall = self.zone.at(due)
        if window is None or in_active_hours(self.hours, wall):
            return due
        return next(moment for moment in (
            self.zone.instant(dt.datetime.combine(wall.date() + dt.timedelta(days=n), window[0])) for n in range(3)) if moment > due)

    def passed(self, first: float, now: float) -> tuple[int, float, float, float | None]:
        """(how often it was due from `first`, which was one such time, to `now`; the latest of them; the next one; the one before
        the latest, if there was more than one).
        The same as going through them with `next`, but a day at a time, so it is exact and quick also after months."""
        count, latest, before = 1, first, None
        while True:
            more = self._in_a_row(latest, now)
            if more:
                count, latest, before = count + more, latest + more * self.every * 60, latest + (more - 1) * self.every * 60
            following = self.next(latest)
            if following > now:
                return count, latest, following, before
            count, latest, before = count + 1, following, latest

    def _in_a_row(self, due: float, now: float) -> int:
        """How many more times it surely comes at the plain interval: up to `now`, or the end of the active hours."""
        if self.at:
            return 0
        step, window = self.every * 60, parse_active_hours(self.hours)
        more = int((now - due) // step)
        if window:
            wall = self.zone.at(due)
            end = self.zone.instant(dt.datetime.combine(wall.date(), window[1]))
            if end <= due:
                end = self.zone.instant(dt.datetime.combine(wall.date() + dt.timedelta(days=1), window[1]))
            if not in_active_hours(self.hours, wall) or self.zone.at(end).utcoffset() != wall.utcoffset():
                return 0  # the clocks change before then: one by one
            more = min(more, math.ceil((end - due) / step) - 1)
        return max(0, more)

    def text(self) -> str:
        if self.at:
            when = "every day" if self.days == DAYS else " ".join(self.days)
            return f"{when} at {self.at} {self.zone.name}"
        return f"every {self.every:g} min, {f'{self.hours} {self.zone.name}' if self.hours else 'all day'}"
