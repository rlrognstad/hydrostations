import base64

import httpx
import respx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.insivumeh import InsivumehAdapter

_KML_URL = "https://www.google.com/maps/d/kml?mid=1B9nmMYNAzBw6_aYMoLeCTgulG6FxzOI&forcekml=1"
_AUTO_URL = "https://www.insivumeh.gob.gt/img/estaciones_automaticas_met/"


def _hydro_kml(*placemarks: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <Folder>
      <name>Vertiente del Pacífico</name>
      <Folder>
        <name>Cuencas</name>
        <Placemark>
          <name>Outline</name>
          <Polygon><outerBoundaryIs><LinearRing><coordinates>
            -91.0,15.0,0 -91.1,15.0,0 -91.1,15.1,0 -91.0,15.0,0
          </coordinates></LinearRing></outerBoundaryIs></Polygon>
        </Placemark>
      </Folder>
      <Folder>
        <name>Estaciones Hidrológicas - Pacífico.xlsx</name>
        {"".join(placemarks)}
      </Folder>
    </Folder>
  </Document>
</kml>"""


def _hydro_placemark(name: str, codigo: str, lon: float, lat: float, rio: str = "Rio Test") -> str:
    return f"""<Placemark>
      <name>{name}</name>
      <description>desc</description>
      <ExtendedData>
        <Data name="ID"><value>1.0</value></Data>
        <Data name="CODIGO"><value>{codigo}</value></Data>
        <Data name="RÍO"><value>{rio}</value></Data>
      </ExtendedData>
      <Point><coordinates>{lon},{lat},0</coordinates></Point>
    </Placemark>"""


def _popup_b64(name: str, fuente: str = "Davis", lluvia: bool = True) -> str:
    cards = (
        '<div class="card temp-card"><h4>Temperatura</h4><p>22.0 °C</p></div>'
        '<div class="card viento-card"><h4>Viento</h4><p>1.0 km/h</p></div>'
    )
    if lluvia:
        cards += (
            '<div class="card lluvia1h-card"><h4>Lluvia 1h</h4><p>0 mm</p></div>'
            '<div class="card lluvia24h-card"><h4>Lluvia 24h</h4><p>0 mm</p></div>'
        )
    html = (
        f'<html><body><div class="container">'
        f'<div class="header">{name}</div>'
        f'<div class="fuente">Fuente: {fuente}</div>'
        f'<div class="hora">Hora última lectura: 09:30</div>'
        f'<div class="grid">{cards}</div>'
        f"</div></body></html>"
    )
    return base64.b64encode(html.encode("utf-8")).decode("ascii")


def _automatic_page(*stations: tuple[str, float, float]) -> str:
    chunks = []
    for i, (name, lat, lon) in enumerate(stations):
        b64 = _popup_b64(name)
        chunks.append(
            f"""
            var marker_{i:032x} = L.marker(
                [{lat}, {lon}],
                {{}}
            ).addTo(cluster);
            var popup_{i:032x} = L.popup({{"maxWidth": "100%"}});
            var i_frame_{i:032x} = $(`<iframe
                src="data:text/html;charset=utf-8;base64,{b64}"
                width="300" height="180"></iframe>`)[0];
            popup_{i:032x}.setContent(i_frame_{i:032x});
            """
        )
    return "<html><body><script>" + "".join(chunks) + "</script></body></html>"


def test_fetch_stations_q_parses_hydro_kml_and_skips_polygons(
    mocked_api: respx.MockRouter, register_entries
):
    kml = _hydro_kml(_hydro_placemark("CUILCO", "30101.0", -91.95455, 15.40511))
    mocked_api.get(_KML_URL).mock(return_value=httpx.Response(200, content=kml.encode("utf-8")))

    frame = InsivumehAdapter(register_entries["insivumeh"]).fetch_stations(compartment="Q")

    assert len(frame) == 1
    row = frame.iloc[0]
    assert row["source"] == "insivumeh"
    assert row["source_id"] == "30101"  # trailing ".0" stripped
    assert row["canonical_id"] == "insivumeh:30101"
    assert row["name"] == "CUILCO"
    assert row["compartment"] == "Q"
    assert frame.geometry.iloc[0].x == -91.95455
    assert frame.geometry.iloc[0].y == 15.40511


def test_fetch_stations_p_pairs_markers_with_popups_positionally(
    mocked_api: respx.MockRouter, register_entries
):
    page = _automatic_page(("Antigua Guatemala", 14.5, -90.7), ("Coban", 15.5, -90.4))
    mocked_api.get(_AUTO_URL).mock(return_value=httpx.Response(200, text=page))

    frame = InsivumehAdapter(register_entries["insivumeh"]).fetch_stations(compartment="P")

    assert len(frame) == 2
    assert sorted(frame["source_id"]) == ["Antigua Guatemala", "Coban"]
    assert all(frame["compartment"] == "P")
    row = frame[frame["source_id"] == "Antigua Guatemala"].iloc[0]
    assert row["canonical_id"] == "insivumeh:Antigua Guatemala"
    assert row["variables"] == ["Lluvia"]
    assert row["raw"]["fuente"] == "Davis"
    assert frame.geometry[frame["source_id"] == "Antigua Guatemala"].iloc[0].x == -90.7
    assert frame.geometry[frame["source_id"] == "Antigua Guatemala"].iloc[0].y == 14.5


def test_fetch_stations_filters_by_bbox_client_side(
    mocked_api: respx.MockRouter, register_entries
):
    page = _automatic_page(("In", 14.5, -90.7), ("Out", 50.0, 50.0))
    mocked_api.get(_AUTO_URL).mock(return_value=httpx.Response(200, text=page))

    frame = InsivumehAdapter(register_entries["insivumeh"]).fetch_stations(
        compartment="P",
        bbox=BBox(min_lon=-92.5, min_lat=13.5, max_lon=-88.0, max_lat=17.9),
    )

    assert list(frame["source_id"]) == ["In"]


def test_fetch_stations_unsupported_compartment_skips_request(
    mocked_api: respx.MockRouter, register_entries
):
    # No route registered -- respx raises on any unmatched call.
    frame = InsivumehAdapter(register_entries["insivumeh"]).fetch_stations(compartment="GW")
    assert frame.empty
