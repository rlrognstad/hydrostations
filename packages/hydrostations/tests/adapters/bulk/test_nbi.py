import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.nbi import NbiAdapter

_PAGE_URL = "https://nilebasin.org/hydromet/map"


def _marker(
    regional_id="BUR_001_Hyd",
    name="Ruvubu River at Muyinga",
    country="Burundi",
    lat="-2.9879",
    lon="30.4645",
    station_type="River Stage",
    sensor_type="Radar Sensor (RLS)",
    sub_basin="Lake Victoria - Kagera",
    water_body="Ruvubu River",
):
    return {
        "name": name,
        "country": country,
        "latitude": lat,
        "longitude": lon,
        "regional_id": regional_id,
        "sensor_type": sensor_type,
        "station_type": station_type,
        "sub_basin": sub_basin,
        "url": "https://dsweb.datasight.cloud/NBI/login.aspx?ReturnUrl=x&SI=1",
        "water_body": water_body,
        "significance": "Test station",
    }


def _page(*markers) -> str:
    import json

    return f"<html><script>var markers = {json.dumps(list(markers))};</script></html>"


def test_fetch_stations_parses_embedded_markers(mocked_api: respx.MockRouter, register_entries):
    mocked_api.get(_PAGE_URL).mock(return_value=httpx.Response(200, text=_page(_marker())))

    frame = NbiAdapter(register_entries["nbi"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "nbi"
    assert row["source_id"] == "BUR_001_Hyd"
    assert row["canonical_id"] == "nbi:BUR_001_Hyd"
    assert row["name"] == "Ruvubu River at Muyinga"
    assert row["compartment"] == "Q"
    assert row["variables"] == ["Radar Sensor (RLS)"]
    assert str(row["first_obs"]) == "NaT"
    assert str(row["last_obs"]) == "NaT"
    assert row["raw"]["country"] == "Burundi"
    assert frame.geometry.iloc[0].x == 30.4645
    assert frame.geometry.iloc[0].y == -2.9879


def test_fetch_stations_maps_lake_level_to_sw(mocked_api: respx.MockRouter, register_entries):
    marker = _marker(regional_id="RWA_001_Hyd", station_type="Lake Level")
    mocked_api.get(_PAGE_URL).mock(return_value=httpx.Response(200, text=_page(marker)))

    frame = NbiAdapter(register_entries["nbi"]).fetch_stations(compartment="SW")

    assert list(frame["source_id"]) == ["RWA_001_Hyd"]
    assert frame.iloc[0]["compartment"] == "SW"


def test_fetch_stations_treats_null_station_type_as_q(
    mocked_api: respx.MockRouter, register_entries
):
    marker = _marker(regional_id="ETH_099_Hyd", station_type=None)
    mocked_api.get(_PAGE_URL).mock(return_value=httpx.Response(200, text=_page(marker)))

    frame = NbiAdapter(register_entries["nbi"]).fetch_stations(compartment="Q")

    assert list(frame["source_id"]) == ["ETH_099_Hyd"]


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    markers = [
        _marker(regional_id="in", lat="-2.9879", lon="30.4645"),
        _marker(regional_id="out", lat="50.0", lon="50.0"),
    ]
    mocked_api.get(_PAGE_URL).mock(return_value=httpx.Response(200, text=_page(*markers)))

    frame = NbiAdapter(register_entries["nbi"]).fetch_stations(
        bbox=BBox(min_lon=27.5, min_lat=-4.0, max_lon=39.0, max_lat=20.0)
    )

    assert list(frame["source_id"]) == ["in"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = NbiAdapter(register_entries["nbi"]).fetch_stations(compartment="GW")
    assert frame.empty
