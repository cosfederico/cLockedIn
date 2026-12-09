"""How dates and times are shown, in the app and in exported documents (settings display.*).

Storage is always ISO dates and 24 h 'HH:MM'; only the display changes.
"""
import datetime as dt
from dataclasses import dataclass

from clockedin.model import DAY, to_min

# Qt display pattern -> (strftime full, strftime without year)
DATE_FORMATS = {'dd/MM/yyyy': ('%d/%m/%Y', '%d/%m'), 'MM/dd/yyyy': ('%m/%d/%Y', '%m/%d'),
                'yyyy-MM-dd': ('%Y-%m-%d', '%m-%d'), 'dd.MM.yyyy': ('%d.%m.%Y', '%d.%m'),
                'dd-MM-yyyy': ('%d-%m-%Y', '%d-%m')}
TIME_FORMATS = ('24h', '12h')


@dataclass(frozen=True)
class Formats:
    date: str = 'dd/MM/yyyy'
    time: str = '24h'

    def __post_init__(self):
        if self.date not in DATE_FORMATS:
            raise ValueError(f'unknown date format {self.date!r}')
        if self.time not in TIME_FORMATS:
            raise ValueError(f'unknown time format {self.time!r}')

    def d(self, date: dt.date) -> str:
        return date.strftime(DATE_FORMATS[self.date][0])

    def d_short(self, date: dt.date) -> str:
        return date.strftime(DATE_FORMATS[self.date][1])

    def t(self, value: int | str) -> str:
        """Minutes since midnight (may exceed 24 h) or 'HH:MM' -> '18:30' or '6:30 PM'."""
        m = (to_min(value) if isinstance(value, str) else value) % DAY
        h, mm = divmod(m, 60)
        if self.time == '24h':
            return f'{h:02d}:{mm:02d}'
        return f'{h % 12 or 12}:{mm:02d} {"AM" if h < 12 else "PM"}'


def formats(conn) -> Formats:
    from clockedin.db import get_setting
    return Formats(get_setting(conn, 'display.date_format'), get_setting(conn, 'display.time_format'))
