from collections.abc import Iterable
from datetime import date, timedelta


# How many calendar days after the first possible day the shop's range ends («Ca. 5.2.2027 - 8.2.2027»).
SHOP_RANGE_DAYS = 3
# A longer time is a mistake in the shop's data; it must not keep the tool counting.
MAX_WORKING_DAYS = 520
SATURDAY = 5
# Days from Easter Sunday: Good Friday, Easter Monday, Ascension Day and Whit Monday.
_EASTER_HOLIDAYS = (-2, 1, 39, 50)
# New Year, Labour Day, the national holiday, Christmas and St Stephen's Day.
_FIXED_HOLIDAYS = ((1, 1), (5, 1), (8, 1), (12, 25), (12, 26))


# The official public holidays at the seat of the shop (canton of Zurich), the same nine the shop leaves out of its delivery times. The
# Catholic holidays of other cantons are working days there.
def swiss_holidays(year: int) -> set[date]:
    easter = _easter_sunday(year)
    return {date(year, month, day) for month, day in _FIXED_HOLIDAYS} | {easter + timedelta(days=days) for days in _EASTER_HOLIDAYS}


# The first and the last day the shop names for an order of today: it counts the working days from tomorrow on, without weekends and
# holidays, and ends its range three calendar days later, on a Monday instead of a weekend.
def delivery_window(working_days: int, today: date, holidays: Iterable[date] = ()) -> tuple[date, date]:
    closed = set(holidays) | swiss_holidays(today.year) | swiss_holidays(today.year + 1) | swiss_holidays(today.year + 2)
    day = today + timedelta(days=1)
    counted = 0
    while counted < min(working_days, MAX_WORKING_DAYS):
        day += timedelta(days=1)
        if day.weekday() < SATURDAY and day not in closed:
            counted += 1
    first = _no_weekend(day)
    return first, _no_weekend(first + timedelta(days=SHOP_RANGE_DAYS))


def _no_weekend(day: date) -> date:
    return day + timedelta(days=max(0, 7 - day.weekday())) if day.weekday() >= SATURDAY else day


# The Gregorian computus (Meeus/Jones/Butcher).
def _easter_sunday(year: int) -> date:
    golden = year % 19
    century, rest = divmod(year, 100)
    leap, leap_rest = divmod(century, 4)
    correction = (century - (century + 8) // 25 + 1) // 3
    moon = (19 * golden + century - leap - correction + 15) % 30
    quarter, quarter_rest = divmod(rest, 4)
    weekday = (32 + 2 * leap_rest + 2 * quarter - moon - quarter_rest) % 7
    late = (golden + 11 * moon + 22 * weekday) // 451
    month, day = divmod(moon + weekday - 7 * late + 114, 31)
    return date(year, month, day + 1)
