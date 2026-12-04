import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.protocols.wfs import WfsAdapter

# Tested against the real GGMN register entry -- our only current wfs
# instance -- which also doubles as a regression check that the
# generalized adapter still serves GGMN correctly.


def _feature(fid: int, lon: float = 6.0, lat: float = 50.0) -> dict:
    return {
        "type": "Feature",
        "properties": {
            "id": fid,
            "name": f"Well {fid}",
            "first_recorded_measurement": "2022-04-20T10:29:28Z",
            "last_recorded_measurement": "2025-11-23T23:00:00Z",
        },
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def test_fetch_stations_parses_single_page(mocked_api: respx.MockRouter, register_entries):
    mocked_api.get("https://ggis.un-igrac.org/geoserver/ows").mock(
        return_value=httpx.Response(200, json={"features": [_feature(1), _feature(2)]})
    )

    frame = WfsAdapter(register_entries["ggmn"]).fetch_stations(compartment="GW")

    assert len(frame) == 2
    row = frame.iloc[0]
    assert row["source_id"] == "1"
    assert row["name"] == "Well 1"
    assert row["compartment"] == "GW"
    assert row["source"] == "ggmn"
    assert row["canonical_id"] == "ggmn:1"
    # tz-aware input must come out tz-naive, matching the shared schema
    assert row["first_obs"].tzinfo is None
    assert str(row["first_obs"].date()) == "2022-04-20"
    assert row["raw"]["id"] == 1
    assert frame.geometry.iloc[0].x == 6.0
    assert frame.geometry.iloc[0].y == 50.0


def test_fetch_stations_paginates_until_short_page(mocked_api: respx.MockRouter, register_entries):
    entry = register_entries["ggmn"]
    page_size = entry.wfs.page_size
    full_page = [_feature(i) for i in range(page_size)]
    short_page = [_feature(page_size), _feature(page_size + 1)]

    route = mocked_api.get("https://ggis.un-igrac.org/geoserver/ows")
    route.side_effect = [
        httpx.Response(200, json={"features": full_page}),
        httpx.Response(200, json={"features": short_page}),
    ]

    frame = WfsAdapter(entry).fetch_stations(compartment="GW")

    assert len(frame) == page_size + 2
    assert route.call_count == 2
    second_call_params = dict(route.calls[1].request.url.params)
    assert second_call_params["startIndex"] == str(page_size)


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- if the adapter made a request anyway, respx
    # would raise for the unmatched call.
    frame = WfsAdapter(register_entries["ggmn"]).fetch_stations(compartment="Q")
    assert frame.empty


def test_fetch_stations_includes_bbox_param(mocked_api: respx.MockRouter, register_entries):
    route = mocked_api.get("https://ggis.un-igrac.org/geoserver/ows").mock(
        return_value=httpx.Response(200, json={"features": []})
    )

    WfsAdapter(register_entries["ggmn"]).fetch_stations(
        bbox=BBox(min_lon=4.0, min_lat=50.0, max_lon=7.0, max_lat=54.0), compartment="GW"
    )

    params = dict(route.calls[0].request.url.params)
    assert params["bbox"] == "4.0,50.0,7.0,54.0,EPSG:4326"
    assert params["sortBy"] == "id"


# Tested against the real INA (Argentina) register entry -- our second
# wfs instance, and the one that needed cql_filter/variable_field: one
# shared layer covering Q/P/SW via a native `tipo` attribute.

_INA_URL = "https://alerta.ina.gob.ar/geoserver/ows"


def _ina_feature(sitecode: int, tipo: str = "H", nombre: str = "Test Station",
                  lon: float = -58.5, lat: float = -32.4) -> dict:
    return {
        "type": "Feature",
        "properties": {"sitecode": sitecode, "nombre": nombre, "tipo": tipo},
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def test_fetch_stations_applies_cql_filter_per_compartment(
    mocked_api: respx.MockRouter, register_entries
):
    route = mocked_api.get(_INA_URL).mock(
        return_value=httpx.Response(200, json={"features": [_ina_feature(1)]})
    )

    frame = WfsAdapter(register_entries["ina"]).fetch_stations(compartment="Q")

    assert dict(route.calls[0].request.url.params)["CQL_FILTER"] == "tipo='H'"
    row = frame.iloc[0]
    assert row["source"] == "ina"
    assert row["source_id"] == "1"
    assert row["canonical_id"] == "ina:1"
    assert row["compartment"] == "Q"
    assert row["variables"] == ["H"]
    assert str(row["first_obs"]) == "NaT"


def test_fetch_stations_p_compartment_uses_in_filter(
    mocked_api: respx.MockRouter, register_entries
):
    route = mocked_api.get(_INA_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    WfsAdapter(register_entries["ina"]).fetch_stations(compartment="P")

    assert dict(route.calls[0].request.url.params)["CQL_FILTER"] == "tipo IN ('P','M')"


def test_fetch_stations_skips_null_geometry(mocked_api: respx.MockRouter, register_entries):
    # Confirmed live on INA's estaciones_view: a minority of rows have a
    # null geometry.
    mocked_api.get(_INA_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    _ina_feature(1),
                    {"type": "Feature", "properties": {"sitecode": 2, "nombre": "No geom"},
                     "geometry": None},
                ]
            },
        )
    )

    frame = WfsAdapter(register_entries["ina"]).fetch_stations(compartment="Q")
    assert list(frame["source_id"]) == ["1"]
