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

    assert dict(route.calls[0].request.url.params)["CQL_FILTER"] == "tipo='H' OR tipo='A'"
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

    assert dict(route.calls[0].request.url.params)["CQL_FILTER"] == "tipo IN ('P','M','A')"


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


def test_fetch_stations_folds_bbox_into_cql_filter(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live: GeoServer rejects a request carrying both a plain
    # `bbox` param and `CQL_FILTER` at once ("mutually exclusive") -- a
    # bbox query against a cql_filter'd collection must fold the box
    # into the filter itself instead.
    route = mocked_api.get(_INA_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    WfsAdapter(register_entries["ina"]).fetch_stations(
        bbox=BBox(min_lon=-74.0, min_lat=-55.1, max_lon=-53.6, max_lat=-21.8), compartment="Q"
    )

    params = dict(route.calls[0].request.url.params)
    assert "bbox" not in params
    assert params["CQL_FILTER"] == (
        "(tipo='H' OR tipo='A') AND BBOX(geom,-74.0,-55.1,-53.6,-21.8,'EPSG:4326')"
    )


def test_fetch_stations_tipo_a_counts_toward_both_q_and_p(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live via GeoServer's own GetLegendGraphic for this layer:
    # tipo='A' is named "Hidro+Meteorologica" -- a real dual-purpose
    # station, not a third hidden compartment. One record per matching
    # compartment, same canonical_id in each (same pattern ISMN uses).
    mocked_api.get(_INA_URL).mock(
        return_value=httpx.Response(200, json={"features": [_ina_feature(1, tipo="A")]})
    )
    adapter = WfsAdapter(register_entries["ina"])

    q_frame = adapter.fetch_stations(compartment="Q")
    p_frame = adapter.fetch_stations(compartment="P")

    assert list(q_frame["compartment"]) == ["Q"]
    assert list(p_frame["compartment"]) == ["P"]
    assert q_frame.iloc[0]["canonical_id"] == p_frame.iloc[0]["canonical_id"] == "ina:1"


# Tested against the real DINAGUA (Uruguay) register entry -- our third
# wfs instance, and the one that needed srsName/catchment_area_km2_field,
# plus the new "a compartment can be a list of collections" shape (its
# GW compartment is assembled from two different layers).

_DINAGUA_URL = "https://www.ambiente.gub.uy/dinagua-gs/dinagua/ows"


def _dinagua_catalogo_feature(
    id_: int, tipo: str = "Hidrométrica", nombre: str = "Test Station",
    lon: float = -56.0, lat: float = -33.0, area_km2: float | None = 123.4,
) -> dict:
    return {
        "type": "Feature",
        "properties": {
            "id": id_,
            "Nombre": nombre,
            "Tipo": tipo,
            "Inicio": "2000-01-01T00:00:00Z",
            "Fin": None,
            "Area (km2)": area_km2,
        },
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def _dinagua_pozo_feature(
    id_: int, nombre: str = "Test Well", lon: float = -56.0, lat: float = -33.0,
    fin: str | None = "3000-07-14T00:00:00Z",
) -> dict:
    return {
        "type": "Feature",
        "properties": {
            "id": id_,
            "nombre": nombre,
            "Inicio": "2010-01-01T00:00:00Z",
            "Fin": fin,
        },
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def test_fetch_stations_q_filters_catalogo_and_reads_catchment_area(
    mocked_api: respx.MockRouter, register_entries
):
    route = mocked_api.get(_DINAGUA_URL).mock(
        return_value=httpx.Response(200, json={"features": [_dinagua_catalogo_feature(1)]})
    )

    frame = WfsAdapter(register_entries["dinagua"]).fetch_stations(compartment="Q")

    params = dict(route.calls[0].request.url.params)
    assert params["CQL_FILTER"] == "Tipo LIKE 'Hidrométrica%' OR Tipo LIKE 'Limnimétrica%'"
    assert params["srsName"] == "EPSG:4326"
    row = frame.iloc[0]
    assert row["source"] == "dinagua"
    assert row["compartment"] == "Q"
    assert row["catchment_area_km2"] == 123.4


def test_fetch_stations_folds_bbox_into_cql_filter_with_dinagua_geometry_field(
    mocked_api: respx.MockRouter, register_entries
):
    # Same gotcha as INA, different deployment -- DINAGUA's geometry
    # property is `the_geom`, not `geom`, confirmed live via
    # DescribeFeatureType; the fold must use the right one per entry.
    route = mocked_api.get(_DINAGUA_URL).mock(
        return_value=httpx.Response(200, json={"features": []})
    )

    WfsAdapter(register_entries["dinagua"]).fetch_stations(
        bbox=BBox(min_lon=-58.5, min_lat=-35.0, max_lon=-53.0, max_lat=-30.0), compartment="Q"
    )

    params = dict(route.calls[0].request.url.params)
    assert "bbox" not in params
    assert params["CQL_FILTER"] == (
        "(Tipo LIKE 'Hidrométrica%' OR Tipo LIKE 'Limnimétrica%') "
        "AND BBOX(the_geom,-58.5,-35.0,-53.0,-30.0,'EPSG:4326')"
    )


def test_fetch_stations_gw_merges_two_collections(
    mocked_api: respx.MockRouter, register_entries
):
    # GW draws from both layers at the one shared endpoint -- distinguished
    # here only by CQL_FILTER (Piezométrica rows in Catalogo) vs no filter
    # at all (every row in Pozos), same URL both times.
    route = mocked_api.get(_DINAGUA_URL)
    route.side_effect = [
        httpx.Response(200, json={"features": [_dinagua_catalogo_feature(1, tipo="Piezométrica")]}),
        httpx.Response(200, json={"features": [_dinagua_pozo_feature(2)]}),
    ]

    frame = WfsAdapter(register_entries["dinagua"]).fetch_stations(compartment="GW")

    assert route.call_count == 2
    first_params = dict(route.calls[0].request.url.params)
    second_params = dict(route.calls[1].request.url.params)
    assert first_params["CQL_FILTER"] == "Tipo LIKE 'Piezom%'"
    assert "CQL_FILTER" not in second_params
    assert sorted(frame["source_id"]) == ["1", "2"]
    assert all(frame["compartment"] == "GW")
    # The well's year-3000 "still active" sentinel must null out, not crash.
    well_row = frame[frame["source_id"] == "2"].iloc[0]
    assert str(well_row["last_obs"]) == "NaT"


def test_fetch_stations_gw_bbox_differs_by_sub_collection(
    mocked_api: respx.MockRouter, register_entries
):
    # GW's two sub-collections need opposite bbox handling: Catalogo has
    # a cql_filter (fold the box into CQL_FILTER), Pozos doesn't (plain
    # bbox param, no conflict to begin with).
    route = mocked_api.get(_DINAGUA_URL)
    route.side_effect = [
        httpx.Response(200, json={"features": []}),
        httpx.Response(200, json={"features": []}),
    ]

    WfsAdapter(register_entries["dinagua"]).fetch_stations(
        bbox=BBox(min_lon=-58.5, min_lat=-35.0, max_lon=-53.0, max_lat=-30.0), compartment="GW"
    )

    first_params = dict(route.calls[0].request.url.params)
    second_params = dict(route.calls[1].request.url.params)
    assert "bbox" not in first_params
    assert first_params["CQL_FILTER"] == (
        "(Tipo LIKE 'Piezom%') AND BBOX(the_geom,-58.5,-35.0,-53.0,-30.0,'EPSG:4326')"
    )
    assert "CQL_FILTER" not in second_params
    assert second_params["bbox"] == "-58.5,-35.0,-53.0,-30.0,EPSG:4326"
