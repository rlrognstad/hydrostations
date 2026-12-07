import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.ckan import CkanAdapter

_URL = "https://www.datos.gob.mx/api/3/action/datastore_search"
_Q_RESOURCE = "3cfc549d-1aa4-4ee0-b4d4-82b21a19136f"
_SW_RESOURCE = "35e8d001-6195-45c7-9a1c-58a8594fb3a1"
_GW_RESOURCE = "be6cdb75-a605-4e2f-a85d-e624fede74e7"


def _row(clave="CNDCA", nombre="Candelaria, Camp.", lat=18.183056, lon=-91.046111, altitud=50):
    return {
        "_id": 1,
        "clave": clave,
        "nombre": nombre,
        "latitud": lat,
        "longitud": lon,
        "altitud": altitud,
        "estado": "Campeche",
    }


def _well(num_pozo=1, nom_pozo="VA 15", lat=22.369167, lon=-102.291111, elev_broc=1983.26, **years):
    row = {
        "_id": 1,
        "num_pozo": num_pozo,
        "nom_pozo": nom_pozo,
        "latitud": lat,
        "longitud": lon,
        "elev_broc": elev_broc,
    }
    row.update(years)
    return row


def _response(rows):
    return {"result": {"resource_id": "x", "records": rows}}


def test_fetch_stations_parses_datastore_rows(mocked_api: respx.MockRouter, register_entries):
    mocked_api.get(_URL, params={"resource_id": _Q_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([_row()]))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "conagua_sih"
    assert row["source_id"] == "CNDCA"
    assert row["canonical_id"] == "conagua_sih:CNDCA"
    assert row["name"] == "Candelaria, Camp."
    assert row["compartment"] == "Q"
    assert row["elevation_m"] == 50
    assert str(row["first_obs"]) == "NaT"
    assert str(row["last_obs"]) == "NaT"
    assert frame.geometry.iloc[0].x == -91.046111
    assert frame.geometry.iloc[0].y == 18.183056


def test_fetch_stations_paginates_until_short_page(
    mocked_api: respx.MockRouter, register_entries
):
    entry = register_entries["conagua_sih"]
    page_size = entry.ckan.page_size
    full_page = [_row(clave=f"S{i}") for i in range(page_size)]
    short_page = [_row(clave="LAST")]

    route = mocked_api.get(_URL)
    route.side_effect = [
        httpx.Response(200, json=_response(full_page)),
        httpx.Response(200, json=_response(short_page)),
    ]

    frame = CkanAdapter(entry).fetch_stations(compartment="Q")

    assert len(frame) == page_size + 1
    assert route.call_count == 2
    second_params = dict(route.calls[1].request.url.params)
    assert second_params["offset"] == str(page_size)


def test_fetch_stations_dedupes_exact_duplicate_rows(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: CONAGUA's hidrometricas resource has one exact
    # duplicate `clave`.
    duplicated = [_row(clave="B24215"), _row(clave="B24215")]
    mocked_api.get(_URL, params={"resource_id": _Q_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response(duplicated))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(compartment="Q")

    assert list(frame["source_id"]) == ["B24215"]


def test_fetch_stations_skips_null_coordinates(mocked_api: respx.MockRouter, register_entries):
    bad = _row(clave="BAD")
    bad["latitud"] = None
    mocked_api.get(_URL, params={"resource_id": _Q_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([_row(), bad]))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(compartment="Q")

    assert list(frame["source_id"]) == ["CNDCA"]


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    rows = [
        _row(clave="in", lat=18.18, lon=-91.0),
        _row(clave="out", lat=50.0, lon=50.0),
    ]
    mocked_api.get(_URL, params={"resource_id": _Q_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response(rows))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(
        compartment="Q", bbox=BBox(min_lon=-118.5, min_lat=14.3, max_lon=-86.0, max_lat=33.0)
    )

    assert list(frame["source_id"]) == ["in"]


def test_fetch_stations_fetches_all_compartments_when_unspecified(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_URL, params={"resource_id": _Q_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([_row(clave="Q1")]))
    )
    mocked_api.get(_URL, params={"resource_id": _SW_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([_row(clave="SW1")]))
    )
    mocked_api.get(_URL, params={"resource_id": _GW_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([_well(num_pozo=1)]))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations()

    assert sorted(frame["source_id"]) == ["1", "Q1", "SW1"]
    assert sorted(frame["compartment"]) == ["GW", "Q", "SW"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # conagua_sih has no P compartment at all -- no route registered,
    # respx raises on any unmatched call.
    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(compartment="P")
    assert frame.empty


def test_fetch_stations_derives_obs_range_from_year_columns(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: CONAGUA's piezometric network has no single
    # current-value field, just one pne_<year> column per year.
    well = _well(pne_1996=83.05, pne_1998=85.41, pne_2000=89.65, pne_2001=None, pne_2010=None)
    mocked_api.get(_URL, params={"resource_id": _GW_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([well]))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(compartment="GW")

    row = frame.iloc[0]
    assert row["compartment"] == "GW"
    assert row["elevation_m"] == 1983.26
    assert str(row["first_obs"].date()) == "1996-01-01"
    assert str(row["last_obs"].date()) == "2000-01-01"


def test_fetch_stations_handles_well_with_no_year_data(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: 5 of 19,600 wells have no non-null pne_<year> at
    # all -- kept, not excluded, same as every other adapter's "real
    # station with no reading" precedent.
    well = _well(pne_1996=None, pne_2025=None)
    mocked_api.get(_URL, params={"resource_id": _GW_RESOURCE, "limit": 5000, "offset": 0}).mock(
        return_value=httpx.Response(200, json=_response([well]))
    )

    frame = CkanAdapter(register_entries["conagua_sih"]).fetch_stations(compartment="GW")

    row = frame.iloc[0]
    assert str(row["first_obs"]) == "NaT"
    assert str(row["last_obs"]) == "NaT"
