import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.dhm_np import DhmNpAdapter

_TABLE_URL = "https://dhm.gov.np/site/riverWatchTableViewData"
_DETAIL_URL = "https://dhm.gov.np/hydrology/hms-Single/{id}"


def _table_row(station_id: int, name: str = "Test River", datetime: str | None = None) -> dict:
    return {
        "basin": "Karnali",
        "id": station_id,
        "stationIndex": "1",
        "name": name,
        "district": "Doti",
        "waterLevel": {"datetime": datetime, "value": 2.3} if datetime else " ",
        "warning_level": "8.0",
        "danger_level": "9.0",
        "steady": "STEADY",
        "status": "BELOW WARNING LEVEL",
        "datetime": "",
        "maxvalue": 12,
        "minvalue": 3,
    }


def _detail_page(station_id: int, name: str, lat, lon, elevation=500) -> str:
    river = (
        f'{{"name":"{name}","id":{station_id},"stationIndex":"1","basin":"Karnali",'
        f'"district":"Doti","latitude":{lat},"longitude":{lon},"series_id":1,'
        f'"waterLevel":null,"status":"BELOW WARNING LEVEL","warning_level":"8.0",'
        f'"danger_level":"9.0","steady":"","description":"Hydrological Station",'
        f'"elevation":{elevation}}}'
    )
    return f"<html><script>var river = '{river}';</script></html>"


def test_fetch_stations_joins_table_and_detail_pages(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.post(_TABLE_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "data": [
                    _table_row(
                        40, name="West Seti at Dipayal", datetime="2026-12-04T15:55:00+00:00"
                    )
                ],
            },
        )
    )
    mocked_api.get(_DETAIL_URL.format(id=40)).mock(
        return_value=httpx.Response(
            200, text=_detail_page(40, "West Seti at Dipayal", 29.246477, 80.925143)
        )
    )

    frame = DhmNpAdapter(register_entries["dhm_np"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "dhm_np"
    assert row["source_id"] == "40"
    assert row["canonical_id"] == "dhm_np:40"
    assert row["name"] == "West Seti at Dipayal"
    assert row["compartment"] == "Q"
    assert row["elevation_m"] == 500
    assert str(row["last_obs"].date()) == "2026-12-04"
    assert row["raw"]["warning_level"] == "8.0"
    assert frame.geometry.iloc[0].x == 80.925143
    assert frame.geometry.iloc[0].y == 29.246477


def test_fetch_stations_skips_station_with_no_coordinates(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.post(_TABLE_URL).mock(
        return_value=httpx.Response(
            200, json={"status": "success", "data": [_table_row(4694, name="blank station")]}
        )
    )
    mocked_api.get(_DETAIL_URL.format(id=4694)).mock(
        return_value=httpx.Response(
            200,
            text='<html><script>var river = \'{"name":"blank station","id":4694,'
            '"latitude":null,"longitude":null,"elevation":null}\';</script></html>',
        )
    )

    frame = DhmNpAdapter(register_entries["dhm_np"]).fetch_stations(compartment="Q")
    assert frame.empty


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.post(_TABLE_URL).mock(
        return_value=httpx.Response(
            200, json={"status": "success", "data": [_table_row(1, "In"), _table_row(2, "Out")]}
        )
    )
    mocked_api.get(_DETAIL_URL.format(id=1)).mock(
        return_value=httpx.Response(200, text=_detail_page(1, "In", 28.0, 84.0))
    )
    mocked_api.get(_DETAIL_URL.format(id=2)).mock(
        return_value=httpx.Response(200, text=_detail_page(2, "Out", 50.0, 50.0))
    )

    frame = DhmNpAdapter(register_entries["dhm_np"]).fetch_stations(
        bbox=BBox(min_lon=80.0, min_lat=26.3, max_lon=88.3, max_lat=30.5)
    )

    assert list(frame["source_id"]) == ["1"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = DhmNpAdapter(register_entries["dhm_np"]).fetch_stations(compartment="P")
    assert frame.empty
