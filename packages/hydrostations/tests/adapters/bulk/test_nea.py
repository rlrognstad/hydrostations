import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.nea import NeaAdapter

_URL = "https://api-open.data.gov.sg/v2/real-time/api/rainfall"


def _response(stations, readings=None):
    if readings is None:
        readings = [
            {
                "timestamp": "2026-12-04T16:40:00+08:00",
                "data": [{"stationId": s["id"], "value": 0.5} for s in stations],
            }
        ]
    return {
        "code": 0,
        "data": {
            "stations": stations,
            "readings": readings,
            "readingType": "TB1 Rainfall 5 Minute Total F",
            "readingUnit": "mm",
        },
    }


def _station(station_id="S218", name="Bukit Batok Street 34", lat=1.36491, lon=103.75065):
    return {
        "id": station_id,
        "deviceId": station_id,
        "name": name,
        "location": {"latitude": lat, "longitude": lon},
    }


def test_fetch_stations_parses_rainfall_api(mocked_api: respx.MockRouter, register_entries):
    mocked_api.get(_URL).mock(return_value=httpx.Response(200, json=_response([_station()])))

    frame = NeaAdapter(register_entries["nea"]).fetch_stations(compartment="P")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "nea"
    assert row["source_id"] == "S218"
    assert row["canonical_id"] == "nea:S218"
    assert row["name"] == "Bukit Batok Street 34"
    assert row["compartment"] == "P"
    assert str(row["last_obs"]) == "2026-12-04 08:40:00"
    assert str(row["first_obs"]) == "NaT"
    assert frame.geometry.iloc[0].x == 103.75065
    assert frame.geometry.iloc[0].y == 1.36491


def test_fetch_stations_skips_station_with_no_location(
    mocked_api: respx.MockRouter, register_entries
):
    station = _station(station_id="no_loc")
    station["location"] = None
    mocked_api.get(_URL).mock(
        return_value=httpx.Response(200, json=_response([_station(), station]))
    )

    frame = NeaAdapter(register_entries["nea"]).fetch_stations(compartment="P")

    assert list(frame["source_id"]) == ["S218"]


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    stations = [
        _station(station_id="in", lat=1.36491, lon=103.75065),
        _station(station_id="out", lat=50.0, lon=50.0),
    ]
    mocked_api.get(_URL).mock(return_value=httpx.Response(200, json=_response(stations)))

    frame = NeaAdapter(register_entries["nea"]).fetch_stations(
        bbox=BBox(min_lon=103.6, min_lat=1.13, max_lon=104.1, max_lat=1.48)
    )

    assert list(frame["source_id"]) == ["in"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = NeaAdapter(register_entries["nea"]).fetch_stations(compartment="Q")
    assert frame.empty
