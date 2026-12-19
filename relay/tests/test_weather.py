"""Unit tests for weather.py, with a fake download function (no network)."""

import unittest

from clamshell_relay.weather import Weather, WeatherError

LEEDS = {"name": "Leeds", "admin1": "England", "country": "United Kingdom",
         "country_code": "GB", "latitude": 53.8, "longitude": -1.55, "timezone": "Europe/London"}
PARIS_FR = {"name": "Paris", "admin1": "Ile-de-France", "country": "France",
            "country_code": "FR", "latitude": 48.85, "longitude": 2.35, "timezone": "Europe/Paris"}
PARIS_TX = {"name": "Paris", "admin1": "Texas", "country": "United States",
            "country_code": "US", "latitude": 33.66, "longitude": -95.56, "timezone": "America/Chicago"}

FORECAST = {
    "current": {"time": "2026-12-19T17:15", "temperature_2m": 5.2, "apparent_temperature": 1.9,
                "relative_humidity_2m": 87, "weather_code": 61, "wind_speed_10m": 19.4},
    "daily": {"time": ["2026-12-19", "2026-12-20", "2026-12-21"],
              "weather_code": [61, 3, 0], "temperature_2m_max": [6.1, 7.0, 4.4],
              "temperature_2m_min": [2.0, 3.1, -1.2],
              "precipitation_probability_max": [80, 20, None]},
}


class FakeFetch:
    """Stands in for fetch_json: answers from the tables above and counts the requests."""

    def __init__(self, fail=False):
        self.urls = []
        self.fail = fail

    def __call__(self, url):
        self.urls.append(url)
        if self.fail:
            raise OSError("no internet")
        if "geocoding" in url:
            if "name=Leeds" in url:
                return {"results": [LEEDS]}
            if "name=Paris%2C+Texas" in url:   # the comma and space, as they go in a URL
                return {"results": [PARIS_TX]}
            if "name=Paris" in url:
                return {"results": [PARIS_FR]}
            return {}   # Open-Meteo leaves "results" out when nothing matches
        return FORECAST


class WeatherTests(unittest.IsolatedAsyncioTestCase):
    async def test_report_has_now_and_three_days(self):
        weather = Weather(FakeFetch())
        text = await weather.report("Leeds")
        self.assertEqual(text.splitlines(), [
            "Leeds, England, United Kingdom (local time 2026-12-19 17:15)",
            "Now: 5.2 C, feels like 1.9 C, light rain, wind 19.4 km/h, humidity 87%",
            "Today (2026-12-19): light rain, high 6.1 C, low 2.0 C, rain chance 80%",
            "Tomorrow (2026-12-20): overcast, high 7.0 C, low 3.1 C, rain chance 20%",
            "Day after (2026-12-21): clear sky, high 4.4 C, low -1.2 C",
        ])

    async def test_imperial_asks_for_fahrenheit(self):
        fetch = FakeFetch()
        text = await Weather(fetch).report("Leeds", "imperial")
        self.assertIn("temperature_unit=fahrenheit", fetch.urls[-1])
        self.assertIn("wind 19.4 mph", text)

    async def test_places_and_forecasts_are_remembered(self):
        fetch = FakeFetch()
        weather = Weather(fetch)
        await weather.report("Leeds")
        await weather.report("leeds")
        self.assertEqual(len(fetch.urls), 2)   # one lookup, one forecast

    async def test_state_or_country_after_a_comma(self):
        weather = Weather(FakeFetch())
        self.assertEqual((await weather.find_place("Paris")).country, "France")
        self.assertEqual((await weather.find_place("Paris,  Texas")).region, "Texas")

    async def test_empty_name(self):
        with self.assertRaises(WeatherError):
            await Weather(FakeFetch()).find_place(" , ")

    async def test_unknown_place(self):
        with self.assertRaisesRegex(WeatherError, "No place called 'Atlantis'"):
            await Weather(FakeFetch()).report("Atlantis")

    async def test_no_internet(self):
        with self.assertRaisesRegex(WeatherError, "Couldn't reach"):
            await Weather(FakeFetch(fail=True)).report("Leeds")

    async def test_search_location_from_home_town(self):
        weather = Weather(FakeFetch())
        self.assertEqual(await weather.search_location("Leeds"), {
            "type": "approximate", "city": "Leeds", "region": "England", "country": "GB",
            "timezone": "Europe/London"})
        self.assertIsNone(await weather.search_location(""))
        self.assertIsNone(await weather.search_location("Atlantis"))


if __name__ == "__main__":
    unittest.main()
