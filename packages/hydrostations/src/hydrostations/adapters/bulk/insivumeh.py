"""INSIVUMEH (Guatemala) adapter.

Guatemala's Instituto Nacional de Sismología, Vulcanología, Meteorología e
Hidrología publishes two genuinely different real networks, on two
genuinely different wire formats, both no-auth and confirmed live:

* Q -- a public Google My Maps KML export (`insivumeh.hydro_kml_url`):
  "Red de estaciones hidrológicas", 68 real river-gauge stations
  (`CODIGO`/`RÍO`/`CUENCA`/`LATITUD`/`LONGITUD` in each Placemark's
  `ExtendedData`), mixed with ~47 basin-outline polygons -- skipped here,
  same reasoning as SIEREM's `<BASIN>B.kml`. `CODIGO`/`ID` come back as
  Google Sheets' own float-formatted strings ("30101.0") -- stripped of
  the trailing ".0".
* P -- a static, server-rendered Folium map
  (`insivumeh.automatic_stations_url`): 216 automatic weather stations
  (Davis/ICC/other real operators, same "network aggregates third-party
  stations" shape as Paraguay's DMH), every one reporting rain (1h/24h)
  alongside temperature/wind. Real quirk, confirmed live: each marker's
  popup content isn't plain HTML in the page -- it's a
  `data:text/html;charset=utf-8;base64,...` iframe, one marker
  immediately followed by its own popup in document order (no shared id
  to join on), so markers and popups are paired positionally rather than
  by a key. No persistent station code exists in this popup at all --
  `name` is the only identifier (confirmed live: 215 of 216 are unique;
  the one real duplicate, "Concepción", is left as a visible duplicate
  `canonical_id` rather than fabricating uniqueness, same precedent as
  LAWA's SiteID/LawaSiteID duplicates). `Hora última lectura` is a bare
  time (no date) -- not enough to build a real `last_obs`, left null.

Neither endpoint has any server-side spatial filter -- both fetched
whole and filtered client-side via `BulkFileAdapter._filter_by_bbox()`.
Two fetch paths under one adapter rather than two register entries,
since it's genuinely one agency's one register entry with two
compartments on two formats -- the closest existing shape is OPW's two
endpoints, just with less in common between them than OPW's pair has.

No explicit open-data license statement found (INSIVUMEH's own site
footer carries the generic "Todos los derechos reservados"; Guatemala's
open-data portal was behind a Cloudflare challenge when checked) --
treated as open given the live map is public with no auth, citation
requested, same precedent as DGA/INA/DMH.
"""

from __future__ import annotations

import base64
import re
from xml.etree import ElementTree

import geopandas as gpd
import httpx

from hydrostations.adapters.base import BBox
from hydrostations.adapters.bulk.base import BulkFileAdapter
from hydrostations.schema import stations_frame_from_records

_KML_NS = "{http://www.opengis.net/kml/2.2}"
_FLOAT_STRING_RE = re.compile(r"^(-?\d+)\.0$")

_MARKER_RE = re.compile(r"var marker_[0-9a-f]+ = L\.marker\(\s*\[(-?[\d.]+),\s*(-?[\d.]+)\]")
_IFRAME_RE = re.compile(
    r'<iframe\s+src="data:text/html;charset=utf-8;base64,([A-Za-z0-9+/=]+)"'
)
_HEADER_RE = re.compile(r'<div class="header">([^<]*)</div>')
_FUENTE_RE = re.compile(r'<div class="fuente">\s*Fuente:\s*([^<]*)</div>')
_CARD_RE = re.compile(r"<h4>([^<]+)</h4>\s*<p>([^<]+)</p>")


def _clean_id(value: str | None) -> str | None:
    if value is None:
        return None
    match = _FLOAT_STRING_RE.match(value)
    return match.group(1) if match else value


