"""Weather from Open-Meteo (https://open-meteo.com): free, no API key, no account.

Two steps, both plain HTTPS requests that return JSON:
1. Geocoding turns a place name ("Leeds", "Paris, Texas") into coordinates.
2. The forecast API turns coordinates into the weather now and for the next 3 days.

Claude never sees a URL or a number it didn't ask for: get_weather() below
returns a few lines of plain text, and Claude writes the answer from those.
Your home town lives in config.json on the PC, never on the 3DS.
"""

import asyncio
import json
import logging
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("weather")

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = 8.0            # seconds per request; Open-Meteo usually answers in well under 1 s
FORECAST_KEEP = 600.0    # reuse a forecast for 10 minutes instead of asking again
MAX_PLACE_CHARS = 80

# World Meteorological Organization weather codes, as Open-Meteo sends them.
WMO_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "heavy showers",
    85: "light snow showers", 86: "snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}

# What to ask Open-Meteo for, and the unit names to write next to the numbers.
UNITS = {
    "metric": {"params": {"temperature_unit": "celsius", "wind_speed_unit": "kmh"},
               "temp": "C", "wind": "km/h"},
    "imperial": {"params": {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph"},
                 "temp": "F", "wind": "mph"},
}


class WeatherError(Exception):
    """A short message for Claude to pass on, e.g. "No place called Xyz"."""


@dataclass
class Place:
    name: str          # "Leeds"
    region: str        # "England" (state, county or province; may be empty)
    country: str       # "United Kingdom"
    country_code: str  # "GB"
    lat: float
    lon: float
    timezone: str      # "Europe/London"

    def label(self) -> str:
        """"Leeds, England, United Kingdom", skipping empty parts."""
        return ", ".join(part for part in (self.name, self.region, self.country) if part)


def fetch_json(url: str) -> dict:
    """Download a URL and parse it as JSON. Runs in a worker thread (see Weather.get)."""
    request = urllib.request.Request(url, headers={"User-Agent": "Clamshell relay"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


def describe(code) -> str:
    return WMO_CODES.get(code, "unknown weather")


class Weather:
    def __init__(self, fetch=fetch_json):
        self.fetch = fetch      # fetch_json, or a fake one in the tests
        self.places = {}        # lowercased name -> Place, so each town is looked up once
        self.forecasts = {}     # (lat, lon, units) -> (time fetched, forecast JSON)

    async def get(self, url: str) -> dict:
        """fetch() blocks while it waits for the network, so run it in a thread:
        the relay keeps answering pings and button taps in the meantime."""
        try:
            return await asyncio.to_thread(self.fetch, url)
        except Exception as e:   # no internet, timeout, bad JSON...
            log.warning("Open-Meteo request failed: %s", e)
            raise WeatherError("Couldn't reach the weather service. Check the PC's internet.")

    async def find_place(self, text: str) -> Place:
        """Turn "Paris, Texas" into a Place. Remembers every answer.

        Open-Meteo understands "town, country or state" itself and lists the
        biggest match first, so we take the first result.
        """
        text = " ".join(str(text).split())[:MAX_PLACE_CHARS]   # tidy the spaces
        key = text.lower()
        if key in self.places:
            return self.places[key]
        if not text.strip(" ,"):
            raise WeatherError("No place name given.")
        query = urllib.parse.urlencode({"name": text, "count": 1, "language": "en", "format": "json"})
        data = await self.get(f"{GEOCODE_URL}?{query}")
        results = data.get("results") or []   # left out altogether when nothing matches
        if not results:
            raise WeatherError(f"No place called {text!r} was found.")
        result = results[0]
        place = Place(name=str(result.get("name", text)), region=str(result.get("admin1", "")),
                      country=str(result.get("country", "")),
                      country_code=str(result.get("country_code", "")).upper(),
                      lat=float(result["latitude"]), lon=float(result["longitude"]),
                      timezone=str(result.get("timezone", "")))
        self.places[key] = place
        return place

    async def forecast(self, place: Place, units: str) -> dict:
        """Weather now plus 3 days for a place. Reused for 10 minutes."""
        key = (place.lat, place.lon, units)
        kept = self.forecasts.get(key)
        if kept and time.monotonic() - kept[0] < FORECAST_KEEP:
            return kept[1]
        params = {
            "latitude": place.lat, "longitude": place.lon, "timezone": "auto", "forecast_days": 3,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                       "weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max",
            **UNITS[units]["params"],
        }
        data = await self.get(f"{FORECAST_URL}?{urllib.parse.urlencode(params)}")
        self.forecasts[key] = (time.monotonic(), data)
        return data

    async def report(self, place_name: str, units: str = "metric") -> str:
        """The text get_weather hands to Claude. Raises WeatherError."""
        units = units if units in UNITS else "metric"
        place = await self.find_place(place_name)
        data = await self.forecast(place, units)
        t, wind = UNITS[units]["temp"], UNITS[units]["wind"]
        try:
            now, days = data["current"], data["daily"]
            lines = [
                f"{place.label()} (local time {now['time'].replace('T', ' ')})",
                f"Now: {now['temperature_2m']} {t}, feels like {now['apparent_temperature']} {t}, "
                f"{describe(now['weather_code'])}, wind {now['wind_speed_10m']} {wind}, "
                f"humidity {now['relative_humidity_2m']}%",
            ]
            for i, name in enumerate(("Today", "Tomorrow", "Day after")[:len(days["time"])]):
                rain = days["precipitation_probability_max"][i]
                lines.append(
                    f"{name} ({days['time'][i]}): {describe(days['weather_code'][i])}, "
                    f"high {days['temperature_2m_max'][i]} {t}, low {days['temperature_2m_min'][i]} {t}"
                    + (f", rain chance {rain}%" if rain is not None else ""))
        except (KeyError, IndexError, TypeError, AttributeError):
            log.warning("unexpected forecast data: %.200s", data)
            raise WeatherError("The weather service sent something unexpected.")
        return "\n".join(lines)

    async def search_location(self, home: str) -> dict | None:
        """Your home town as web search's user_location, so "football tonight"
        finds local results. None if there's no home town or it can't be found."""
        if not home:
            return None
        try:
            place = await self.find_place(home)
        except WeatherError as e:
            log.warning("home town %r: %s", home, e)
            return None
        location = {"type": "approximate", "city": place.name, "region": place.region,
                    "country": place.country_code, "timezone": place.timezone}
        # Leave out the parts Open-Meteo didn't know.
        return {key: value for key, value in location.items() if value}
