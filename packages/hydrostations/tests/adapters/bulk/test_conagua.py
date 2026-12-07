import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.conagua import ConaguaAdapter

_BASE = "https://smn.conagua.gob.mx/tools/GUI/sivea_v3/php"
_STATIONS_URL = f"{_BASE}/getTodasEstaciones.php"
_LATEST_URL = f"{_BASE}/getPrecipitacion.php"


def _station(
    estacion_m="AGUASCALIENTES",
    nombre="AGUASCALIENTES",
    lon=-102.2913,
    lat=21.85095,
    tipoestacion="ESMA",
    altitud=1875,
):
    return {
        "estacion_m": estacion_m,
        "nombre_estacion": nombre,
        "longitud": str(lon),
        "latitud": str(lat),
        "organismo": "SMN",
        "tipoestacion": tipoestacion,
        "municipio": "Aguascalientes",
        "estado": "Aguascalientes",
        "altitud": altitud,
        # Confirmed live: a real but stale/untrustworthy field -- the
        # adapter must not use this for last_obs.
        "fecha_local": "2026-09-08 13:10:00",
    }


def _latest(estacion_m="AGUASCALIENTES", fecha_local="2026-12-07 12:50:00", precipitacion=0):
    return {
        "estacion_m": estacion_m,
        "fecha_local": fecha_local,
        "fecha_utc": "2026-12-07 18:50:00",
        "precipitacion": precipitacion,
    }


def test_fetch_stations_joins_catalog_and_live_readings(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(200, json=[_station()])
    )
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json=[_latest()]))

    frame = ConaguaAdapter(register_entries["conagua"]).fetch_stations(compartment="P")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "conagua"
    assert row["source_id"] == "AGUASCALIENTES"
    assert row["canonical_id"] == "conagua:AGUASCALIENTES"
    assert row["compartment"] == "P"
    assert row["elevation_m"] == 1875
    # Not the stale catalog date -- the live join's real timestamp.
    assert str(row["last_obs"]) == "2026-12-07 12:50:00"
    assert frame.geometry.iloc[0].x == -102.2913
    assert frame.geometry.iloc[0].y == 21.85095


def test_fetch_stations_excludes_oceanographic_buoys(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: OCEONOGRAFICA stations are run by SEMAR (Mexico's
    # Navy), not CONAGUA/SMN at all -- not part of this network.
    buoy = _station(estacion_m="L_CARDENAS", tipoestacion="OCEONOGRAFICA")
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(200, json=[_station(), buoy])
    )
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json=[_latest()]))

    frame = ConaguaAdapter(register_entries["conagua"]).fetch_stations(compartment="P")

    assert list(frame["source_id"]) == ["AGUASCALIENTES"]


def test_fetch_stations_dedupes_exact_duplicate_rows(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: CABOS appears twice, byte-for-byte identical.
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(
            200, json=[_station(estacion_m="CABOS"), _station(estacion_m="CABOS")]
        )
    )
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json=[]))

    frame = ConaguaAdapter(register_entries["conagua"]).fetch_stations(compartment="P")

    assert list(frame["source_id"]) == ["CABOS"]


def test_fetch_stations_handles_station_with_no_live_reading(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_STATIONS_URL).mock(
        return_value=httpx.Response(200, json=[_station(estacion_m="OFFLINE")])
    )
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json=[]))

    frame = ConaguaAdapter(register_entries["conagua"]).fetch_stations(compartment="P")

    assert str(frame.iloc[0]["last_obs"]) == "NaT"


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    stations = [
        _station(estacion_m="in", lon=-102.29, lat=21.85),
        _station(estacion_m="out", lon=50.0, lat=50.0),
    ]
    mocked_api.get(_STATIONS_URL).mock(return_value=httpx.Response(200, json=stations))
    mocked_api.get(_LATEST_URL).mock(return_value=httpx.Response(200, json=[]))

    frame = ConaguaAdapter(register_entries["conagua"]).fetch_stations(
        bbox=BBox(min_lon=-118.5, min_lat=14.3, max_lon=-86.0, max_lat=33.0)
    )

    assert list(frame["source_id"]) == ["in"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = ConaguaAdapter(register_entries["conagua"]).fetch_stations(compartment="Q")
    assert frame.empty
