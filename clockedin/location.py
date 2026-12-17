"""Current position from Windows Location (plan §8.8). Needs the user's Windows location permission; every
failure becomes LocationUnavailable with a message for the user. Coordinates are never stored by the app,
except the office position the user chooses to save."""
import asyncio
import datetime as dt
import math
from typing import NamedTuple


class LocationUnavailable(RuntimeError):
    pass


class Fix(NamedTuple):
    lat: float
    lon: float
    accuracy: float  # metres: the true position is within this distance (Windows' estimate)


def current_position(timeout_s: float = 20, cancel=None) -> Fix:
    """A fresh position (at most 30 s old: never last night's). Blocking: call it from a worker thread in the UI;
    setting `cancel` (a threading.Event) stops the wait within 0.1 s (LocationUnavailable). A position known only
    from the internet connection (no Wi-Fi or GPS; a VPN moves it to another city) is refused as too imprecise."""
    try:
        from winrt.windows.devices.geolocation import GeolocationAccessStatus, Geolocator, PositionSource
    except ImportError:
        raise LocationUnavailable('location is only available on Windows') from None

    async def get():
        if await Geolocator.request_access_async() != GeolocationAccessStatus.ALLOWED:
            raise LocationUnavailable('location access is off: allow it in Windows Settings → Privacy → Location')
        op = asyncio.ensure_future(Geolocator().get_geoposition_async(
            dt.timedelta(seconds=30), dt.timedelta(seconds=timeout_s)))
        give_up = asyncio.get_running_loop().time() + timeout_s + 5
        while not op.done():
            if cancel is not None and cancel.is_set():
                op.cancel()
                raise LocationUnavailable('cancelled')
            if asyncio.get_running_loop().time() > give_up:
                op.cancel()
                raise TimeoutError
            await asyncio.wait({op}, timeout=0.1)
        c = op.result().coordinate
        if c.position_source in (PositionSource.IP_ADDRESS, PositionSource.OBFUSCATED):
            raise LocationUnavailable('only an approximate position is available (from the internet connection, '
                                      'e.g. with a VPN): turn on Wi-Fi')
        return Fix(c.point.position.latitude, c.point.position.longitude, c.accuracy)

    try:
        return asyncio.run(get())
    except LocationUnavailable:
        raise
    except (asyncio.TimeoutError, TimeoutError):
        raise LocationUnavailable('no position found (timeout)') from None
    except Exception as e:  # WinRT errors (service off, no sensor...)
        raise LocationUnavailable(f'location unavailable: {e}') from None


def distance_m(lat: float, lon: float, lat0: float, lon0: float) -> float:
    """Haversine distance in metres."""
    r = 6_371_000
    p1, p2 = math.radians(lat0), math.radians(lat)
    dp, dl = p2 - p1, math.radians(lon - lon0)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def offices(conn, key: str = 'location.offices') -> list[dict]:
    """The offices (or, with key 'location.homes', the homes) with a position: [{'name', 'lat', 'lon'}]."""
    from clockedin.db import get_setting
    return [o for o in get_setting(conn, key) or [] if o.get('lat') is not None and o.get('lon') is not None]


def nearest(lat: float, lon: float, places: list[dict]) -> tuple[str, float] | None:
    """(name, metres) of the closest office, or None without offices."""
    return min(((o.get('name') or '', distance_m(lat, lon, o['lat'], o['lon'])) for o in places),
               key=lambda x: x[1], default=None)


def verdict(distance: float, accuracy: float, radius: float) -> bool | None:
    """At an office (True), away (False), or can't tell (None): near needs the whole uncertainty inside the radius,
    away needs it all outside."""
    if distance <= radius and accuracy <= radius:
        return True
    if distance - accuracy > radius:
        return False
    return None
