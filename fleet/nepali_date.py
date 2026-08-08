"""
Bikram Sambat (Nepali) date support.

Nepali vehicle paperwork - bluebook, tax receipts, insurance, permit, jach pass -
is issued in Bikram Sambat, so the system needs to show and accept BS dates. AD
dates remain the stored source of truth: all expiry arithmetic, sorting and
reminders run on AD, and BS is a faithful presentation of the same day. That
keeps the calendar table out of the correctness path for anything that matters.

Supported span: BS 1901-2199 (AD 1844-04-11 to 2143-04-15).
Cross-verified:  BS 1975-2083 (AD 1918-04-13 to 2027-04-13) - see
``bs_calendar_data`` for how that boundary was established. Dates outside it are
still converted, but ``BSDate.is_verified`` is False so the UI can mark them.

Nothing here raises on bad user input; conversions return None instead.

    >>> from_ad(datetime.date(2015, 4, 25))
    BSDate(2072, 1, 12)
    >>> to_ad(2081, 4, 1)
    datetime.date(2024, 7, 16)
"""
import datetime
import re

from .bs_calendar_data import (
    BS_MONTH_DAYS,
    BS_MONTH_DAYS_PACKED,
    EPOCH_AD_ORDINAL,
    EPOCH_BS_YEAR,
    MAX_BS_YEAR,
    MIN_BS_YEAR,
    VERIFIED_MAX_BS_YEAR,
    VERIFIED_MIN_BS_YEAR,
)

# Everyday Nepali month names, as they appear on vehicle documents.
MONTHS_EN = (
    'Baisakh', 'Jestha', 'Ashar', 'Shrawan', 'Bhadra', 'Asoj',
    'Kartik', 'Mangsir', 'Poush', 'Magh', 'Falgun', 'Chait',
)
MONTHS_NP = (
    'बैशाख', 'जेठ', 'असार', 'साउन', 'भदौ', 'असोज',
    'कार्तिक', 'मंसिर', 'पुष', 'माघ', 'फागुन', 'चैत',
)
WEEKDAYS_EN = ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday',
               'Saturday')
WEEKDAYS_NP = ('आइतबार', 'सोमबार', 'मंगलबार', 'बुधबार', 'बिहिबार', 'शुक्रबार',
               'शनिबार')
DEVANAGARI_DIGITS = '०१२३४५६७८९'

# --- derived lookup tables, built once at import --------------------------
_YEAR_START_ORDINAL = {}
_ordinal = EPOCH_AD_ORDINAL
for _year in range(MIN_BS_YEAR, MAX_BS_YEAR + 1):
    _YEAR_START_ORDINAL[_year] = _ordinal
    _ordinal += sum(BS_MONTH_DAYS[_year])

MIN_AD_ORDINAL = EPOCH_AD_ORDINAL
MAX_AD_ORDINAL = _ordinal - 1
MIN_AD_DATE = datetime.date.fromordinal(MIN_AD_ORDINAL)
MAX_AD_DATE = datetime.date.fromordinal(MAX_AD_ORDINAL)


def to_devanagari(text):
    """'2083-04-23' -> '२०८३-०४-२३'"""
    return ''.join(DEVANAGARI_DIGITS[int(ch)] if ch.isdigit() else ch
                   for ch in str(text))


def days_in_month(year, month):
    """Number of days in a BS month, or None if outside the table."""
    if year not in BS_MONTH_DAYS or not 1 <= month <= 12:
        return None
    return BS_MONTH_DAYS[year][month - 1]


def days_in_year(year):
    return sum(BS_MONTH_DAYS[year]) if year in BS_MONTH_DAYS else None


def is_valid(year, month, day):
    limit = days_in_month(year, month)
    return bool(limit and 1 <= day <= limit)


