import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.opw import OpwAdapter

_STATIONS_URL = "https://waterlevel.ie/geojson/"
_LATEST_URL = "https://waterlevel.ie/geojson/latest/"


def _station_feature(ref="0000001041", name="Sandy Mills", lon=-7.575758, lat=54.838318):
    return {
        "type": "Feature",
        "id": 3,
        "properties": {"name": name, "ref": ref},
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def _reading(ref="0000001041", sensor="0001", dt="2026-12-04T01:15:00Z", value="0.455"):
    return {
        "type": "Feature",
        "properties": {
            "station_ref": ref, "sensor_ref": sensor, "datetime": dt, "value": value,
            "err_code": 99,
        },
        "geometry": {"type": "Point", "coordinates": [-7.575758, 54.838318]},
    }


def test_fetch_stations_joins_stations_and_latest_readings(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(200, json={"features": [_station_feature()]})
    )
    mocked_api.get(_LATEST_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    _reading(sensor="0001", dt="2026-12-04T01:15:00Z"),
                    _reading(sensor="0002", dt="2026-12-03T23:00:00Z"),
                ]
            },
        )
    )

    frame = OpwAdapter(register_entries["opw"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "opw"
    assert row["source_id"] == "0000001041"
    assert row["canonical_id"] == "opw:0000001041"
    assert row["name"] == "Sandy Mills"
    assert row["compartment"] == "Q"
    assert row["variables"] == ["0001", "0002"]
    assert bool(row["redistribution_ok"]) is True
    assert str(row["last_obs"]) == "2026-12-04 01:15:00"
    assert str(row["first_obs"]) == "NaT"
    assert frame.geometry.iloc[0].x == -7.575758


def test_fetch_stations_flags_refs_outside_republication_range(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    _station_feature(ref="0000001041", name="In range"),
                    _station_feature(ref="0000083001", name="Headford OPW"),
                ]
            },
        )
    )
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    frame = OpwAdapter(register_entries["opw"]).fetch_stations(compartment="Q")

    in_range = frame[frame["source_id"] == "0000001041"].iloc[0]
    out_of_range = frame[frame["source_id"] == "0000083001"].iloc[0]
    assert bool(in_range["redistribution_ok"]) is True
    assert bool(out_of_range["redistribution_ok"]) is False
    assert out_of_range["variables"] == []
    assert str(out_of_range["last_obs"]) == "NaT"


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    _station_feature(ref="1", name="In", lon=-7.0, lat=53.0),
                    _station_feature(ref="2", name="Out", lon=10.0, lat=10.0),
                ]
            },
        )
    )
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    frame = OpwAdapter(register_entries["opw"]).fetch_stations(
        bbox=BBox(min_lon=-10.7, min_lat=51.3, max_lon=-5.8, max_lat=55.5)
    )

    assert list(frame["source_id"]) == ["1"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = OpwAdapter(register_entries["opw"]).fetch_stations(compartment="GW")
    assert frame.empty
