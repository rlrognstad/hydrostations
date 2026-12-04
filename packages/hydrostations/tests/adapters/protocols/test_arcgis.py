from urllib.parse import parse_qs

import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.protocols.arcgis import ArcGisFeatureServerAdapter

# Tested against the real HidroWeb register entry -- our only current
# arcgis_feature_server instance -- which also doubles as a regression
# check that the generalized adapter still serves HidroWeb correctly.


def _feature(
    codigo: int, nome: str = "Test Station", lon: float = -60.0, lat: float = -3.0
) -> dict:
    return {
        "type": "Feature",
        "properties": {"Codigo": codigo, "Nome": nome, "TipoEstacao": "Fluviométrica"},
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def test_fetch_stations_parses_single_page(mocked_api: respx.MockRouter, register_entries):
    mocked_api.get(url__regex=r"snirh\.gov\.br.*query").mock(
        return_value=httpx.Response(200, json={"features": [_feature(1), _feature(2)]})
    )

    frame = ArcGisFeatureServerAdapter(register_entries["hidroweb"]).fetch_stations(
        compartment="Q"
    )

    assert len(frame) == 2
    row = frame.iloc[0]
    assert row["source_id"] == "1"
    assert row["name"] == "Test Station"
    assert row["compartment"] == "Q"
    assert row["source"] == "hidroweb"
    assert row["canonical_id"] == "hidroweb:1"
    assert row["raw"]["Codigo"] == 1
    assert frame.geometry.iloc[0].x == -60.0
    assert frame.geometry.iloc[0].y == -3.0


def test_fetch_stations_uses_configured_variable_field(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(url__regex=r"snirh\.gov\.br.*query").mock(
        return_value=httpx.Response(200, json={"features": [_feature(1)]})
    )

    frame = ArcGisFeatureServerAdapter(register_entries["hidroweb"]).fetch_stations(
        compartment="Q"
    )

    assert frame.iloc[0]["variables"] == ["Fluviométrica"]


def test_fetch_stations_paginates_until_short_page(mocked_api: respx.MockRouter, register_entries):
    entry = register_entries["hidroweb"]
    page_size = entry.arcgis.page_size
    full_page = [_feature(i) for i in range(page_size)]
    short_page = [_feature(page_size), _feature(page_size + 1)]

    route = mocked_api.get(url__regex=r"snirh\.gov\.br.*query")
    route.side_effect = [
        httpx.Response(200, json={"features": full_page}),
        httpx.Response(200, json={"features": short_page}),
    ]

    frame = ArcGisFeatureServerAdapter(entry).fetch_stations(compartment="Q")

    assert len(frame) == page_size + 2
    assert route.call_count == 2
    second_call_params = dict(route.calls[1].request.url.params)
    assert second_call_params["resultOffset"] == str(page_size)


def test_fetch_stations_where_clause_matches_compartment(
    mocked_api: respx.MockRouter, register_entries
):
    route = mocked_api.get(url__regex=r"snirh\.gov\.br.*query").mock(
        return_value=httpx.Response(200, json={"features": []})
    )

    ArcGisFeatureServerAdapter(register_entries["hidroweb"]).fetch_stations(compartment="P")

    where = dict(route.calls[0].request.url.params)["where"]
    assert "Pluviométrica" in where


def test_fetch_stations_includes_bbox_geometry(mocked_api: respx.MockRouter, register_entries):
    route = mocked_api.get(url__regex=r"snirh\.gov\.br.*query").mock(
        return_value=httpx.Response(200, json={"features": []})
    )

    ArcGisFeatureServerAdapter(register_entries["hidroweb"]).fetch_stations(
        bbox=BBox(min_lon=-61.0, min_lat=-4.0, max_lon=-59.0, max_lat=-2.0), compartment="Q"
    )

    params = dict(route.calls[0].request.url.params)
    assert params["geometry"] == "-61.0,-4.0,-59.0,-2.0"
    assert params["geometryType"] == "esriGeometryEnvelope"


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- if the adapter made a request anyway, respx
    # would raise for the unmatched call.
    frame = ArcGisFeatureServerAdapter(register_entries["hidroweb"]).fetch_stations(
        compartment="GW"
    )
    assert frame.empty


# Tested against the real DGA (Chile) register entry -- our second
# arcgis_feature_server instance, and the one that needed output_format:
# json, elevation/catchment/epoch-ms-date fields, and paging: object_ids
# (DGA's server silently ignores resultOffset, confirmed live).

_DGA_URL = "https://rest-sit.mop.gob.cl/arcgis/rest/services/DGA/Red_Hidrometrica/MapServer/0/query"


def _esri_feature(
    cod_bna="01000001", nombre="Rio Caquena En Guacollo", lon=-69.3, lat=-17.8,
    altitud=3850, area=988, fecha_instalacion=31536000000, fecha_suspension=None,
) -> dict:
    return {
        "attributes": {
            "COD_BNA": cod_bna,
            "NOM_ESTACION": nombre,
            "TIPO_ESTACION": "Fluviométricas",
            "ALTITUD": altitud,
            "AREA_DRENAJE_KM2": area,
            "FECHA_INSTALACION": fecha_instalacion,
            "FECHA_SUSPENSION": fecha_suspension,
        },
        "geometry": {"x": lon, "y": lat},
    }


def _mock_dga_object_ids(mocked_api: respx.MockRouter, ids: list[int]):
    return mocked_api.get(_DGA_URL, params={"returnIdsOnly": "true"}).mock(
        return_value=httpx.Response(200, json={"objectIds": ids})
    )


def _mock_dga_batch(mocked_api: respx.MockRouter, *features: dict):
    return mocked_api.post(_DGA_URL).mock(
        return_value=httpx.Response(200, json={"features": list(features)})
    )


def test_fetch_stations_parses_esri_json_output_format(
    mocked_api: respx.MockRouter, register_entries
):
    _mock_dga_object_ids(mocked_api, [1])
    _mock_dga_batch(mocked_api, _esri_feature())

    frame = ArcGisFeatureServerAdapter(register_entries["dga"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "dga"
    assert row["source_id"] == "01000001"
    assert row["canonical_id"] == "dga:01000001"
    assert row["name"] == "Rio Caquena En Guacollo"
    assert row["variables"] == ["Fluviométricas"]
    assert row["elevation_m"] == 3850.0
    assert row["catchment_area_km2"] == 988.0
    assert str(row["first_obs"].date()) == "1971-01-01"
    assert str(row["last_obs"]) == "NaT"
    assert frame.geometry.iloc[0].x == -69.3
    assert frame.geometry.iloc[0].y == -17.8


def test_fetch_stations_epoch_ms_last_obs_set_for_suspended_station(
    mocked_api: respx.MockRouter, register_entries
):
    _mock_dga_object_ids(mocked_api, [1])
    _mock_dga_batch(mocked_api, _esri_feature(fecha_suspension=333936000000))

    frame = ArcGisFeatureServerAdapter(register_entries["dga"]).fetch_stations(compartment="Q")

    assert str(frame.iloc[0]["last_obs"].date()) == "1980-08-01"


def test_fetch_stations_tolerates_out_of_bounds_sentinel_date(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live on DGA: at least one real record carries a year-9999
    # epoch-ms "date", out of pandas' nanosecond datetime64 bounds.
    _mock_dga_object_ids(mocked_api, [1])
    _mock_dga_batch(mocked_api, _esri_feature(fecha_instalacion=253399622400000))

    frame = ArcGisFeatureServerAdapter(register_entries["dga"]).fetch_stations(compartment="Q")
    assert str(frame.iloc[0]["first_obs"]) == "NaT"


def test_fetch_stations_where_clause_matches_dga_compartment(
    mocked_api: respx.MockRouter, register_entries
):
    id_route = _mock_dga_object_ids(mocked_api, [])

    ArcGisFeatureServerAdapter(register_entries["dga"]).fetch_stations(compartment="WQ")

    assert "Calidad de Aguas" in dict(id_route.calls[0].request.url.params)["where"]


def test_fetch_stations_gw_maps_control_de_nivel(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live via the LUGAR field: 89% of Control de Nivel stations
    # are explicitly tagged pozo/noria (well) -- mapped to GW.
    id_route = _mock_dga_object_ids(mocked_api, [1])
    _mock_dga_batch(
        mocked_api,
        _esri_feature(cod_bna="05701001", nombre="Pozo Jica D", area=0),
    )

    frame = ArcGisFeatureServerAdapter(register_entries["dga"]).fetch_stations(compartment="GW")

    assert "Control de Nivel" in dict(id_route.calls[0].request.url.params)["where"]
    assert list(frame["compartment"]) == ["GW"]
    assert frame.iloc[0]["name"] == "Pozo Jica D"


def test_fetch_stations_batches_object_ids_by_page_size(
    mocked_api: respx.MockRouter, register_entries
):
    entry = register_entries["dga"]
    page_size = entry.arcgis.page_size
    object_ids = list(range(page_size + 2))  # spans two batches
    _mock_dga_object_ids(mocked_api, object_ids)
    first_batch = [_esri_feature(cod_bna=str(i)) for i in range(page_size)]
    second_batch = [
        _esri_feature(cod_bna=str(page_size)),
        _esri_feature(cod_bna=str(page_size + 1)),
    ]
    batch_route = mocked_api.post(_DGA_URL)
    batch_route.side_effect = [
        httpx.Response(200, json={"features": first_batch}),
        httpx.Response(200, json={"features": second_batch}),
    ]

    frame = ArcGisFeatureServerAdapter(entry).fetch_stations(compartment="Q")

    assert batch_route.call_count == 2
    first_body = parse_qs(batch_route.calls[0].request.content.decode())
    assert len(first_body["objectIds"][0].split(",")) == page_size
    assert len(frame) == page_size + 2


def test_fetch_stations_offset_paging_unaffected_for_hidroweb(
    mocked_api: respx.MockRouter, register_entries
):
    # Regression guard: DGA's object_ids paging must not change HidroWeb's
    # default "offset" behavior.
    assert register_entries["hidroweb"].arcgis.paging == "offset"
    assert register_entries["dga"].arcgis.paging == "object_ids"


# Tested against the real LAWA (New Zealand) register entry -- our third
# arcgis_feature_server instance, and the one that needed outSR=4326,
# id/name stripping, and extra_endpoints (one shared schema federated
# across independently-hosted council servers).

_AKL_URL = (
    "https://mapspublic.aucklandcouncil.govt.nz/arcgis3/rest/services/"
    "NonCouncil/LAWA/MapServer/0/query"
)
_CAN_URL = "https://gis.ecan.govt.nz/arcgis/rest/services/emar/MapServer/1/query"


def _lawa_feature(site_id: str, lon: float = 174.8, lat: float = -36.9) -> dict:
    return {
        "attributes": {"SiteID": site_id, "Region": "Auckland", "Agency": "Auckland Council"},
        "geometry": {"x": lon, "y": lat},
    }


def test_fetch_stations_queries_every_endpoint_and_concatenates(
    mocked_api: respx.MockRouter, register_entries
):
    akl_route = mocked_api.get(_AKL_URL).mock(
        return_value=httpx.Response(200, json={"features": [_lawa_feature("Patumahoe")]})
    )
    can_route = mocked_api.get(_CAN_URL).mock(
        return_value=httpx.Response(200, json={"features": [_lawa_feature("217810")]})
    )

    frame = ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="Q")

    assert akl_route.called and can_route.called
    assert sorted(frame["source_id"]) == ["217810", "Patumahoe"]
    assert all(frame["source"] == "lawa")


def test_fetch_stations_requests_outsr_4326_on_every_endpoint(
    mocked_api: respx.MockRouter, register_entries
):
    empty = httpx.Response(200, json={"features": []})
    akl_route = mocked_api.get(_AKL_URL).mock(return_value=empty)
    can_route = mocked_api.get(_CAN_URL).mock(return_value=empty)

    ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="GW")

    assert dict(akl_route.calls[0].request.url.params)["outSR"] == "4326"
    assert dict(can_route.calls[0].request.url.params)["outSR"] == "4326"


def test_fetch_stations_strips_padded_id_and_name(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live on Canterbury: SiteID comes back fixed-width,
    # space-padded.
    mocked_api.get(_AKL_URL).mock(return_value=httpx.Response(200, json={"features": []}))
    mocked_api.get(_CAN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {
                        "attributes": {"SiteID": "217810              ", "Region": "Canterbury"},
                        "geometry": {"x": 171.8, "y": -42.8},
                    }
                ]
            },
        )
    )

    frame = ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="P")

    row = frame.iloc[0]
    assert row["source_id"] == "217810"
    assert row["name"] == "217810"


def test_fetch_stations_where_clause_matches_lawa_compartment(
    mocked_api: respx.MockRouter, register_entries
):
    empty = httpx.Response(200, json={"features": []})
    akl_route = mocked_api.get(_AKL_URL).mock(return_value=empty)
    mocked_api.get(_CAN_URL).mock(return_value=empty)

    ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="WQ")

    where = dict(akl_route.calls[0].request.url.params)["where"]
    assert where == "SWQuality='Yes' OR RWQuality='Yes' OR LWQuality='Yes'"


