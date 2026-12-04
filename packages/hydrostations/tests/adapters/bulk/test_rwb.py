import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.rwb import RwbAdapter

_Q_LIST_URL = "https://waterportal.rwb.rw/data/real_time_data"
_GW_LIST_URL = "https://waterportal.rwb.rw/data/realtime_ground_water"
_DETAIL_URL = "https://waterportal.rwb.rw/getDataTimeSerieAjaxNg/{series_id}"


def _list_page(*series_ids: str) -> str:
    inputs = "".join(f'<input type="radio" name="radio" value="{sid}">' for sid in series_ids)
    return f"<html><body>{inputs}</body></html>"


def _detail(
    name="Kinamba",
    identifier="SW29",
    lat=-1.935555556,
    lon=30.06333333,
    location_type="Hydrology Station",
    elevation=1286,
    start_date="1955-01-01T00:00:00Z",
    readings=None,
):
    extended = [{"Name": "STATUS", "Type": "PickList"}]
    if start_date is not None:
        extended.append({"Name": "STARTDATE", "Type": "DateTime", "Value": start_date})
    return {
        "info": {
            "LocationName": name,
            "Identifier": identifier,
            "LocationType": location_type,
            "Latitude": lat,
            "Longitude": lon,
            "Elevation": elevation,
            "ExtendedAttributes": extended,
        },
        "data1": (
            readings if readings is not None else [{"date": "2026-12-04T18:20", "value": 1.31}]
        ),
    }


def test_fetch_stations_joins_list_and_detail_pages(
    mocked_api: respx.MockRouter, register_entries
):
    series_id = "HG.Telemetry@SW29@246ad77e16cf44d6a95ddd277a8bcf4d"
    mocked_api.get(_Q_LIST_URL).mock(return_value=httpx.Response(200, text=_list_page(series_id)))
    mocked_api.post(_DETAIL_URL.format(series_id=series_id)).mock(
        return_value=httpx.Response(200, json=_detail())
    )

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "rwb"
    assert row["source_id"] == "SW29"
    assert row["canonical_id"] == "rwb:SW29"
    assert row["name"] == "Kinamba"
    assert row["compartment"] == "Q"
    assert row["elevation_m"] == 1286
    assert str(row["first_obs"].date()) == "1955-01-01"
    assert str(row["last_obs"]) == "2026-12-04 18:20:00"
    assert row["variables"] == ["Hydrology Station"]
    assert frame.geometry.iloc[0].x == 30.06333333
    assert frame.geometry.iloc[0].y == -1.935555556


def test_fetch_stations_skips_station_with_no_coordinates(
    mocked_api: respx.MockRouter, register_entries
):
    series_id = "HG.Telemetry@BAD@x"
    mocked_api.get(_Q_LIST_URL).mock(return_value=httpx.Response(200, text=_list_page(series_id)))
    mocked_api.post(_DETAIL_URL.format(series_id=series_id)).mock(
        return_value=httpx.Response(200, json=_detail(identifier="BAD", lat=None, lon=None))
    )

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(compartment="Q")
    assert frame.empty


def test_fetch_stations_skips_station_at_null_island(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: one real GW station carries Latitude/Longitude
    # 0, 0 -- a placeholder, not geocoded, same skip as an outright null.
    series_id = "Wat_LVL_BLSD.Telemetry@F55@e1b4a9988f3e474cb6183dc96a33d2f7"
    mocked_api.get(_Q_LIST_URL).mock(return_value=httpx.Response(200, text=_list_page(series_id)))
    mocked_api.post(_DETAIL_URL.format(series_id=series_id)).mock(
        return_value=httpx.Response(200, json=_detail(identifier="F55", lat=0, lon=0))
    )

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(compartment="Q")
    assert frame.empty


def test_fetch_stations_skips_detail_fetch_failure(
    mocked_api: respx.MockRouter, register_entries
):
    ok_id = "HG.Telemetry@SW29@246ad77e16cf44d6a95ddd277a8bcf4d"
    broken_id = "Wat_LVL_BLSD.Telemetry@F65@5e68831d7b4a24d2782dc57e81fb58e6"
    mocked_api.get(_Q_LIST_URL).mock(
        return_value=httpx.Response(200, text=_list_page(ok_id, broken_id))
    )
    mocked_api.post(_DETAIL_URL.format(series_id=ok_id)).mock(
        return_value=httpx.Response(200, json=_detail())
    )
    mocked_api.post(_DETAIL_URL.format(series_id=broken_id)).mock(return_value=httpx.Response(500))

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(compartment="Q")
    assert list(frame["source_id"]) == ["SW29"]


def test_fetch_stations_handles_station_with_no_recent_reading(
    mocked_api: respx.MockRouter, register_entries
):
    series_id = "HG.Telemetry@SW8@07fcf34c01104e1c8e80f073306eaa30"
    mocked_api.get(_Q_LIST_URL).mock(return_value=httpx.Response(200, text=_list_page(series_id)))
    mocked_api.post(_DETAIL_URL.format(series_id=series_id)).mock(
        return_value=httpx.Response(200, json=_detail(identifier="SW8", readings=[]))
    )

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(compartment="Q")
    assert str(frame.iloc[0]["last_obs"]) == "NaT"


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    in_id, out_id = "HG.Telemetry@IN@1", "HG.Telemetry@OUT@2"
    mocked_api.get(_Q_LIST_URL).mock(
        return_value=httpx.Response(200, text=_list_page(in_id, out_id))
    )
    mocked_api.post(_DETAIL_URL.format(series_id=in_id)).mock(
        return_value=httpx.Response(200, json=_detail(identifier="IN", lat=-1.9, lon=30.0))
    )
    mocked_api.post(_DETAIL_URL.format(series_id=out_id)).mock(
        return_value=httpx.Response(200, json=_detail(identifier="OUT", lat=50.0, lon=50.0))
    )

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(
        compartment="Q", bbox=BBox(min_lon=28.8, min_lat=-2.9, max_lon=30.9, max_lat=-1.0)
    )

    assert list(frame["source_id"]) == ["IN"]


def test_fetch_stations_fetches_both_compartments_when_unspecified(
    mocked_api: respx.MockRouter, register_entries
):
    q_id, gw_id = "HG.Telemetry@Q1@1", "Wat_LVL_BLSD.Telemetry@GW1@2"
    mocked_api.get(_Q_LIST_URL).mock(return_value=httpx.Response(200, text=_list_page(q_id)))
    mocked_api.get(_GW_LIST_URL).mock(return_value=httpx.Response(200, text=_list_page(gw_id)))
    mocked_api.post(_DETAIL_URL.format(series_id=q_id)).mock(
        return_value=httpx.Response(200, json=_detail(identifier="Q1"))
    )
    mocked_api.post(_DETAIL_URL.format(series_id=gw_id)).mock(
        return_value=httpx.Response(
            200, json=_detail(identifier="GW1", location_type="Groundwater Station")
        )
    )

    frame = RwbAdapter(register_entries["rwb"]).fetch_stations()

    assert sorted(frame["source_id"]) == ["GW1", "Q1"]
    assert sorted(frame["compartment"]) == ["GW", "Q"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = RwbAdapter(register_entries["rwb"]).fetch_stations(compartment="P")
    assert frame.empty
