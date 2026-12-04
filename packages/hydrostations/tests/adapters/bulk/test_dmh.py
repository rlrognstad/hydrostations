import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.dmh import DmhAdapter

_URL = "https://www.meteorologia.gov.py/emas/data.json"


def _station(
    codigo="0000086004", nombre="Test Station", lon=-57.5, lat=-25.3, altura=100,
    red="Dirección de Meteorología e Hidrología", fecha="2026-12-04T14:42:01+0000",
):
    return {
        codigo: {
            "metadatos": {
                "id": 1,
                "codigo": codigo,
                "nombre": nombre,
                "altura": altura,
                "latitud": lat,
                "longitud": lon,
                "red": red,
            },
            "tiene_datos": "si",
            "ultima_observacion": {
                "fecha": {"utc": fecha},
                "precipitacion": {"valor": 0, "unidad_medida": "mm"},
            },
        }
    }


def test_fetch_stations_parses_emas_json(mocked_api: respx.MockRouter, register_entries):
    mocked_api.get(_URL).mock(
        return_value=httpx.Response(200, json={"estaciones": _station()})
    )

    frame = DmhAdapter(register_entries["dmh"]).fetch_stations(compartment="P")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "dmh"
    assert row["source_id"] == "0000086004"
    assert row["canonical_id"] == "dmh:0000086004"
    assert row["name"] == "Test Station"
    assert row["compartment"] == "P"
    assert row["elevation_m"] == 100
    assert str(row["last_obs"].date()) == "2026-12-04"
    assert str(row["first_obs"]) == "NaT"
    assert frame.geometry.iloc[0].x == -57.5
    assert frame.geometry.iloc[0].y == -25.3


def test_fetch_stations_handles_null_ultima_observacion(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: a handful of stations with tiene_datos "no" carry
    # ultima_observacion: null outright, not just a missing sub-key.
    estaciones = _station(codigo="1")
    estaciones["1"]["ultima_observacion"] = None
    estaciones["1"]["tiene_datos"] = "no"
    mocked_api.get(_URL).mock(return_value=httpx.Response(200, json={"estaciones": estaciones}))

    frame = DmhAdapter(register_entries["dmh"]).fetch_stations(compartment="P")

    assert str(frame.iloc[0]["last_obs"]) == "NaT"


def test_fetch_stations_includes_non_dmh_operated_stations(
    mocked_api: respx.MockRouter, register_entries
):
    estaciones = {**_station(codigo="1", red="Dirección de Meteorología e Hidrología"),
                  **_station(codigo="2", red="Itaipu Binacional")}
    mocked_api.get(_URL).mock(return_value=httpx.Response(200, json={"estaciones": estaciones}))

    frame = DmhAdapter(register_entries["dmh"]).fetch_stations(compartment="P")

    assert sorted(frame["source_id"]) == ["1", "2"]


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    estaciones = {**_station(codigo="in", lon=-57.5, lat=-25.3),
                  **_station(codigo="out", lon=50.0, lat=50.0)}
    mocked_api.get(_URL).mock(return_value=httpx.Response(200, json={"estaciones": estaciones}))

    frame = DmhAdapter(register_entries["dmh"]).fetch_stations(
        bbox=BBox(min_lon=-63.0, min_lat=-28.0, max_lon=-53.5, max_lat=-19.0)
    )

    assert list(frame["source_id"]) == ["in"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = DmhAdapter(register_entries["dmh"]).fetch_stations(compartment="Q")
    assert frame.empty