def test_fetch_stations_reads_elevation_and_catchment_area(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_AKL_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {
                        "attributes": {
                            "SiteID": "Patumahoe", "Elevation": 42.5, "CatchmentArea": 123.4,
                        },
                        "geometry": {"x": 174.8, "y": -36.9},
                    }
                ]
            },
        )
    )
    mocked_api.get(_CAN_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    frame = ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="Q")

    row = frame.iloc[0]
    assert row["elevation_m"] == 42.5
    assert row["catchment_area_km2"] == 123.4


def test_fetch_stations_first_obs_uses_per_compartment_field(
    mocked_api: respx.MockRouter, register_entries
):
    mocked_api.get(_AKL_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {
                        "attributes": {
                            "SiteID": "Patumahoe",
                            # Esri JSON Date fields are epoch ms, confirmed
                            # live -- 2001-05-01 / 1999-01-01 respectively.
                            "SWQuantityStart": 988675200000,
                            "GWLevelStart": 915148800000,
                        },
                        "geometry": {"x": 174.8, "y": -36.9},
                    }
                ]
            },
        )
    )
    mocked_api.get(_CAN_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    frame = ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="Q")

    # Q maps to SWQuantityStart, not GW's GWLevelStart.
    assert str(frame.iloc[0]["first_obs"].date()) == "2001-05-01"


def test_fetch_stations_wq_first_obs_takes_earliest_of_three_fields(
    mocked_api: respx.MockRouter, register_entries
):
    # Confirmed live on Canterbury: a handful of real sites flag more than
    # one WQ quality domain -- the earliest non-null start date wins.
    mocked_api.get(_AKL_URL).mock(return_value=httpx.Response(200, json={"features": []}))
    mocked_api.get(_CAN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {
                        "attributes": {
                            "SiteID": "217810",
                            # Esri JSON Date fields are epoch ms, confirmed
                            # live -- 2010-01-01 / 2005-06-15 respectively.
                            "SWQualityStart": 1262304000000,
                            "RWQualityStart": 1118793600000,
                            "LWQualityStart": None,
                        },
                        "geometry": {"x": 171.8, "y": -42.8},
                    }
                ]
            },
        )
    )

    frame = ArcGisFeatureServerAdapter(register_entries["lawa"]).fetch_stations(compartment="WQ")

    assert str(frame.iloc[0]["first_obs"].date()) == "2005-06-15"