class BSDate:
    """One Bikram Sambat calendar date."""

    __slots__ = ('year', 'month', 'day')

    def __init__(self, year, month, day):
        if not is_valid(year, month, day):
            raise ValueError(f'Not a Bikram Sambat date: {year}-{month}-{day}')
        self.year, self.month, self.day = year, month, day

    # -- basics ------------------------------------------------------------
    def __repr__(self):
        return f'BSDate({self.year}, {self.month}, {self.day})'

    def __str__(self):
        return f'{self.year:04d}-{self.month:02d}-{self.day:02d}'

    def __eq__(self, other):
        return isinstance(other, BSDate) and self.tuple == other.tuple

    def __lt__(self, other):
        return self.tuple < other.tuple

    def __hash__(self):
        return hash(self.tuple)

    @property
    def tuple(self):
        return (self.year, self.month, self.day)

    # -- conversion --------------------------------------------------------
    def to_ad(self):
        offset = sum(BS_MONTH_DAYS[self.year][:self.month - 1]) + self.day - 1
        return datetime.date.fromordinal(_YEAR_START_ORDINAL[self.year] + offset)

    @classmethod
    def from_ad(cls, value):
        if isinstance(value, datetime.datetime):
            value = value.date()
        ordinal = value.toordinal()
        if not MIN_AD_ORDINAL <= ordinal <= MAX_AD_ORDINAL:
            raise ValueError(f'{value} is outside the supported range '
                             f'({MIN_AD_DATE} to {MAX_AD_DATE})')
        # locate the BS year, then walk its months
        year = EPOCH_BS_YEAR + (ordinal - EPOCH_AD_ORDINAL) * 4 // 1461  # ~365.25
        year = max(MIN_BS_YEAR, min(year, MAX_BS_YEAR))
        while year < MAX_BS_YEAR and _YEAR_START_ORDINAL[year + 1] <= ordinal:
            year += 1
        while year > MIN_BS_YEAR and _YEAR_START_ORDINAL[year] > ordinal:
            year -= 1
        remaining = ordinal - _YEAR_START_ORDINAL[year]
        for index, length in enumerate(BS_MONTH_DAYS[year]):
            if remaining < length:
                return cls(year, index + 1, remaining + 1)
            remaining -= length
        raise ValueError(f'Could not place {value} in the calendar table')

    # -- descriptive -------------------------------------------------------
    @property
    def is_verified(self):
        """False for years the almanac has not actually fixed yet."""
        return VERIFIED_MIN_BS_YEAR <= self.year <= VERIFIED_MAX_BS_YEAR

    @property
    def month_name(self):
        return MONTHS_EN[self.month - 1]

    @property
    def month_name_np(self):
        return MONTHS_NP[self.month - 1]

    @property
    def weekday_name(self):
        return WEEKDAYS_EN[(self.to_ad().weekday() + 1) % 7]

    @property
    def weekday_name_np(self):
        return WEEKDAYS_NP[(self.to_ad().weekday() + 1) % 7]

    def format(self, style='numeric'):
        """numeric 2083-04-23 | long 23 Shrawan 2083 | short 23 Shrawan
        | np २३ साउन २०८३ | full Friday, 23 Shrawan 2083 B.S."""
        if style == 'long':
            return f'{self.day} {self.month_name} {self.year}'
        if style == 'short':
            return f'{self.day} {self.month_name}'
        if style == 'np':
            return to_devanagari(f'{self.day} {self.month_name_np} {self.year}')
        if style == 'devanagari':
            return to_devanagari(str(self))
        if style == 'full':
            return (f'{self.weekday_name}, {self.day} {self.month_name} '
                    f'{self.year} B.S.')
        return str(self)


# --------------------------------------------------------------------------
# Forgiving module-level helpers - these return None instead of raising, which
# is what the web layer wants when a user types something odd.
# --------------------------------------------------------------------------
def from_ad(value):
    """AD date -> BSDate, or None if unconvertible."""
    if not value:
        return None
    try:
        return BSDate.from_ad(value)
    except (ValueError, AttributeError, OverflowError):
        return None


def to_ad(year, month, day):
    """BS parts -> AD date, or None if the BS date does not exist."""
    try:
        return BSDate(int(year), int(month), int(day)).to_ad()
    except (ValueError, TypeError, KeyError):
        return None


def today():
    """Today's date in BS, using the project timezone."""
    try:
        from django.utils import timezone
        return from_ad(timezone.localdate())
    except Exception:
        return from_ad(datetime.date.today())


_SPLIT = re.compile(r'[^\d]+')


def parse(text):
    """Read a typed BS date. Accepts 2083-04-23, 2083/4/23, 2083.4.23,
    and Devanagari digits. Returns a BSDate or None."""
    if text is None:
        return None
    if isinstance(text, BSDate):
        return text
    raw = str(text).strip()
    if not raw:
        return None
    for index, digit in enumerate(DEVANAGARI_DIGITS):
        raw = raw.replace(digit, str(index))
    parts = [p for p in _SPLIT.split(raw) if p]
    if len(parts) != 3:
        return None
    try:
        year, month, day = (int(p) for p in parts)
    except ValueError:
        return None
    if year < 100:                      # '83-04-23' -> 2083
        year += 2000
    if not is_valid(year, month, day):
        return None
    return BSDate(year, month, day)


def bs_string(value):
    """AD date -> '2083-04-23', or '' when there is nothing to show."""
    converted = from_ad(value)
    return str(converted) if converted else ''


def ad_from_bs_string(text):
    """'2083-04-23' -> AD date, or None."""
    parsed = parse(text)
    return parsed.to_ad() if parsed else None


def describe(value, style='long'):
    """AD date -> '23 Shrawan 2083', or '' if unconvertible."""
    converted = from_ad(value)
    return converted.format(style) if converted else ''


def browser_payload():
    """Everything the page needs to convert dates client-side."""
    return {
        'packed': BS_MONTH_DAYS_PACKED,
        'min_year': MIN_BS_YEAR,
        'max_year': MAX_BS_YEAR,
        'verified_min': VERIFIED_MIN_BS_YEAR,
        'verified_max': VERIFIED_MAX_BS_YEAR,
        'epoch_ad': MIN_AD_DATE.isoformat(),
        'min_ad': MIN_AD_DATE.isoformat(),
        'max_ad': MAX_AD_DATE.isoformat(),
        'months_en': list(MONTHS_EN),
        'months_np': list(MONTHS_NP),
        'weekdays_en': list(WEEKDAYS_EN),
        'weekdays_np': list(WEEKDAYS_NP),
    }