class InsivumehAdapter(BulkFileAdapter):
    protocol = "insivumeh_mixed"

    def fetch_stations(
        self,
        *,
        bbox: BBox | None = None,
        compartment: str | None = None,
    ) -> gpd.GeoDataFrame:
        compartments = [compartment] if compartment else list(self.compartments)
        records = []
        for c in compartments:
            if c not in self.compartments:
                continue
            if c == "Q":
                records.extend(self._fetch_hydro())
            elif c == "P":
                records.extend(self._fetch_automatic())

        frame = stations_frame_from_records(records)
        return self._filter_by_bbox(frame, bbox)

    def _fetch_hydro(self) -> list[dict]:
        response = httpx.get(
            self.entry.insivumeh.hydro_kml_url, timeout=60.0, follow_redirects=True
        )
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)

        records = []
        for placemark in root.iter(f"{_KML_NS}Placemark"):
            point = placemark.find(f"{_KML_NS}Point/{_KML_NS}coordinates")
            if point is None or not point.text:
                continue  # basin-outline polygons carry no Point
            lon, lat, *_ = (float(v) for v in point.text.strip().split(","))

            data = {
                d.get("name"): (d.findtext(f"{_KML_NS}value") or "").strip()
                for d in placemark.findall(f"{_KML_NS}ExtendedData/{_KML_NS}Data")
            }
            station_id = _clean_id(data.get("CODIGO")) or _clean_id(data.get("ID"))
            if station_id is None:
                continue

            name_el = placemark.find(f"{_KML_NS}name")
            name = name_el.text.strip() if name_el is not None and name_el.text else None
            records.append(
                {
                    "source": self.source,
                    "source_class": self.source_class,
                    "source_id": station_id,
                    "name": name,
                    "lon": lon,
                    "lat": lat,
                    "compartment": "Q",
                    "variables": [],
                    "first_obs": None,
                    "last_obs": None,
                    "wsi": None,
                    "license": self.license,
                    "redistribution_ok": self.redistribution_ok,
                    "raw": data,
                }
            )
        return records

    def _fetch_automatic(self) -> list[dict]:
        response = httpx.get(
            self.entry.insivumeh.automatic_stations_url, timeout=60.0, follow_redirects=True
        )
        response.raise_for_status()
        html = response.text

        markers = [
            (m.start(), float(m.group(1)), float(m.group(2))) for m in _MARKER_RE.finditer(html)
        ]
        iframes = [(m.start(), m.group(1)) for m in _IFRAME_RE.finditer(html)]

        records = []
        for i, (mpos, lat, lon) in enumerate(markers):
            next_mpos = markers[i + 1][0] if i + 1 < len(markers) else len(html)
            # Markers and popups aren't joined by any shared id -- each
            # marker is immediately followed by its own popup in document
            # order, confirmed live, so pairing positionally is the real
            # (only) way to associate the two.
            match = next((ip for ip in iframes if mpos < ip[0] < next_mpos), None)
            if match is None:
                continue
            record = self._popup_to_record(match[1], lon, lat)
            if record is not None:
                records.append(record)
        return records

    def _popup_to_record(self, b64: str, lon: float, lat: float) -> dict | None:
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="ignore")
        except (ValueError, UnicodeDecodeError):
            return None
        name_match = _HEADER_RE.search(decoded)
        if name_match is None:
            return None
        name = name_match.group(1).strip()
        fuente_match = _FUENTE_RE.search(decoded)
        fields = dict(_CARD_RE.findall(decoded))
        return {
            "source": self.source,
            "source_class": self.source_class,
            "source_id": name,
            "name": name,
            "lon": lon,
            "lat": lat,
            "compartment": "P",
            "variables": ["Lluvia"] if any("Lluvia" in k for k in fields) else [],
            "first_obs": None,
            "last_obs": None,
            "wsi": None,
            "license": self.license,
            "redistribution_ok": self.redistribution_ok,
            "raw": {
                "fuente": fuente_match.group(1).strip() if fuente_match else None,
                **fields,
            },
        }
