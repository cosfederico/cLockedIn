"""Current position from Windows Location (plan §8.8). Needs the user's Windows location permission; every
failure becomes LocationUnavailable with a message for the user. Coordinates are never stored by the app,
except the office position the user chooses to save."""
import asyncio
import math


class LocationUnavailable(RuntimeError):
    pass


def current_position(timeout_s: float = 20) -> tuple[float, float]:
    """(latitude, longitude). Blocking: call it from a worker thread in the UI."""
    try:
        from winrt.windows.devices.geolocation import GeolocationAccessStatus, Geolocator
    except ImportError:
        raise LocationUnavailable('location is only available on Windows') from None

    async def get():
        if await Geolocator.request_access_async() != GeolocationAccessStatus.ALLOWED:
            raise LocationUnavailable('location access is off: allow it in Windows Settings → Privacy → Location')
        pos = await asyncio.wait_for(Geolocator().get_geoposition_async(), timeout_s)
        p = pos.coordinate.point.position
        return p.latitude, p.longitude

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


def offices(conn) -> list[dict]:
    """The offices with a position: [{'name', 'lat', 'lon'}]."""
    from clockedin.db import get_setting
    return [o for o in get_setting(conn, 'location.offices') or []
            if o.get('lat') is not None and o.get('lon') is not None]


def nearest(lat: float, lon: float, places: list[dict]) -> tuple[str, float] | None:
    """(name, metres) of the closest office, or None without offices."""
    return min(((o.get('name') or '', distance_m(lat, lon, o['lat'], o['lon'])) for o in places),
               key=lambda x: x[1], default=None)
