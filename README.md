<img width="1248" height="832" alt="OpenMobility OS" src="https://github.com/user-attachments/assets/96b2105a-cbf2-4324-bbc0-2f86815f8ae6" />

# OpenMobility OS

**English** · [Deutsch](README.de.md)

**Version:** 0.59.4 (pre-release), see [CHANGELOG.md](CHANGELOG.md) ·
**License:** [GPL-3.0](LICENSE)

> The open, free, self-hostable operating system between open mobility data
> and political decisions. For any municipality. In any country.

OpenMobility OS (OMOS) turns open data about streets, crashes, transit and
parking into maps, proposals and figures a town can discuss. It shows where to
act first, what a rebuild would cost in space, and how sure anyone can be.

It is **not** a route planner. Reading needs no login; changing data needs an
admin token.

![Map of Utrecht: cyclist crashes as a heatmap over protected and painted bike lanes](docs/images/map-cycling-gaps.en.webp)

*Story view "Cycling gap analysis": where cyclist crashes cluster and where a
safe lane is missing. Data: © OpenStreetMap contributors; BRON, Rijkswaterstaat.*

## What you can do with it

- [Administration and planning](#administration-and-planning)
- [Local politics](#local-politics)
- [NGOs and residents](#ngos-and-residents)
- [Journalists and researchers](#journalists-and-researchers)

### Administration and planning

*"Which streets do we rebuild first, and where does the space come from?"*

- **Plan a target area.** Draw an area on the map and set a goal. OMOS ranks the
  street sections to rebuild, with the expected effect, its source and a range,
  and counts the parking spaces and traffic lanes it would take.
  [More](docs/AREA_TARGETS.md)
- **Get proposals from your own data.** Ten open rules look for gaps in bike
  lanes, crash hotspots, weak transit, school streets, heat, charging and
  under-served neighbourhoods.
- **Look up one street.** The street card shows cross-section, speed limit,
  crashes, walking, parking, cycling and the office usually responsible.
  [More](docs/STREET_CARD.md)
- **Connect your data in the browser.** Upload a file or link an open-data
  portal, geoservice or timetable. [All connectors](docs/CONNECTORS.md)
- **Export for the file.** With the admin token you can save measures, goals and
  data sources as PDF, CSV or JSON.

![Target area plan with expected outcome, space needed and proposed street sections](docs/images/target-area-plan.en.webp)

### Local politics

*"What should we decide first, and how do we explain it?"*

- **Compare priorities.** Sort the same measures by a different strategy: quick
  wins, Vision Zero, maximum climate effect or fair distribution.
- **See why a measure ranks where it does.** Nine dimensions, each with its
  value, reason and source. Fixed assumptions are marked as such.
- **Check goals.** The dashboard shows the current value, the target and how far
  apart they are.
- **Take it into the meeting.** Every measure has its own link. Maps open full
  screen and save as an image with legend and source.

For people killed or seriously injured, the only target OMOS accepts is zero.
[Why](docs/AREA_TARGETS.md#ethics-why-there-is-no-90--fewer-deaths-option)

![List of measures with priority, effort and evidence label](docs/images/measures.en.webp)

### NGOs and residents

*"What is wrong with my street, and who is in charge?"*

- **Tap your street** to see what is known about it and what is not. Share or
  print the card, and follow the link to report a problem if the city entered one.
- **See where crashes happen**, filtered by year, severity and people involved,
  as points, as a heatmap or per street.
- **Make parking visible.** Parked cars are drawn to scale along the kerb, so
  the space they take can be counted. The map shows how many fit, not how many
  are there now.
- **Rate walking.** Each street is *comfortable*, *usable*, *tight*, *hostile*
  or *not enough data*. [How it works](docs/PARKING_AND_WALKING.md)

![Street card for a residential street next to parked cars and walking quality on the map](docs/images/map-street-card.en.webp)

### Journalists and researchers

*"Can I quote this, and can I check it?"*

- **Know what a figure rests on.** Four words are used everywhere: *measured*,
  *modelled*, *example* or *unknown*. "Why?" opens sources, assumptions and limits.
- **Quote it.** Measures and street cards offer a ready-made citation. A measure
  resting on example data offers none, and a street card names the lines not to
  quote.
- **Download the data.** Any map layer as GeoJSON or CSV, with source and licence
  in the file.
- **Start from a question.** Seven story views combine layers for cycling gaps,
  school routes, traffic safety, heat, flooding, cool green space, and parking
  against walking. A view appears once its data is there.
- **Recalculate it.** Formulas and weights are on the methodology pages, the
  public API needs no key (`/api/v1/`), and the code is open.

![Measure page with priority score, evidence and scoring breakdown](docs/images/measure-detail.en.webp)

## Quickstart

You need [Docker](https://www.docker.com/products/docker-desktop) with Docker
Compose, and Python 3 for the one line that creates the passwords.

```bash
git clone https://github.com/richardkfm/openmobility-os.git
cd openmobility-os
cp .env.example .env
# Creates random values for SECRET_KEY and ADMIN_TOKEN
python3 -c "import secrets; print(f'\nSECRET_KEY={secrets.token_hex(50)}\nADMIN_TOKEN={secrets.token_hex(32)}')" >> .env
docker compose up --build
```

Open **http://localhost:8000/en/**. German is the default language; set
`DEFAULT_LOCALE=en` in `.env` to change that.

You will see four demo workspaces: **Leipzig**, **Utrecht**, **Musterstadt** and
**Muster-Landkreis**.

- **The first start takes a few minutes**, because it loads streets, bike
  network and green areas from OpenStreetMap. Later starts reuse them.
- **Crashes are example data at first** and labelled that way. For real ones, log
  in with the `ADMIN_TOKEN` from `.env` and sync the source *BRON* in Utrecht's
  data hub, or [add the Unfallatlas](docs/USER_GUIDE.md#adding-unfallatlas-accident-data)
  to a German workspace. Then press **Generate** on the measures page.
- **Add your own town** with "Add workspace" on the start page. Type its name and
  the map area is filled in.
- **Stop** with `Ctrl+C`. Your data stays until you run `docker compose down -v`.

> **Running it on a server?** Add its name or IP address to `ALLOWED_HOSTS` in
> `.env`, otherwise every page answers `400 Bad Request`.
> [Deployment guide](docs/DEPLOYMENT.md)

## Data sources

OMOS works with whatever a place has. OpenStreetMap covers the basics worldwide;
everything else is optional.

| Topic | Connectors |
|---|---|
| Any place | CSV, GeoJSON, OpenStreetMap (22 templates), manual entry |
| Crashes | Unfallatlas (Germany), BRON (Netherlands), any accident CSV, BikeMaps.org |
| Transit and sharing | GTFS timetables, GBFS for bikes, scooters and cars |
| Portals and geoservices | CKAN, WFS, REST/JSON, Mobilithek |
| Official German data | Charging points, air quality, climate stations, traffic counters, census grid |

Live transit delays (GTFS-RT) are planned, not available.
Details: [docs/CONNECTORS.md](docs/CONNECTORS.md)

## Who runs it

Set `DEPLOYMENT_MODE` in `.env`:

| Mode | For |
|---|---|
| `single-city` | One municipality with its own instance. Also set `DEFAULT_WORKSPACE_SLUG` |
| `multi-city` | A county, region or transport association hosting many places |
| `public-demo` | An open instance with example workspaces (default) |

The interface comes in German and English, with a light and a dark design. No
part depends on a paid service: map tiles, geocoding and the OpenStreetMap server
can all be replaced with your own.

**Built with** Django 5, PostGIS, HTMX, Alpine.js, Tailwind CSS and MapLibre.
Architecture and principles: [CLAUDE.md](CLAUDE.md)

## Documentation

| Guide | Content |
|---|---|
| [User guide](docs/USER_GUIDE.md) | Every page and every admin task |
| [Connectors](docs/CONNECTORS.md) | What each data source needs and delivers |
| [Target areas](docs/AREA_TARGETS.md) | Goals, space budget and the reasoning behind them |
| [Street card](docs/STREET_CARD.md) | The card, the four evidence words, responsible offices |
| [Parking and walking](docs/PARKING_AND_WALKING.md) | How parked cars and walking quality are calculated |
| [Shared mobility](docs/SHARED_MOBILITY.md) | Where shared vehicles run out, and when |
| [Deployment](docs/DEPLOYMENT.md) | Server, TLS, backups, map tiles, settings |

Each running instance also explains its formulas and sources under `/methodology/`.

## What comes next

- Live transit delays (GTFS-RT)
- Before/after slider for measures
- Feedback from residents on measures
- More languages

Full list: [ROADMAP.md](ROADMAP.md)

## Contributing

Municipalities, planners, developers, journalists and researchers are welcome.
Start with [CONTRIBUTING.md](CONTRIBUTING.md). Third-party licences are listed in
[NOTICE](NOTICE).
