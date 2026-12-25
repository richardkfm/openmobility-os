# Connectors and data sources

Every map layer, figure and proposal in OpenMobility OS starts with a data
source. A **connector** reads one kind of source and turns it into a layer. You
add sources in the data hub (`/<workspace>/data/`); the steps are in the
[user guide](USER_GUIDE.md#admin-data-hub-and-syncing-data).

You do not need all of them. A workspace becomes useful with OpenStreetMap and
one accident source.

## Contents

- [Works anywhere](#works-anywhere)
- [OpenStreetMap templates](#openstreetmap-templates)
- [Accidents](#accidents)
- [Public transport and shared mobility](#public-transport-and-shared-mobility)
- [Open-data portals and geoservices](#open-data-portals-and-geoservices)
- [National presets](#national-presets)
- [Population grid (Zensus 2022)](#population-grid-zensus-2022)
- [Survey results as goals](#survey-results-as-goals)
- [What is not supported yet](#what-is-not-supported-yet)

## Works anywhere

| Connector | Reads | You provide |
|---|---|---|
| **CSV** | Any table with coordinates or a WKT column | URL or file upload; coordinate columns are detected or mapped by hand |
| **GeoJSON** | Any GeoJSON feature collection | URL or file upload; optional renaming of properties |
| **OpenStreetMap** | Streets, bike network, stops, schools, parking, trees and more | A template; the area comes from the workspace |
| **Manual** | Features entered by hand, for places without open data | GeoJSON in the configuration |

Uploaded ZIP files are unpacked during the sync.

## OpenStreetMap templates

Data comes through the Overpass API. `OSM_OVERPASS_API` in `.env` selects the
server, including your own.

| Topic | Templates |
|---|---|
| Streets | `streets`, `streets_with_speed`, `car_lanes`, `obstacles` |
| Cycling | `bike_network`, `dedicated_bike_network` |
| Walking | `footways`, `pedestrian_crossings` |
| Parking | `parking`, `street_parking`, `parking_lots` |
| Public transport and charging | `transit_stops`, `ev_chargers_osm` |
| Daily life | `schools`, `kindergartens`, `hospitals`, `public_buildings`, `districts` |
| Climate | `trees`, `parks_and_green`, `water_bodies`, `sealed_surfaces` |

`custom` accepts an Overpass query of your own.

Five templates are heavy, because they load every street or car park in the area
with its full geometry: `street_parking`, `car_lanes`, `obstacles`,
`parking_lots` and `footways`. They are never synced for you. Sync them from the
data hub when you want the [parked cars, the walking
score](PARKING_AND_WALKING.md), the full [street card](STREET_CARD.md) or the
space budget of a [target area](AREA_TARGETS.md).

Speed limits are converted to a comparable figure whether they are tagged in
km/h, in mph or as a national zone such as `DE:urban`. The software does not
guess what a zone means; you set its value per workspace.

## Accidents

| Connector | Covers | Notes |
|---|---|---|
| **Unfallatlas** | Germany | National file from Destatis, cut to the workspace. `python manage.py seed_unfallatlas <slug>` loads it from the command line |
| **BRON** | Netherlands | No configuration. Does not say how serious an injury was, so those accidents have their own category |
| **Accident CSV** | Any country | You map the columns for severity, date and people involved |
| **BikeMaps.org** | Worldwide | Collisions and near misses reported by cyclists. Marked as public reports and never counted in the accident figures (CC BY 4.0) |

Details: [Unfallatlas](USER_GUIDE.md#adding-unfallatlas-accident-data),
[BRON](USER_GUIDE.md#adding-dutch-accident-data-bron).

## Public transport and shared mobility

- **GTFS (static)** reads a timetable ZIP and produces one of three layers:
  stops with average headway, night service and step-free access; routes; or the
  area within walking distance of a stop. The whole file is read into memory, so
  prefer a regional feed. The national Dutch feed (235 MB as a ZIP) that comes
  with the Utrecht demo needed more than 13 GB of memory in a test and did not
  finish.
- **GBFS** reads the feed of any bike, scooter, moped or car-sharing operator
  (versions 2 and 3). Record snapshots over time to see where vehicles run out,
  by hour, weekday and vehicle type. See [SHARED_MOBILITY.md](SHARED_MOBILITY.md).

## Open-data portals and geoservices

- **CKAN** loads a dataset from any CKAN portal, for example GovData, Leipzig,
  Berlin or the EU portal, and picks the best format on offer (GeoJSON or CSV).
- **OGC WFS** loads a layer from any WFS server, cut to the workspace and page by
  page. You can choose which fields to keep, which is how personal data stays out.
- **REST/JSON** reads a list of features from any JSON address. You state where
  the list and the coordinates are.
- **Mobilithek**, the German national access point for mobility data, loads
  GTFS, GeoJSON, JSON and CSV files. Its catalogue can be searched in the data
  hub or with `python manage.py browse_mobilithek --keyword GTFS --formats`.
  Offers that need a subscription work with an X.509 client certificate.

## National presets

Presets know the column names, encoding and coordinates of one official source.

| Preset | Content | You provide |
|---|---|---|
| **BNetzA** | Charging points in Germany | URL of the current CSV file |
| **UBA** | Air-quality stations in Germany | Nothing |
| **DWD** | Climate stations in Germany | URL of the station file |
| **BASt** | Permanent traffic counters in Germany | URL of the counter file |

Other countries are covered by the general connectors above. Presets for them are
welcome, see [CONTRIBUTING.md](../CONTRIBUTING.md).

## Population grid (Zensus 2022)

Reads the 100 m grid of the German census as CSV or ZIP and shows residents per
cell, including the share of children and of people aged 65 and over where the
file has those columns. The equity rule uses it to say how many people a proposal
would serve.

## Survey results as goals

`python manage.py import_kpis` reads survey files and writes the results into the
goals of matching workspaces:

- `adfc`: ADFC-Fahrradklima-Test, the German cycling satisfaction survey (grades 1 to 6)
- `mid`: Mobilität in Deutschland, shares of walking, cycling, public transport and car

## What is not supported yet

- Live delays (GTFS-RT)
- DATEX II, including the DATEX II offers on Mobilithek

See [ROADMAP.md](../ROADMAP.md).
