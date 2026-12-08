import re
from django.conf import settings
from django.core.cache import cache
import requests

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

DEFAULT_LAT = getattr(settings, "WEATHER_LATITUDE", 18.9235)
DEFAULT_LON = getattr(settings, "WEATHER_LONGITUDE", 102.4474)
DEFAULT_LOCATION = getattr(settings, "WEATHER_LOCATION_NAME", "Vang Vieng, Laos")
DEFAULT_TIMEZONE = getattr(settings, "WEATHER_TIMEZONE", "Asia/Bangkok")
CACHE_TTL_SECONDS = getattr(settings, "WEATHER_CACHE_TTL", 600)  # 10 minutes

WMO_CONDITIONS = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

WEATHER_QUERY_RE = re.compile(
    r"\b(weather|forecast|temperature|temp|rain|raining|rainy|humidity|humid|"
    r"wind|windy|sunny|cloudy|storm|hot|cold|kayak|tubing|balloon|outdoor)\b",
    re.IGNORECASE,
)


def is_weather_question(message: str) -> bool:
    """Return True when a chat message asks about weather or outdoor conditions."""
    return bool(WEATHER_QUERY_RE.search(message or ""))


def fetch_open_meteo_summary(
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
    location_name: str = DEFAULT_LOCATION,
    timezone: str = DEFAULT_TIMEZONE,
    force_refresh: bool = False,
) -> str:
    """Query Open-Meteo /v1/forecast and return a formatted weather summary."""
    cache_key = f"open_meteo_weather:{lat}:{lon}:{timezone}"
    if not force_refresh:
        cached = cache.get(cache_key)
        if cached:
            return cached

    params = {
        "latitude": lat,
        "longitude": lon,
        "current": (
            "temperature_2m,apparent_temperature,relative_humidity_2m,"
            "precipitation,weather_code,wind_speed_10m"
        ),
        "daily": (
            "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code"
        ),
        "timezone": timezone,
        "forecast_days": 2,
    }

    try:
        response = requests.get(OPEN_METEO_FORECAST_URL, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        current = data.get("current") or {}
        daily = data.get("daily") or {}

        cur_code = current.get("weather_code")
        cur_label = WMO_CONDITIONS.get(cur_code, f"WMO code {cur_code}")

        today_max = (daily.get("temperature_2m_max") or [None])[0]
        today_min = (daily.get("temperature_2m_min") or [None])[0]
        today_precip = (daily.get("precipitation_sum") or [None])[0]
        tmrw_max = (daily.get("temperature_2m_max") or [None, None])[1]
        tmrw_min = (daily.get("temperature_2m_min") or [None, None])[1]
        tmrw_precip = (daily.get("precipitation_sum") or [None, None])[1]

        summary = (
            f"Live Weather for {location_name} (Open-Meteo, {timezone}):\n"
            f"- Current: {cur_label}, {current.get('temperature_2m')}°C "
            f"(feels like {current.get('apparent_temperature')}°C), "
            f"humidity {current.get('relative_humidity_2m')}%, "
            f"wind {current.get('wind_speed_10m')} km/h, "
            f"precipitation {current.get('precipitation')} mm\n"
            f"- Today: {today_min}°C to {today_max}°C, total precipitation {today_precip} mm\n"
            f"- Tomorrow: {tmrw_min}°C to {tmrw_max}°C, total precipitation {tmrw_precip} mm"
        )
        cache.set(cache_key, summary, CACHE_TTL_SECONDS)
        return summary
    except Exception as exc:
        print(f"⚠️ Open-Meteo backend fetch failed: {exc}")
        return ""