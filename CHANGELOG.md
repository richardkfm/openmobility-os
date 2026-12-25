# Changelog

All notable changes to OpenMobility OS will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **The README now starts with what you can do**, sorted by who you are:
  administration and planning, local politics, NGOs and residents, journalists
  and researchers. It has new screenshots with real Utrecht data.
- **The README is available in German** ([README.de.md](README.de.md)).
- New guide [docs/CONNECTORS.md](docs/CONNECTORS.md) lists every data source, what
  it needs and what is not supported yet.
- **Street card: tap a street and see everything known about it.** The card
  shows a cross-section drawn to scale, the speed limit, crashes, walking,
  kerbside parking, cycling, proposed measures and the office that is usually
  responsible. It covers only the tapped section, not the whole street of that
  name. Widths nobody has recorded are hatched and marked "?". Every card has
  its own address to share or print
  (`/<workspace>/streets/<OpenStreetMap id>/`) and opens on the map with
  `/<workspace>/map/?street=<id>`. See [docs/STREET_CARD.md](docs/STREET_CARD.md).
- **One line of evidence on every page.** *Measured*, *modelled*, *example* or
  *unknown* now stands next to the figures on the dashboard, measures, target
  areas, data hub, map and street card. "Why?" opens the sources, assumptions,
  limits and downloads. A result is only as good as its weakest input.
- **Cities can enter which office is responsible for which roads** (data hub →
  "Responsible offices"). Leipzig and Utrecht come with their official contact
  pages. Run `python manage.py seed_demo` to load them into an existing
  installation; entries edited by hand are kept.
- API: `/streets/<id>/` returns a street card (`?lang=en` for English texts),
  `/streets/nearest/` finds the street at a point, and workspaces, measures and
  map layers carry an `evidence_level`.
- **Every measure now shows what it was calculated from.** The page lists each
  dataset with source, licence and date, marks values that are fixed assumptions
  rather than results for this city, offers the underlying layers for download,
  and has a ready-made citation to copy.
- **Any map layer can be downloaded** as GeoJSON or CSV, with its source,
  licence and data status written into the file.
- **Dutch accident register (BRON).** A new connector reads police-recorded
  accidents for any Dutch municipality without configuration. Utrecht uses it
  instead of invented accidents: 23 fatal and 1,201 injury accidents in the map
  area for 2022–2024. BRON does not say how serious an injury was, so those
  accidents get their own category and are never passed off as minor or serious.
- **Leipzig's 26 permanent bicycle counters** are connected.
- **The map legend explains every colour**: accident severity, speed limits and
  the status of measures, and it says when a layer is example data. Exported
  images carry the place, the date, the active accident filter and a warning
  when example data is visible.
- **Goals know which way is better.** A new `direction` setting (`increase` or
  `decrease`) lets the dashboard say "Target met" or how far off it is.
- WFS sources can leave out fields (`keep_properties`), rename them and
  translate "unknown" codes.
- "Page not found" and "server error" pages in the platform's own design.
- **Vector basemaps from OpenFreeMap, chosen per mode by the operator.**
  `MAP_LIGHT_STYLE` (`raster` or `vector`) and `MAP_DARK_STYLE` (`vector`,
  `filter` or `raster`) in `.env` decide how the light and dark basemaps are
  drawn. Vector styles default to OpenFreeMap (positron for light, dark for
  dark): no API key, no registration, and self-hostable by pointing
  `MAP_VECTOR_STYLE_URL_LIGHT` / `MAP_VECTOR_STYLE_URL_DARK` at your own
  instance. Data layers, story views, saved views and PNG export work the same
  on both kinds of basemap, and the PNG credit line names the vector style's
  sources. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
- **Walking quality is now on the map.** A new **Walking quality** layer draws
  every street in one of five named bands — comfortable, usable, tight, hostile,
  or not enough data — with a popup that reads the rating out in words, says how
  safe and how comfortable the street is, and names every input the score could
  not see. **No number is drawn over a street**: the 0–100 values are an opt-in
  checkbox away and appear only in the popup, because a score printed on a map
  claims a precision the underlying survey data cannot carry.
- **Streets nobody has surveyed are drawn, in their own pale grey, with their
  own legend row.** Hiding them would let a city with no pedestrian data pass
  for a city with nothing wrong. A street whose rating rests on thin data, or on
  a pavement matched by nearness, is drawn faint — confidence you can see.
- **A second map mode colours each street by who gets its width**, from all
  parked cars to all pedestrian space, for the streets where both widths are
  actually recorded; the panel says what share of the network that is.
- **A "Parking vs walking" story view** brings both halves up together with the
  pedestrian layers underneath, so the cars a street stores can be read against
  what the same street is like on foot.
- New guide [docs/PARKING_AND_WALKING.md](docs/PARKING_AND_WALKING.md) covering
  both halves: what each layer claims, the ten factors and their weights, the
  class thresholds, the per-workspace overrides, the API and the limits.
- **Every street now carries a walking score.** A new
  `/api/v1/workspaces/<slug>/walkability/` endpoint rates each street
  *comfortable*, *usable*, *tight*, *hostile* or *not enough data*, from how
  separated the pavement is, how fast and how wide the traffic is, whether there
  are crossings to use, whether cars park on the kerb, and how wide, lit,
  step-free and well-surfaced the walk is. Each street comes back with the
  reading in words, how much of the picture is actually known, and a list naming
  every input the data could not speak to.
- **A factor nobody has surveyed is never scored as average.** It is dropped
  from the calculation and named on the street instead, and a street whose known
  inputs fall below the coverage threshold is reported as *not enough data*
  rather than being given a rating built on the remainder. The gap in the map is
  usually the most useful thing it can tell you.
- **A pavement mapped as its own line is matched to the street it belongs to**,
  so cities that map pedestrian space properly are no longer penalised for it.
  The match only runs where the street either points at a separate pavement or
  says nothing — a street surveyed as having *no* pavement is never overridden by
  a footway that happens to run nearby, and a street matched by proximity is
  marked as such and rated less confidently.
- **A street's width can be read as a split between parked cars and people on
  foot** via `?mode=space_split`, for the streets where both widths are actually
  recorded. The endpoint reports how much of the network that covers, so a
  sparse answer cannot pass for a complete one.
- **Every number behind the walking score, and behind the parked-car estimates,
  is now printed on the workspace's Methodology page** — the weights, the
  thresholds, the widths and the speeds — each one overridable per workspace.
  The parked-car figures had been overridable since they shipped but were never
  shown anywhere.
- Speed limits recorded as a national zone rather than a number stay unresolved
  unless a workspace supplies its own values, so an un-configured workspace
  reports those streets as unknown instead of assuming one country's rules.

### Changed
- **The different trust labels are gone.** "Data sufficiency", "confidence",
  "assumption", "snapshot" and "demo" badges are replaced by the four words
  above. A data source that has not delivered anything is now called "unknown"
  instead of "live".
- The general methodology page explains the four words too, and city
  methodology pages use them instead of "confidence" and "illustrative demo".
- **Pages resting on example data can no longer be cited with one click.**
  Target-area plans built on made-up crashes say so at the top.
- **Real and invented data are never mixed.** As soon as a real source has
  delivered records, example data of the same kind disappears from the map and
  from every figure. Measures that rest on example data say so and are rated
  "low confidence". **After updating, sync your sources and press
  "↻ Generate" once**, so that stored measures are recalculated.
- **"Protected bike lanes on main corridors" now looks at where bike lanes
  are.** It used to compare two totals and call every main street uncovered. It
  now checks each street for a mapped bike lane within 20 m: for Utrecht 695 of
  2,511 main-street segments instead of all of them.
- **Walking quality uses blue to brown instead of green to red**, so that it can
  be read with a colour-vision deficiency, with a separate set for dark maps.
- A street is only called *comfortable* to walk along when the data shows that
  people on foot are separated from traffic.
- Measures entered by the city and measures suggested by the software are
  labelled differently. The number in the list is now named: priority.
- Stricter admin sign-in: a session ends when `ADMIN_TOKEN` changes. Admins have
  to sign in once after this update.
- **Parked cars are now drawn as bands of cars at true scale, not as thinned
  symbols.** Every kerb with parking is lined with cars bumper to bumper — one
  car per space, as long and as wide as the workspace's own bay standard says —
  and every car park is filled with rows of them. The old one-symbol-per-car
  layer was capped at 20,000 symbols, so in a city-sized workspace each tiny
  icon stood for six cars and the map looked nearly empty; the bands show every
  space, from the whole-city view (where each street becomes a solid line of
  cars) down to a single kerb (where the cars can be told apart). Cars follow
  how they are parked — parallel, angled, or nose-in — and sit on the side of the
  street they are recorded on. Surveyed cars stay solid; modelled cars are a
  dashed hull with a pale wash, so a street nobody has surveyed is still visibly
  lined with cars but never mistaken for a surveyed one.
- **The parked-car layer loads once and stays fast however big the city.** It
  now asks the server for one feature per street and per car park instead of one
  point per car, so there is nothing to thin, nothing to refetch when zooming,
  and a response that is a fraction of the size. Clicking a band reports the
  whole kerb: how many spaces, on what basis, how the cars sit, and the density
  per 100 m.
- `/api/v1/workspaces/<slug>/parked-cars/?format=density` now carries each
  kerb's `side` and `orientation` and a `drawing` block naming the bay geometry
  the bands are scaled to. `format=symbols` is unchanged and still available.
- **Restarting the server no longer re-downloads map data it already has.**
  Demo seeding runs on every container start, and it used to re-fetch every
  OpenStreetMap layer each time. A restart therefore spent minutes on network
  calls before the site came back up, and the repeated requests were often
  throttled or timed out — emptying layers that had loaded perfectly well the
  first time. Layers already stored are now left alone, and a layer holding
  nothing is still retried. Locally shipped demo data is still reloaded every
  time, so an upgrade picks up corrected demo files. Run
  `seed_demo --resync` to refresh the OpenStreetMap layers on purpose.

### Fixed
- The target-area page no longer says "per year" twice in the note on how many
  crashes remain after the plan.
- The contributor guide now asks for both READMEs, English and German, to be
  updated together.
- The documentation no longer says that DATEX II and GTFS-RT feeds from
  Mobilithek can be read, or that the German charging, climate and traffic-count
  presets work without a file address. The quickstart now says that crashes are
  example data at first and where the English pages are.
- **National timetables no longer exhaust the server's memory.** Syncing the
  Dutch GTFS feed for Utrecht used more than 13 GB and was killed; it now takes
  about 160 MB. The results are unchanged. Testing a GTFS source with "Test
  connection" now previews stops and routes from your own area.
- **The German target-area page is fully in German.** The note on parking spaces,
  the rules applied, the effect factors and the obstacles were still shown in
  English or as internal names. English pages show readable names too.
- The roadmap no longer lists finished work as open: climate layers, PDF and CSV
  export, workspace comparison and the health page.
- The methodology page no longer lists the CKAN, WFS and REST connectors as
  "planned"; they have been available for a while.
- **Goals to reduce something were shown the wrong way round.** Traffic deaths
  or car traffic above the target could appear as nearly achieved.
- **Vision Zero figures corrected from official statistics**: 8 deaths in
  Leipzig in 2025 (previously shown: 6) and 7 fatal accidents in Utrecht in 2024
  (previously: 4).
- **Large layers from Dutch and other map servers were cut off without a word.**
  All pages are now read, and a warning appears if something is still missing.
- **The German charging register, the census grid and the air-quality stations
  import again.** The first two had delivered nothing in their current format,
  the third listed stations closed long ago.
- Overpass queries that the server aborted are reported as failed instead of
  overwriting the map with an incomplete result. A sync that returns nothing is
  reported as a warning, not a success.
- Average headways are calculated for one weekday rather than across all service
  days, and stops outside the municipality are left out. **Sync transit sources
  again** to get the corrected values.
- Unknown values no longer appear as zero: night service, step-free stops and
  scores of districts without measures.
- The bicycle-accident reports from BikeMaps.org import again. They are marked as
  reports from the public and not counted in the accident figures.
- On the map, streets are no longer filled in as if they were areas, points stay
  visible above lines, server errors are no longer shown as "no data", and stray
  developer notes are gone.
- **The interface is fully translated into German.** 526 texts were missing or
  outdated.
- Text contrast, keyboard use, screen-reader labels, tables on phones and
  dark-mode colours in many places.
- **The dark map shows a map again instead of "API KEY REQUIRED" tiles.** The
  dark basemap came from CARTO, which now requires an API key and sends a
  watermark tile to every map without one. Dark mode now uses OpenFreeMap's
  dark vector style, which needs no key. If that style can't be loaded, the
  map darkens the regular OpenStreetMap tiles in the browser instead.
  Installations whose `.env` still sets the old CARTO dark URL switch over
  automatically; one that sets its own `MAP_TILE_URL_DARK` keeps using it.
- **Tile URLs with more than one query parameter work.** An `&` in
  `MAP_TILE_URL`, `MAP_TILE_URL_DARK` or `MAP_TILE_URL_SATELLITE` (for example
  an API key followed by a language) reached the map as `&amp;`, breaking
  every parameter after the first.
- **The test suite actually runs now.** `python manage.py test` from the
  repository root discovered no tests at all and exited successfully, so every
  CI run reported a green test step while executing nothing — roughly 600 tests
  across 14 files had never run once. Discovery now starts at `backend/`, where
  the apps live, so the command CONTRIBUTING.md asks contributors to run before
  every commit does what it claims.

- Saved views no longer lose the **Parked cars** and **Availability gaps**
  overlays. Loading a view restored them on the map but left their checkboxes
  unticked and their data unloaded, so the panel and the map disagreed.
- **The pedestrian crossings layer synced nothing.** Its OpenStreetMap query
  asked for tags without coordinates, so every crossing it found was thrown away
  before it reached the map. The layer had looked healthy and stored an empty
  set. It now returns the crossings it finds, each one carrying whether it is
  signalised, whether it is marked, whether the kerb is dropped and whether it
  has tactile paving.
- **Speed limits were unreadable outside a handful of countries.** A street
  tagged `20 mph` or `DE:urban` fell through to "unknown" and drew grey, so the
  speed-limit map was quietly blank for every city that does not tag a bare
  number in km/h. Limits are now parsed once into a comparable figure, with mph
  converted. Two cases still carry no number on purpose: an unrestricted road,
  because calling it 0 km/h would rank an autobahn as the calmest street in
  town, and a national zone such as `DE:urban`, because what *urban* means is a
  question of local law — the zone is kept and your workspace supplies the
  number, rather than the software assuming one country's rules apply
  everywhere.
- **A street whose pavement is mapped separately was recorded as having no
  pavement.** OpenStreetMap writes `sidewalk=separate` to say "the footway is
  here, drawn as its own line". That was being read as a survey finding no
  footway at all — which would have condemned exactly the cities that map
  pedestrian space best. It now reads as what it is: a pointer, not a verdict.
- Physical obstacles that block a person on foot but not a cyclist — kissing
  gates and stiles — are now labelled as affecting walking, a category the
  documentation has described since it was written but nothing ever produced.

### Security
- The admin token is compared in constant time, sign-in links can no longer
  redirect to other websites, and the session identifier changes at sign-in.
- Only admins can change the address the data catalogue is fetched from. Before,
  any visitor could make the server request arbitrary addresses.
- API keys and passwords in a source's configuration are no longer shown on
  public pages. **If you stored keys in a source on a public installation,
  replace them.**
- Updated Django and other libraries to versions with current security fixes.

### Added
- **The map can now fill the city with the cars it stores.** A new "Parked cars
  (estimated)" layer turns kerbside parking and off-street car parks into
  individual car symbols, so the space given over to cars at rest is something
  you can count rather than something you assert.

  A survey and a guess never look alike on it. Where OpenStreetMap records
  parking, the cars are drawn solid and counted as *surveyed*. Where it says
  nothing about a residential street, they are drawn as a dashed outline and
  counted separately as *modelled* — and a street that was surveyed and found to
  have no parking is left empty, because evidence beats an assumption. You can
  show either half on its own, and filter car parks by who may use them.

  Zoom out far enough and the individual symbols give way to a density view
  drawn on the kerbs and footprints the estimate came from, rather than a grid
  that belongs to neither. Where a city holds more cars than a browser can draw,
  the layer thins itself and says in the panel how many cars each remaining
  symbol stands for.

  It reports **capacity, not occupancy**: how many cars fit, not how many are
  parked right now. Every number behind it — bay length, square metres per space
  in a car park, how much of a kerb driveways and junctions eat, which street
  classes get a modelled kerb — is listed with its assumptions and can be
  replaced with your own jurisdiction's standard, and the shared bay geometry is
  the same one the rebuild plans price parking removal with, so one design
  standard drives both.
- **Sidewalks, footpaths and off-street car parks can now be put on the map.**
  Two new OpenStreetMap layers: `footways` collects pedestrian space under both
  of the ways OSM records it — a footway mapped as its own line, and a
  `sidewalk` tag carried on the street itself — because which one a city uses is
  a local habit, and reading only one of them would leave half the world's
  cities looking as though nobody walks there. `parking_lots` collects car parks
  with their footprint, so a lot's area is known rather than just its location;
  the existing lighter `parking` layer is unchanged for anyone who only wants a
  pin. Pedestrian crossings, which could already be pulled in, now have a proper
  layer name instead of showing up as "Custom".

  Both new layers are heavy — they pull every car park, and every street
  carrying a sidewalk tag, with full geometry — so nothing syncs them on your
  behalf. Add them from the data hub when you want them.

  Where OSM says a street was surveyed and has **no** pavement, that is recorded
  as a finding in its own right, kept apart from a street nobody has mapped yet.
  The two look the same on a blank map and mean opposite things, and a later
  walkability reading that ran them together would mark most of an unmapped city
  as hostile on no evidence at all. For the same reason a pavement's width is
  only ever reported when OSM states it: unlike a carriageway, there is nothing
  sensible to infer it from, so the platform says it does not know.

### Changed
- **Pages and map data now travel compressed.** Responses are gzipped, which
  matters most for the map: a city-sized workspace's parked-car layer is several
  megabytes of very repetitive GeoJSON, and compression takes it to a few
  percent of that. Nothing to configure — it applies to every response, and
  self-hosters behind their own reverse proxy lose nothing by having it on in
  both places.
- **A geographic mismatch in an accident import is now an error, not a
  warning.** When clipping an Unfallatlas file to the workspace left *no* rows
  at all, the connector used to import the whole file instead and note it in a
  warning line — so a wrong workspace polygon, or a file covering a different
  region, produced a green sync. What the operator got was a workspace full of
  another area's accidents, a map that could not show any of them because they
  lay outside its viewport, and a layer large enough to break the request that
  fetched it. The sync now stops and prints the workspace bounds next to the
  area the file actually covers, so the mismatch is visible in one line. A
  deliberate whole-file import is unchanged: set `"clip_to_workspace": false`.
  The "Test connection" panel says the same thing before you sync.

### Fixed
- **Contributor comments no longer leak onto the page.** Five notes meant for
  people reading the source were rendering as visible text — under "Show target
  areas" and in the Vision Zero part of the target form on the map, on the
  methodology page, on the data-source provenance badge, in the connector
  catalogue browser, and in the "Test connection" panel.

### Fixed
- **The map no longer downloads every layer before you ask for one.** Layer data
  is now fetched the first time a layer is switched on. Previously every layer in
  the workspace was requested on page load, whether or not anyone had ticked it —
  on a city-sized workspace that meant tens of megabytes per map view. On a slow
  connection the largest responses were still being sent when the server gave up
  on them, so the accident and street layers silently failed while the small ones
  came through, leaving a map that looked fine but was missing its data.
- **A layer that fails to load now says so.** Its row in the layer list shows a
  "not loaded" marker instead of leaving an empty map that reads as "nothing
  here". Switching the layer off and on retries it.
- **Large layers no longer take the server down with them.** A worker was being
  killed 30 seconds into sending a large response, which broke the transfer and
  blocked every other request behind it. The timeout is raised and requests are
  served with threads, so one slow download no longer stalls the site.
- **Street-space layers are no longer switched on behind your back.** Kerbside
  parking, traffic lanes and obstacles are the heaviest layers a workspace
  carries; showing target areas or drawing one used to enable all three
  automatically. The target-area panel now offers them as a button instead.
- **Demo seeding no longer syncs the street-space layers on every start.** Three
  of the heaviest Overpass queries in the catalogue ran on every container boot.
  Seed them on demand when an area plan needs them.

### Added
- **Target areas — set a goal for a part of the city and get a costed plan** —
  the step after a story view. Draw an area on the map (or adopt the shape of a
  district or any other polygon already on it), attach a goal such as "no more
  cyclists killed or seriously injured here", and OpenMobility OS works out which
  streets to rebuild, in what order, and how much harm is still expected once the
  whole plan is built. Every segment shows its expected effect as a range with a
  source link, and the plan states the residual as a number of people rather than
  as a percentage. Available at `/<workspace>/areas/` and as
  `GET /api/v1/workspaces/<slug>/focus-areas/` plus
  `.../focus-areas/<area>/plan/`. See `docs/AREA_TARGETS.md`.
- **Plans say where the space comes from** — a protected cycle lane costs parking
  or a traffic lane, and the plan now says which. Each proposed segment reports
  the width it needs against the width available, the approximate number of
  parking spaces that would go, how many motor-traffic lanes would be
  reallocated, and the recorded obstacles (tram rails, bridges, level crossings)
  in the way. Where the source data states no width, the plan says "check on
  site" instead of estimating one.
- **Three new map layers for street space** — kerbside parking (`street_parking`),
  motor-traffic lanes and carriageway widths (`car_lanes`), and physical
  obstacles (`obstacles`), each with a new OpenStreetMap connector template, so
  any workspace can pull them. They switch on automatically while a plan is on
  screen, so the trade-off is visible on the map and not only in a table.
- **Targets for people killed or seriously injured are always zero.** A goal of
  "90 % fewer road deaths" declares the remaining deaths acceptable, so
  OpenMobility OS does not offer a percentage target for those indicators and
  cannot store one. Where a plan does not reach zero it reports how many people
  are still expected to be harmed, marked as an open task rather than a result —
  and segments where someone was killed or seriously injured are always ranked
  ahead of higher-volume slight-injury segments, whatever the case counts.
- **Feasibility and political-viability scores are now computed** for area
  measures instead of being fixed values, based on how much parking and how many
  lanes the rebuild would actually cost.
- **New methodology section** listing every effect factor in use with its range,
  confidence and source, plus the street-space assumptions behind the parking and
  width figures — both overridable per workspace without forking the code.

### Fixed
- **Drawing a target area no longer leaves a stray corner.** The second half of
  the closing double-click was landing on the map as an extra corner, so the
  finished area ended in a spike back to it. The area can now also be closed by
  clicking the first corner again, by pressing `Enter`, or with a **Close area**
  button that appears once three corners are set; `Backspace` removes the last
  corner and `Esc` cancels. Corners are drawn as dots while placing them, with
  the first one highlighted as the click target for closing.
- **Kerbside parking no longer appears on nearly every street.** OSM parking
  tags also record streets that were surveyed and have *no* parking. Those were
  drawn exactly like real parking. They are still kept — a surveyed "none" says
  more than silence — but only actual kerbside parking is now drawn in the
  layer's colour, thickened by the parking layout, while a surveyed "none" shows
  as a thin grey hairline.
- **The obstacles layer is no longer mostly fences.** It was collecting every
  `barrier` in OpenStreetMap, including garden fences, walls, hedges and kerbs,
  which buried the ones that actually decide whether a cycle lane can be built.
  It now collects tram rails, level crossings, kerbside bus stops, bridges,
  tunnels, construction and route-blocking barriers such as bollards, chicanes
  and gates. Re-sync the layer to pick up the narrower selection.

### Added
- **Built-in scheduled snapshot collector** — an opt-in `snapshots` service in
  `docker-compose.yml` collects shared-mobility availability history
  automatically. Start it with `docker compose --profile snapshots up -d`
  (plain `docker compose up` is unchanged); tune the cadence and retention with
  the new `SNAPSHOT_INTERVAL_SECONDS` and `SNAPSHOT_PRUNE_DAYS` settings. The
  docs also show a host-cron alternative.
- **Availability gaps as a map overlay** — the shared-mobility gap analysis is
  now visible directly on the map: a new "Availability gaps" toggle colours the
  area from green ("always available") to red ("usually empty"), with controls
  for the time window, time of day (e.g. morning peak), weekday (e.g. weekdays
  only), and vehicle type (bikes / scooters / cars). Hovering a cell shows how
  often it runs empty plus average and peak availability.
- **One-click snapshot collection** — each shared-mobility data source now has
  a "Collect snapshot now" button (and a running snapshot count) in the data
  hub, so you can start building availability history without first setting up
  the scheduled `collect_mobility_snapshots` command.

- **Shared-mobility availability gap analysis over time** — because GBFS feeds
  only show the live state, OpenMobility OS can now record shared-mobility
  snapshots on a schedule (a new `collect_mobility_snapshots` command meant for
  cron — no external service needed) and aggregate them into a map grid that
  shows where bikes, scooters or cars are *reliably* available versus where the
  persistent pick-up gaps are. The analysis is filterable by time window, hour
  of day, weekday, and form factor (e.g. "where do free cars run out on weekday
  mornings over the last month?"), served at
  `GET /api/v1/workspaces/<slug>/shared-mobility-gaps/`. Each grid cell reports
  an availability rate and a `gap_rate` — the headline signal for where more
  vehicles or rebalancing are needed. See `docs/SHARED_MOBILITY.md`.
- **Shared-mobility data via GBFS** — a new connector reads any operator's
  GBFS auto-discovery feed (the open standard published by nextbike, e-scooter
  and car-sharing fleets) and maps it as two new layer kinds: **shared
  mobility — available vehicles** (free-floating bikes, scooters or cars, with
  form factor and propulsion type) and **shared mobility — stations** (docking
  hubs with capacity, available vehicles, free docks and an availability
  ratio). Built for planners, not riders: switch a layer to Heatmap mode to
  see where shared vehicles cluster and where the coverage gaps are — the
  places that may need more vehicles or rebalancing. Supports GBFS v2 and v3.
- **Leipzig demo ships a live shared-bike feed** — the nextbike Leipzig GBFS
  feed is wired in (synced on demand in the data hub) as both a vehicles layer
  and a stations layer, so the bike-share network is visible on the map.
- **Data-provenance labels everywhere** — every data source now declares whether
  it is a **live source**, an **official snapshot**, or **illustrative demo**
  data. The signal is shown to the public, not just operators: the workspace
  dashboard carries a "Data basis" summary, the map layer list flags any layer
  that is demo or snapshot, and the methodology page labels each source and warns
  when a workspace still leans on placeholder data. This makes it obvious at a
  glance when a number is real versus when it is an example.
- **Leipzig demo ships a live air-quality source** — the Umweltbundesamt (UBA)
  air-quality station feed is now wired in (synced on demand in the data hub),
  replacing the previous gap with a real, authoritative source.
- **Utrecht demo ships real public-transit data** — the Netherlands-wide OVapi
  GTFS feed is now configured (stops, routes, and coverage), so Utrecht's transit
  layers come from real schedules rather than OpenStreetMap stops alone.
- **Climate-readiness data and story views for cities** — OpenMobility OS can
  now map the layers that matter for extreme heat, drought and flooding:
  street trees, green areas and parks, water bodies and retention, sealed
  (impervious) surfaces, heat / fresh-air corridors, plus two new layer kinds
  for **flood hazard zones** and **drought / heat-stress areas**.
- **Three climate story views** — one-click presets for planners and
  journalists: *Urban heat & shade* (sealed surfaces and heat corridors against
  green cover and trees), *Flood & water resilience* (water and flood hazard
  against sealed ground), and *Cooling green network* (parks, trees and
  fresh-air corridors relative to where people live). Each view only appears
  when the workspace has the data to render it.
- **New OpenStreetMap connector templates** for water bodies / retention areas
  and an impervious-surface proxy, so any workspace can pull these layers
  straight from OSM.
- **Heat-vulnerability measure** — the scoring engine now flags neighborhoods
  with lots of sealed surface and little green cover and proposes depaving and
  greening, with a transparent climate score that exposes its inputs, sources
  (OSM, and DWD where available) and confidence.
- **Leipzig demo** now ships climate data sources out of the box (OSM trees,
  green, water and sealed surfaces, real Saxony LfULG flood zones, and
  natural-shaped heat / fresh-air corridors), with ready-to-enable configs for
  other official sources (the Leipzig tree cadastre on opendata.leipzig.de and
  DWD heat indices) and a tree-canopy goal.
- **Flood hazard zones now show real geometry** — the Leipzig demo ships a
  vendored snapshot of Saxony's official LfULG statutory flood zones (Weiße
  Elster, Pleiße, Parthe, Luppe/Lober) instead of placeholder rectangles, and
  it renders fully offline. The live LfULG WFS is wired and documented so an
  operator can re-sync the authoritative data.
- **Heat islands and fresh-air corridors are now told apart on the map** — the
  heat / fresh-air corridor layer draws heat islands in a warm colour and
  fresh-air / ventilation corridors in a cool colour, both shown in the legend,
  so a problem zone reads differently from a climate asset.
- **WFS connector axis-order option** (`bbox_axis_order`) for EPSG:4326 services
  that expect lat/lon bounding boxes (many ArcGIS / state geoportals, including
  Saxony's), so their bbox filter returns features instead of nothing.
- **Workspace configs can load a layer's GeoJSON from a sibling file** via
  `feature_collection_file`, keeping large vendored datasets out of the YAML.
- **The involved-mode filter now applies to the accident heatmap** — you can
  render a cyclist-only (or pedestrian-only, etc.) crash heatmap, not just in
  the Circles view. The Involved modes checkboxes are active in every accident
  view now.
- **The workspace menu bar now highlights the current page** — Dashboard, Map,
  Measures, Data hub, and Methodology show an underline and darker label while
  you are on them (detail pages count toward their section).
- **Dotted line display mode** for line layers (streets, speed-limit streets,
  bike networks, transit routes) — pick "Dotted lines" from a layer's display
  options (the gear icon) alongside Normal and Thick, so two overlapping lines
  on the map are easier to tell apart. The legend swatch follows the chosen
  style too.
- **The map now shows a loading indicator while layer data downloads** — a small
  "Loading map data…" pill appears while the map is still fetching its layers, so
  it is clear the wait is worth it on large workspaces (and that a Story view you
  click early will fill in as the data arrives).

### Changed
- **Clearer remote-deployment guidance** — the quickstart and `.env.example`
  now warn that the default `ALLOWED_HOSTS` works for `localhost` only; when you
  deploy to a real server you must add its domain or IP, otherwise Django
  returns a bare **`400 Bad Request`** (`DisallowedHost`). The note also points
  HTTPS deployers at `CSRF_TRUSTED_ORIGINS`.
- **Slimmed-down README** — the long "Using the Platform" and "Production
  Deployment" sections moved into dedicated guides (`docs/USER_GUIDE.md`,
  `docs/DEPLOYMENT.md`), leaving a scannable README with summaries and links.
  The stale version badge was also corrected. Longer documentation now lives in
  external `docs/*.md` files by convention.
- **Demo accident and heat-corridor layers are now clearly marked as
  illustrative**, and Leipzig's official flood snapshot is marked as a snapshot,
  so visitors are never shown placeholder data without knowing it.
- **Measure scores show a styled confidence badge** (low / medium / high) on the
  measure detail page instead of plain grey text.
- **Story views now show accidents as a heatmap** — all three presets (Cycling
  gap analysis, Safe routes to school, Traffic safety overview) display crashes
  as a density heatmap over the last three years. "Cycling gap analysis" in
  particular now reliably shows the cyclist-crash heatmap together with the
  dedicated/painted bike lanes; previously it used the density-lines view,
  which rendered nothing without a separate streets layer.
- **"Save PNG" now produces a publication-ready image** — the export includes
  the on-screen legend (bottom-left) and the basemap attribution
  (bottom-right), so a shared or printed map keeps its key and credits.
- **Story views always present their layers in the standard look** — a layer
  you had switched to a custom display mode (e.g. schools as a heatmap) no
  longer overrides the curated preset; activating a story view resets the
  included layers' display mode to their default.
- **On phones and small screens the Story views and Layers panels start
  collapsed**, so the map is visible without scrolling; tap a panel header to
  expand it.
- The per-layer display-options button (the gear next to each layer) is darker
  and easier to spot.

### Fixed
- **The About page now lines up with the rest of the site** — it was rendered in
  a narrower column than the home page and every workspace page, so its content
  visibly stepped in from the edges. It now uses the same page width as the home
  page, so navigating between pages no longer shifts the content sideways.
- **Story views now show the accident heatmap on first sight** — opening "Cycling
  gap analysis" (or any heatmap preset) immediately renders the crash heatmap
  instead of accident dots; you no longer have to re-click Heatmap because the
  accident data was still loading at the moment you opened the view.
- **Story views now populate even when opened while the map is still loading** —
  clicking a Story view before its layer data has finished downloading no longer
  leaves the map empty; the layers now fill in as their data arrives, so the
  first view you open behaves like every later one.
- **Accident data-sufficiency coverage is no longer inflated by gap years** — a
  workspace with accident records in, say, 2020 and 2023 but none in
  2021–2022 now has its expected-record baseline computed over the full
  4-year span instead of just the 2 years that have data, so the "good /
  thin / placeholder" rating on the dashboard reflects real coverage.
- **The accident heatmap no longer fades out when you zoom in** — its intensity
  keeps ramping past street level and the bloom radius is eased back, so crash
  clusters stay clearly visible (and a touch warmer) instead of washing out at
  high zoom.
- **The "Reading the map" story banner now clears when you change the map
  manually** — toggling layers, measures, district scores, or the accident
  view while a story view is active dismisses the banner instead of letting it
  describe a map that no longer matches. Your manual changes are kept.
- **Saved views now restore the accident view mode consistently** — loading a
  saved view keeps the Circles / Heatmap / Density buttons and the map legend
  in sync with what the map actually shows, and re-fetches the density-line
  data when the saved view used the Density view.
- **Clearing a story view resets the accident view-mode buttons** — they now
  follow the restored map instead of staying on the story's mode.
- **"Focus this layer" now also dims the Measures overlay and the District
  scores choropleth**, so the focused layer truly stands out.

### Added
- **Full-screen map mode** — a new button on the map (below the base-map
  switcher) expands the map, its on-map controls, and the legend to fill the
  whole screen — ideal for presentations and council meetings. Exit with the
  button or the Escape key. Works in every browser, including those without
  native full-screen support (e.g. iPhone Safari) via a built-in fallback.
- **The new-workspace wizard finds your coordinates for you** — instead of
  looking up and typing four bounding-box numbers, type a city, town,
  municipality, or region name and the wizard geocodes it via OpenStreetMap
  (Nominatim), filling in the bounding box and country automatically. When a
  search matches several places you pick from a list; you can still adjust any
  field by hand. The geocoder endpoint is configurable via `OSM_NOMINATIM_API`
  so you can point it at your own Nominatim instance for self-contained hosting.
- **One-click copy on the About page quickstart** — the self-hosting commands
  now live in a terminal-style box with a "Copy" button, so you can grab the
  whole `git clone … docker compose up` sequence in a single click.

### Changed
- **Redesigned the About page** — clearer, more engaging copy explaining what
  OpenMobility OS is (and what it is not), the audiences it serves, the three
  deployment modes as cards, and the six project principles as illustrated
  cards. The page now reads as an at-a-glance overview rather than a wall of
  text.
- Removed a stray developer comment from the About page self-hosting box
  (no change to the page itself).

### Added
- **Per-layer display modes** — each layer now has display options: point layers
  switch between dots, place icons, and a density heatmap; line layers between
  normal and thick; area layers between filled and outline-only. Modes are
  remembered per layer in the browser.
- **Per-layer opacity and a focus mode** — fade an individual layer with an
  opacity slider, or use "Focus this layer" to dim every other layer so one
  stands out.
- **Two new story views** — *Safe routes to school* (schools against nearby
  crashes and posted speed limits) and *Traffic safety overview* (city-wide
  accident density with speed limits and traffic counts), alongside the existing
  Cycling gap analysis. Each view only appears when the workspace has the data
  it needs.
- **The interface is now fully available in German** — every menu item,
  button, form label, and descriptive text now has a German translation, so
  German-language workspaces no longer fall back to the English source strings.
  Navigation (Workspaces, Methodology, Dashboard, Map, Measures, Data hub, …)
  and the longer explanatory copy on the landing, about, and methodology pages
  are all covered.

### Changed
- **Accident, Measure, and District filter panels are consistently tied to
  their layer toggles** — each set of options now shows only while its layer is
  on, using one shared mechanism, so the sidebar stays focused and predictable.
- **Accident filters appear only when the accidents layer is on** — the filter
  panel used to take up sidebar space whenever a workspace had accident data,
  even with the layer switched off. It now shows only while accidents are
  active, keeping the sidebar focused.
- **Accidents now default to the most recent 3 years** — turning the layer on
  shows the latest three years together (a steadier picture than a single year);
  you can still narrow or widen the range.

### Fixed
- **README now reflects the current release and connector list** — the version
  badge was stuck at `0.28.1` while the platform had moved on to the `0.31.x`
  line, and the OpenStreetMap connector feature list still advertised "thirteen
  built-in templates" (and omitted the dedicated bike-network template). The
  README now shows the current version and lists all fifteen Overpass templates,
  including `dedicated_bike_network`.

### Added
- **Bike lanes built after the accident data are now flagged on the map** — on
  the dedicated bike lanes layer, lanes added after the latest accident year are
  drawn with a white dashed overlay and a "Bike lane added after <year>" legend
  entry, so you can see at a glance which flagged accident clusters already got
  new infrastructure. The OSM connector reads `start_date` / `opening_date`
  tags, and CSV/GeoJSON imports with a `year`, `start_date`, or `opening_date`
  property are recognised the same way.

### Fixed
- **Map control headings no longer leak as on-screen text** — the base map and
  legend section comments were written as multi-line template comments (which
  Django does not strip) and showed up as stray text on the map page.
- **Accident legend now follows the view mode** — in Density (and Heatmap) view
  the legend showed a red dot even though accidents were drawn as a blue→red
  density gradient. The legend swatch now matches the active accident view.

### Changed
- **Accident heatmap no longer turns single accidents into large red blobs** —
  per-point weight, intensity, and (especially) the low-zoom radius were reduced
  so an isolated accident stays faint while genuine clusters build to red. This
  makes hotspots far easier to find, particularly when zoomed out.
- **Bike network quality classes moved into the legend** — the "protected vs
  painted lane" colour key for the dedicated bike network now appears in the
  map legend (when the layer is on) instead of nested inside the Layers menu.
- **Map legend moved below the map** — the legend is now a borderless strip
  directly under the map (rather than a boxed sidebar card) so it reads as a
  key, not another clickable menu.
- **Base map switcher moved onto the map** — the Light / Dark / Satellite
  control now sits at the top of the map itself, keeping the left sidebar to
  data layers and filters only.

### Added
- **Map legend** — the map now has an always-on legend below it that lists
  every active layer with a swatch shaped like how it is drawn (line, area,
  dot, or glyph), so it is always clear which colour and marker means which
  layer. It rebuilds automatically as you toggle layers.
- **Distinct markers for place-type layers** — point layers that represent
  identifiable places (schools, parking, transit stops, EV chargers, public
  buildings) now render as recognisable glyph icons instead of identical dots,
  so a single building no longer gets lost among the denser dot layers. Dense
  sensor and count layers keep small dots. The categorical layer palette was
  also retuned for clearer contrast on the busy light basemap.
- **Base map switcher (Light / Dark / Satellite)** — an on-map control lets you
  choose the map's base imagery independently of the app's dark/light theme;
  the choice is remembered. The map follows the app theme until you pick a base
  map explicitly.
- **Satellite / aerial base map** — an optional satellite view for looking up
  the situation on the ground, defaulting to Esri's keyless World Imagery and
  configurable via the new `MAP_TILE_URL_SATELLITE` /
  `MAP_TILE_ATTRIBUTION_SATELLITE` settings (leave blank to hide the option).
- **"Suggested by OMOS" labelling for measures** — the Measures page now opens
  with a short note explaining that measures are transparent, rule-based
  *suggestions* generated from your synced data, not finished decisions, and
  that Generate re-runs the engine without fetching anything itself.
  Automatically generated measures additionally carry a "✨ Suggested by OMOS"
  badge in both the list and detail views to distinguish them from
  hand-curated entries.
- **Dark mode** — a theme toggle pill in the page header switches the whole
  interface between light and dark. The choice is remembered across visits and
  defaults to your operating-system preference on first load. Dark mode also
  re-themes the interactive map: the basemap switches to a dark tileset live,
  without a reload, keeping all active layers and filters in place. The dark
  basemap defaults to CARTO's free, keyless OSM dark tiles and is overridable
  via the new `MAP_TILE_URL_DARK` / `MAP_TILE_ATTRIBUTION_DARK` settings.
- **OMOS brand mark** — the platform now carries a consistent "OMOS" logo tag
  in the header and footer, and a matching browser-tab favicon.
- **Measure Pipeline display mode** — toggling the Measures layer now colours
  every spatial intervention by its status (proposed = amber, planned = blue,
  in progress = orange, done = green, rejected = slate). A new filter panel
  below the layers card lets planners and journalists narrow by status,
  category (15 types), and effort level. Clicking any measure opens a rich
  popup with title, status badge, effort, summary, and a link to the detail
  page, including the computed priority score.
- **District Score Board** — when district boundaries are loaded a new
  "District scores" toggle fills each district with a priority-score
  choropleth (light blue → deep red). A dimension selector isolates a single
  scoring lens (Climate, Safety, Social equity, Quality of life). Hovering a
  district shows its aggregate score and measure count. Backed by a new
  API endpoint `/api/v1/workspaces/<slug>/district-scores/?dimension=<dim>`.
- **Cycling gap analysis preset** — a one-click "Story views" panel that
  activates the dedicated bike network, cyclist-accident density lines, and
  cycling count stations together. Red streets without any teal or amber bike
  infrastructure overlay are visually identified as priority intervention zones.
  The accident filter auto-syncs to cyclist-density mode when the preset is
  activated; "Clear preset" restores the previous layer state.
- **Save PNG button** — downloads the current map canvas as
  `<workspace>-map-<date>.png` using `MapLibre.getCanvas().toDataURL()`.
  Works for all display modes and layer combinations; useful for city council
  slides and social-media posts.
- **Saved views** — a localStorage-backed sidebar panel that saves and restores
  named map states (zoom, centre, full layer-visibility snapshot). No login
  required. Multiple views per workspace.

### Added
- **Dedicated bike-infrastructure layer** — a new, stricter cycling data source
  (`OSM — Dedizierte Radinfrastruktur`) that returns *only* dedicated cycling
  infrastructure: separated cycleways/tracks, bicycle roads, and on-street
  painted bike lanes. Unlike the existing "Radnetz" layer it excludes ordinary
  roads tagged `cycleway=no`/`shared_lane` or where cycling is merely permitted,
  so it shows where safe bike infrastructure actually exists. On the map each
  feature is coloured by quality — **protected** (separated paths/tracks, teal)
  vs **painted lane** (on-street, amber) — with a legend explaining the
  difference. The cycling-gap analysis now prefers this layer, so streets with
  only sharrows (or nothing) correctly count as gaps.

### Changed
- **Refreshed visual design** — a modernized look with an emerald brand accent,
  the Inter typeface (with a system-font fallback for offline self-hosting),
  and a redesigned sticky header, landing page, and footer. The change is
  purely cosmetic and city-agnostic; semantic status colours are unchanged.
- **Unfallatlas moved out of the catalog browser** — it's a single
  nationwide dataset clipped to your workspace, not a searchable library,
  so the catalogue page was confusing (a "search" box that searched
  years, and an empty/Berlin-only "release"). Add it from the standard
  **Add data source** form now: paste a CSV/ZIP URL or upload a file. The
  catalogue browser is reserved for connectors with a genuinely
  searchable upstream (Mobilithek).
- **Unfallatlas now ships working nationwide download URLs** —
  `config/unfallatlas.yaml` is pre-filled with the NRW open-geodata
  mirror links (2020–2023), which host the full Germany files at stable
  paths and cover every municipality (incl. Leipzig/Sachsen). The
  previously-suggested MFDZ `body.zip` mirror turned out to be a partial
  (Berlin-only) copy and has been removed.

### Fixed
- **Generate button no longer 404s** — clicking "↻ Generate" on the Measures
  page now correctly re-runs the rules engine instead of showing "Not Found".
  The measure-detail slug route was previously shadowing the
  `measures/generate/` path.
- **Responsive header and map on small screens** — the top navigation no
  longer overflows the viewport on phones and tablets; the menu now collapses
  behind a hamburger button below the medium breakpoint. This also fixes the
  interactive map appearing not to load on mobile, which was caused by the
  over-wide header forcing the page wider than the screen.
- **`seed_unfallatlas your-city --years 2023` works out of the box** —
  the shipped config now contains real, nationwide per-year URLs instead
  of empty placeholders.

### Added
- **"Density lines" accident map view** — a third way to read accident data,
  next to Circles and Heatmap. Streets are coloured blue→red by a
  severity-weighted accident score (fatal×3 + serious×2 + minor×1), in the
  style of the German Unfallatlas, so dangerous corridors stand out instead of
  drowning in overlapping dots. The year, severity, and involved-mode filters
  drive the aggregation: filter to cyclist accidents, see which streets glow
  red, then toggle the Bike network layer to find infrastructure gaps. Requires
  a synced streets layer; the panel explains how to add one when it's missing.
  Served by the new `/api/v1/workspaces/<slug>/accident-density/` endpoint.
- **Cycling infrastructure gap analysis** — a new measure rule flags streets
  that carry many cyclist accidents yet have no bike infrastructure nearby, and
  draws the affected streets on the map's Measures layer with a transparent
  score breakdown.
- **`seed_demo` now loads enough data to use these features out of the box** —
  it auto-syncs the demo street and bike-network layers (use `--no-network` to
  skip for an offline boot).
- **Unfallatlas catalog ships a one-click default release** — the
  catalog browser now offers the MobilityData Foundation combined mirror
  (all years, a stable URL that doesn't rotate like the Destatis
  per-year links) as a ready-to-add entry. "Browse catalog →
  Unfallatlas" is no longer an empty dead end: click *Add to workspace*
  and it syncs, auto-clipped to your workspace. Configured in
  `config/unfallatlas.yaml` under a new `catalog:` list, so operators
  can add their own curated releases too.

### Changed
- **Catalog pages now explain themselves per connector** — Unfallatlas
  shows an intro making clear it's a *nationwide* dataset clipped to the
  workspace (there is no per-city version to search for), and its
  misleading free-text "search the catalog" box is hidden in favour of a
  short curated list. Connectors backed by a real keyword catalogue
  (Mobilithek) keep the search box via a new `catalog_searchable` flag.
- **Mobilithek catalogue-fetch failures are now actionable** — instead
  of a bare `Catalog fetch failed: 404`, the page explains the BMDV feed
  URL may have changed or need authentication, points to the feed-URL
  override field, and reminds you that pasting a distribution URL
  directly always works.

### Added
- **Upload a file directly in the catalog quick-add** — the
  Unfallatlas catalog page now offers an "…or upload a CSV / ZIP file"
  field alongside the URL box. Since Destatis publishes accident data
  through a JavaScript download portal with no stable per-city URL, you
  can now download the CSV/ZIP and drop it straight into the catalog
  form — it's stored, the config points at it, and an initial sync
  runs. Quick-add forms render an upload control for any connector that
  declares a `file`-type field.

### Changed
- **Friendlier Unfallatlas empty state** — when no preset years are
  configured, the catalog no longer shows the developer-facing "edit
  config/unfallatlas.yaml" note. It now points you to the "Add a custom
  entry" form and explains you can paste a URL or upload a downloaded
  file.

### Added
- **Data-hub Test panel is now a rich diagnostic view** — clicking
  *Test* on a data source no longer dumps raw JSON; it renders a panel
  showing which file was read from the ZIP, how many rows parsed, the
  CSV delimiter and encoding picked, the data's coordinate bounding
  box, the workspace bounding box, and the % of points inside. A
  MapLibre mini-map overlays the workspace polygon and a sample of the
  data so geographic mismatches are visible at a glance.

### Changed
- **ZIP archives now extract the *largest* matching member, not the
  first** — Destatis mirrors like `body.zip` from mfdz.de ship a small
  `metadata.csv` next to the multi-million-row `body.csv`, so the
  previous "first member in archive order" rule silently picked the
  wrong file and produced apparent ~2k-row imports of the metadata.
  The new picker uses uncompressed size as the tiebreaker. The Test
  panel surfaces the picked filename so operators can verify.
- **Unfallatlas falls back to unclipped import when workspace bounds
  drop every row** — previously, a workspace bbox mismatch caused a
  silent 0-row sync. The connector now imports the full dataset and
  attaches a warning (visible on the source detail page) so operators
  see the data immediately and know to adjust their bounds.

### Added
- **Unfallatlas connector accepts mirrored layouts** — the Mobility Data
  Foundation mirror at data.mfdz.de re-publishes Destatis accident files
  as comma-delimited CSV with renamed columns (`LON`/`LAT` instead of
  `XGCSWGS84`/`YGCSWGS84`, `IstSonstig` instead of `IstSonstige`,
  `STRZUSTAND` instead of `USTRZUSTAND`). Both layouts now work
  out-of-the-box. Delimiter is auto-detected from the header (`,` vs
  `;`); an explicit `delimiter` field is available in the connector
  config for edge cases.

### Fixed
- **Literal `{# connectors_json is injected via a` text leaking on the
  Add-source page** — Django's `{# … #}` is single-line only, so two
  multi-line comments (one in `data_source_add.html`, one in
  `about.html`) were rendering as literal text. Replaced with
  `{% comment %}{% endcomment %}`.
- **Add-source form lost everything on JSON parse error** — submitting
  invalid JSON in the *Configuration* field used to flash a generic
  "Config must be valid JSON" toast and redirect away, discarding the
  operator's input. The form now re-renders with all fields preserved
  (name, connector, layer, license, attribution, source URL, and the
  raw config text) and the error message includes the parser line and
  column.

### Added
- **ZIP upload + URL support** — admins can now upload a ZIP archive (or
  point a URL at one) in the CSV, Unfallatlas, and GeoJSON connectors.
  The first matching file inside the archive is auto-extracted — handles
  Destatis-style nested layouts like `UnfaelleMitPersonenschaden_2024/
  CSV/Unfaelle_2024.csv` without manual unpacking. The accept-attribute
  on the upload widgets is extended accordingly.

### Added
- **Catalog quick-add** — both Mobilithek and Unfallatlas now expose an
  inline "Add a custom entry" form on their catalog page so admins can
  enter a year + URL (Unfallatlas) or name + distribution URL + format
  (Mobilithek) directly from the UI. Removes the previous requirement to
  pre-seed `config/unfallatlas.yaml` before any year shows up; the YAML
  still works as the curated default catalog when present.
- **Configurable Mobilithek catalog URL** — BMDV occasionally rotates the
  DCAT-AP feed URL, which previously broke discovery with no UI recourse.
  Admins can now override the URL inline on the Mobilithek catalog page;
  the override is remembered per workspace. A new
  `MOBILITHEK_CATALOG_URL` env var provides a deployment-wide default.

### Added
- **Data hub catalog browser** — admins can now browse and add
  Mobilithek (German NAP) datasets and Unfallatlas (Destatis) yearly
  accident files end-to-end from the Data hub UI. A new "Browse catalog"
  page (`/<workspace>/data/catalog/`) lists every connector that exposes
  an upstream catalog, with search, format filters, and one-click "Add to
  workspace" that materialises a DataSource and runs the initial sync.
  Replaces the previous CLI-only workflow (`browse_mobilithek`,
  `seed_unfallatlas`) for routine additions; the management commands
  remain available for scripting.
- **Database-readiness signals on the Data hub** — the workspace transit
  and accident KPI cards (with the existing traffic-light sufficiency
  rating) now also render at the top of the Data hub so admins can judge
  coverage without leaving the page. Each source row gains a "Ready /
  Thin / Stale / No data / Error" badge derived from its status, record
  count, and last-sync timestamp.

### Changed
- **Connector interface gains optional `discover()`** — `BaseConnector`
  now defines `supports_discovery()` and `discover(query, facets,
  workspace) -> CatalogPage` as opt-in methods, allowing connectors
  with an upstream catalog to drive a UI without bespoke wiring. CSV,
  GeoJSON, and Overpass connectors are unchanged (they continue to use
  the plain "Add source" form).

### Fixed
- **Map container simplified** — removed the `{# ... #}` Django template comment
  (it was appearing as literal text in the browser, indicating a Docker layer
  cache issue where old templates were served alongside a new VERSION file) and
  collapsed the two-div structure (`#map-wrapper` + `#map`) into a single
  `<div id="map">`. The `overflow-hidden` on the wrapper that was collapsing the
  MapLibre canvas in earlier attempts is gone. `#map` is now the direct flex
  child and the MapLibre container.

### Changed
- **README: data hub documentation expanded** — the "Admin: data hub" section
  now covers all 17 connectors in a reference table, with dedicated step-by-step
  guides for adding Unfallatlas accident data (file upload and remote URL paths)
  and for using the Mobilithek catalog browser CLI. Added a new "Django admin
  (alternative)" section documenting `/django-admin/` as a second management
  interface. Version badge updated to current release.

### Fixed
- **Map canvas renders reliably (JS height)** — CSS `calc(100vh - 220px)` in a
  `<style>` block was still not guaranteeing a non-zero `clientHeight` for the
  MapLibre container on the live deployment. The height is now set via a
  JavaScript inline style (`element.style.height`) immediately before
  `new maplibregl.Map(...)` initializes, which has the highest possible CSS
  priority and is evaluated at script-execution time when the DOM is fully
  ready. A `window.resize` handler keeps the map sized correctly after
  viewport changes.

### Fixed
- **Map canvas reliably renders** — the previous fix moved the height to
  `#map-wrapper` and used `height: 100%` on `#map`, but `height: 100%` silently
  resolves to zero when no ancestor in the flex chain has a concrete pixel/
  viewport height. The height rule is now placed directly on `#map` itself
  (`calc(100vh - 220px); min-height: 480px`) so MapLibre always reads a
  non-zero `clientHeight` at initialisation time, regardless of the surrounding
  flex layout.

### Added
- **Django admin: full DataSource management** — the `/django-admin/` interface
  now provides complete connector management without leaving the admin:
  - Inline `is_enabled` checkbox in the list view (`list_editable`) for
    quick activation/deactivation without opening the change form
  - Bulk actions: "Enable selected", "Disable selected", "Sync now"
  - Custom change form with a file-upload field that auto-injects the stored
    path into `config["url"]` so CSV/GeoJSON/Unfallatlas connectors pick it up
  - "Connector schema hint" read-only panel on the change page shows the
    connector description and a table of all expected config keys/types
  - `NormalizedFeatureSet` inline with feature preview (first 3 features as
    pretty-printed JSON) for quick sanity-checking without API calls
  - `NormalizedFeatureSet` list is read-only (auto-generated, must not be
    hand-edited)

### Fixed
- **Map not rendering (blank canvas)** — the `#map` div was inside an
  `overflow-hidden` flex container that had no explicit height. At certain
  viewport sizes the container height collapsed to zero, clipping the
  MapLibre canvas away. Fixed by moving the explicit height to a
  `#map-wrapper` div and letting `#map` fill 100% of it.
- **Add data source form broken (Alpine.js silent failure)** — the
  `connectors_json` payload was rendered with `{{ connectors_json }}` directly
  inside an HTML double-quoted `x-data` attribute. The JSON's own double-quote
  characters terminated the attribute early, leaving Alpine.js unable to parse
  its component definition. Fixed by injecting the JSON into a
  `<script>window._CONNECTOR_REGISTRY = …</script>` tag and referencing
  `window._CONNECTOR_REGISTRY` from the `x-data` attribute instead.


- **Data hub: activate / deactivate data sources** — admins can now toggle any
  data source on or off via the "Enable / Disable" buttons in the data hub list
  and on the source detail page. Disabled sources are hidden from the map and
  excluded from layer queries without being deleted. Visual badge clearly marks
  disabled sources in the list with reduced opacity.
- **Data hub: direct file upload for CSV, GeoJSON and Unfallatlas connectors**
  — operators can now upload a local file (`.csv`, `.geojson`, `.json`) directly
  from the browser instead of providing a remote URL. The uploaded file is stored
  in `MEDIA_ROOT` and its path is auto-injected into the connector config. Files
  are served via Django at `/media/` (suitable for self-hosted Docker Compose;
  replace with nginx/Caddy proxy in high-traffic deployments).
- **Data hub: connector description and config-schema panel** — when adding a
  data source, selecting a connector type now shows its description and a table
  of all configuration fields (key, type, required, label) so operators no
  longer need to consult external docs to fill in the JSON config. The same
  schema table appears on the source detail page.
- **Connectors: local-file support for CSV, GeoJSON and Unfallatlas** — all
  three connectors now transparently handle local filesystem paths in `config.url`
  (absolute Unix paths or `file://` URIs). The new `_http.fetch_bytes` helper
  abstracts HTTP vs. local-file reads so adding local-file support to future
  connectors is a one-liner.

### Fixed
- **`/about` self-hosting terminal invisible** — the `components.css` `.prose
  pre` rule overrode the dark terminal block background with `#f1f5f9`, making
  the light-coloured text invisible (same background and foreground colour).
  Fixed by wrapping the terminal in `not-prose` and using inline styles that
  cannot be overridden by the cascade; the `.prose pre` rule is now scoped to
  `.measure-description` to avoid future collisions.
- **`/<workspace>/methodology` 500 error** — the template used a `|split`
  filter that does not exist in the custom template-tag library, causing
  `TemplateSyntaxError` on every page load. The broken (and empty) for-loop
  has been removed; the weights table was already rendered correctly by the
  lines below it.
- **Map default state: all layers now start unchecked** — previously every
  layer checkbox was `checked` on load, flooding the map with all data at once.
  Layers now start hidden; users opt in by ticking the checkboxes they need.

### Changed
- **Utrecht (Netherlands) demo workspace** — second real-city demo showing
  international use of the platform. Configured with OSM layers, Dutch
  national GTFS via OVapi (commented, ready to enable), BikeMaps.org,
  illustrative accident data, six Utrecht-specific mobility goals
  (Fietsvisie, Autoluwe Binnenstad, SPV Vision Zero, Fietsersbond score),
  and five pre-scored measures covering car-free zone expansion, cycling
  corridors, fietsstraten school zones, tram frequency, and P+R expansion.
  Demonstrates that the platform works outside Germany without code changes
- **Accident data sufficiency indicator** on the workspace dashboard — compares
  accident record count against a population-derived expectation (~3 per 1,000
  residents/year) and rates the dataset as "Good", "Thin", or "Placeholder".
  Shows severity breakdown, year range, expected volume, and coverage
  percentage. Surfaced on the dashboard and the public API
  (`/api/v1/workspaces/<slug>/` → `accident_kpis`)

### Fixed
- Export view (`/<slug>/admin/export/`) crashed with `AttributeError` for all
  export formats — measures export referenced non-existent model fields
  (`name_de`, `benefit`, `cost_eur`, `co2_avoided_tons`, `measure_scores`);
  goals export referenced `name_de`/`name_en` instead of `title_de`/`title_en`
  and used wrong related manager `workspace_goals` instead of `goals`
- `@admin_required` decorator now works on class-based view methods — previously
  it received `self` instead of `request` when applied to CBV methods, bypassing
  the admin token check on the health dashboard, comparison, and export views
- Health dashboard "Sync now" button raised `NoReverseMatch` due to incorrect
  URL name `sync_data_source` (correct name: `data_source_sync`)
- Health dashboard "Passing" percentage displayed the sum of active + error
  counts instead of a real percentage
- Workspace comparison view always showed 0 goals because it looked up the
  non-existent `workspace_goals` related manager instead of `goals`
- Workspace comparison view did not pass `layer_choices` to the template,
  causing layer kind labels to render as empty strings
- Map popup XSS vulnerability — GeoJSON property keys and values were injected
  as raw HTML; now escaped via `textContent`
- Hardcoded Leipzig coordinates (12.37, 51.34) used as map fallback center;
  replaced with neutral (0, 0) to avoid city-specific defaults per project
  principles
- Map measures GeoJSON endpoint hardcoded `title_de` instead of using
  language-aware `title_localized()`
- N+1 query on dashboard and measures list — each measure triggered a separate
  DB query for its scores; now uses `prefetch_related("scores")`
- Accident CSV, Unfallatlas, and BikeMaps connectors did not pass
  `request_kwargs(config)` to HTTP requests, preventing mutual-TLS client
  certificate authentication

### Changed
- README now includes a clickable table of contents with links to all
  major sections and sub-sections

### Added
- **Extended admin dashboard** — workspace operators now have visibility into:
  - **Workspace health dashboard** (`/<slug>/admin/health/`) — data source
    status cards, sync audit log, data freshness indicators, and sync
    actions. Enables operators to diagnose sync failures and track when
    data was last updated
  - **Workspace comparison view** (`/workspaces/admin/compare/`) — side-by-side
    configuration comparison across workspaces for planning purposes
  - **Export functionality** (`/<slug>/admin/export/`) — measures, data
    sources, and goals export as CSV, JSON, or PDF (basic table layout)
    for stakeholder reports and external analysis
- **Connector audit log** — every data source sync is now logged with
  timestamp, status (success/error), duration, record count, and error
  message (if any). Enables operators to diagnose sync failures and track
  data freshness
- **ADFC Fahrradklimatest KPI importer** — parses the biennial ADFC
  cycling-satisfaction survey CSV (school grades 1–6 per city) into
  ``WorkspaceGoal.current_value`` entries. Handles German decimal commas,
  configurable column names, and optional sub-category grades (safety,
  comfort, etc.). Goal code: ``adfc_fahrradklima``
- **MiD 2017 modal-split KPI importer** — parses the federal household
  travel survey (Mobilität in Deutschland) CSV into four workspace goals
  per city: ``mid_walking_share``, ``mid_cycling_share``,
  ``mid_transit_share``, ``mid_car_share`` (all in %). Handles percentage
  symbols, configurable column names, and semicolon/comma delimiters
- **``import_kpis`` management command** — ``python manage.py import_kpis
  adfc|mid --file <csv> [--workspace <slug>] [--dry-run]`` reads an
  ADFC or MiD CSV, matches cities to workspaces by name (case-insensitive,
  accent-folded), and upserts the corresponding ``WorkspaceGoal`` records.
  Supports ``--col key=name`` overrides for non-standard CSV layouts
- Leipzig demo workspace now ships ADFC Fahrradklimatest (grade 3.8,
  target 3.0) and MiD 2017 modal-split goals (cycling 19 → 25 %, car
  43 → 30 %) as baseline KPIs on the dashboard

### Changed
- `CLAUDE.md` now codifies a binding **Per-Commit Update Rule**: every
  commit pushed to the repo must include a `CHANGELOG.md` entry, update
  `README.md` when user-visible behaviour changes, and bump `VERSION` per
  Semantic Versioning. Tightens the previously per-PR rule to per-commit
  so the changelog reflects history as it happens

### Added
- **Mobilithek catalog browser** — operators can now search the Mobilithek
  DCAT-AP metadata feed by keyword and discover dataset titles, publishers,
  and distribution URLs without manually hunting for them in the portal.
  New `connectors.mobilithek_catalog` module exposes `browse_catalog(keyword)`
  and `get_distribution_url(uid, format_preference)` for use from a Django shell
  or scripts. A new management command `python manage.py browse_mobilithek`
  provides a CLI interface with `--keyword`, `--limit`, `--formats`, and
  `--supported-only` flags. The parser handles both top-level `dcat:Dataset`
  elements and catalog-wrapped datasets, prefers German-language titles,
  and maps raw format labels / IANA media-type URIs to the
  `MobilithekConnector` `format_hint` values (`gtfs`, `geojson`, `json`,
  `csv`). Feeds with unsupported formats (DATEX II, NeTEx, GBFS) are still
  catalogued with a recognized hint so operators know what they are finding.
- **German federal data-source presets** — four thin connector wrappers
  that encode format-specific quirks (column names, encodings, JSON
  paths) of key German open-data APIs so operators only supply a URL:
  - **BNetzA Ladesäulenregister** (`bnetza_charging`) — every public EV
    charger in Germany (weekly CSV, DL-DE BY 2.0)
  - **UBA Luftqualität** (`uba_air`) — official air-quality monitoring
    stations (REST API, DL-DE BY 2.0, default URL pre-filled)
  - **DWD Klimastationen** (`dwd_climate`) — climate stations with
    temperature / heat-day indicators (CSV, free reuse)
  - **BASt Dauerzählstellen** (`bast_counts`) — automatic traffic count
    stations on federal roads (annual aggregate CSV, DL-DE BY 2.0)
- **Zensus 2022 population grid connector** (`zensus_grid`) — reads the
  Destatis Zensus 2022 100 m grid-cell CSV, converts INSPIRE grid IDs
  (EPSG:3035) to WGS84 polygons via `pyproj`, and emits a GeoJSON
  FeatureCollection with demographic indicators (population, under 18,
  65+) per cell. Workspace-bbox-aware: only cells overlapping the
  workspace are emitted. License: DL-DE BY 2.0
- **Population-equity-gap measure rule** — reads the `population_grid`
  layer and identifies 100 m cells where the share of children (<18) or
  elderly (65+) exceeds the workspace average by ≥50 %. Generates an
  "Equity-focused infrastructure investment" measure that quantifies
  how many residents live in high-vulnerability clusters, so every
  other measure can be argued with "this serves X residents, Y % of
  whom are vulnerable." Evidence object carries total population,
  cluster cell counts, and per-group population breakdowns

### Added (previous)
- **Mobilithek subscriber mode** — X.509 client certificates are now
  plumbed through the inner GTFS / CSV / GeoJSON parsers, so Mobilithek
  distributions that require a subscriber cert (e.g. DATEX II realtime,
  restricted GTFS-RT) can be fetched end-to-end. The Mobilithek connector
  copies the configured `cert_path` and `key_path` into the inner
  connector's config under the shared `client_cert_path` /
  `client_key_path` keys, which every HTTP-fetching connector now reads
  through the new `connectors._http.request_kwargs` helper. Open-mode
  feeds continue to work without sending a cert
- **Shared HTTP helper** (`connectors._http`) — single source of truth for
  optional client-cert plumbing. Available to any future connector that
  needs to talk to a mutual-TLS endpoint (state-level DATEX II,
  corporate-firewalled WFS, etc.)

### Removed
- The `NotImplementedError` previously raised by Mobilithek subscriber-mode
  `fetch()` is gone; calls now succeed when both `cert_path` and
  `key_path` are configured

### Added (previous Unreleased block)
- **Decision-support layer kinds** — seven new `DataSource.LayerKind`
  values (`ev_charging`, `traffic_counts`, `cycling_counts`, `noise`,
  `public_buildings`, `population_grid`, `demographics`) so connectors
  and the map can carry the data needed to argue for measures, not just
  to draw the existing transport layers
- **OSM template extensions** — five new Overpass templates wired into
  the OSM connector: `kindergartens`, `hospitals`, `public_buildings`
  (libraries / town halls / community centres / post offices / places of
  worship), `pedestrian_crossings`, and `ev_chargers_osm`. Each is
  workspace-bbox-aware out of the box
- **EV-charging-gap measure rule** — compares the number of public
  charging points in a workspace against the EU AFIR 2030 reference of
  ≈100 residents per charging point (with a 0.5-chargers-per-km² floor
  when population is unknown). Generates a transparent
  "Public EV charging buildout" measure with the gap quantified in the
  evidence object
- **`electrification` measure category** for EV / charging /
  decarbonisation rules
- Leipzig demo workspace ships five new OSM data sources (kindergartens,
  hospitals, public amenities, pedestrian crossings, EV chargers) and
  documents drop-in CKAN / REST / Mobilithek presets for Bundesnetzagentur,
  Umweltbundesamt, opendata.leipzig.de, and the DELFI nationwide GTFS feed

### Added (previous Unreleased block)
- **CKAN connector** — fetches resources from any CKAN-based open-data
  portal (GovData.de, opendata.leipzig.de, daten.berlin.de, the EU Open
  Data Portal, …). Resolves the best-matching distribution by format
  preference (GeoJSON → JSON → CSV → TSV) and delegates parsing to the
  existing GeoJSON or CSV connector
- **WFS connector** — fetches a layer from any OGC WFS service (federal
  BKG WFS, state geoportals such as Geoportal Sachsen / NRW / Bayern,
  Umgebungslärm noise maps, …) and returns GeoJSON. Automatically adds
  the workspace bounding box as a BBOX filter so requests stay small
- **Generic REST/JSON connector** — pulls a feature list out of any JSON
  endpoint (UBA Luftqualität, Sensor.Community, OpenChargeMap, BNetzA
  Ladesäulenregister, ADAC, municipal APIs). Config picks the dotted
  path to the list and the geometry mapping (lat+lon or embedded
  GeoJSON geometry)
- **Mobilithek connector** — gateway to the German National Access Point
  for mobility data (BMDV, successor to mCLOUD). Pass a Mobilithek
  distribution URL plus a format hint (`gtfs`, `geojson`, `json`, `csv`)
  and the connector dispatches to the matching parser. Open
  distributions work today; subscriber mode (X.509 client cert) is
  scaffolded and planned
- **BikeMaps.org connector** — pulls global crowdsourced cycling collisions,
  near-misses, and hazards from `bikemaps.org`, normalized to the standard
  accident schema. Reports are tagged with `incident_type` and
  `data_origin: crowdsourced` so the UI / scoring layer can clearly
  distinguish citizen-science data from authoritative police records.
  Addresses the well-documented under-reporting of vulnerable road users in
  official accident statistics. License: CC BY 4.0.
- **`seed_unfallatlas` management command** — bootstraps a German workspace
  with real Destatis Unfallatlas accident data clipped to the workspace
  bounding box, replacing the illustrative demo accident layer. Reads
  per-year download URLs from `config/unfallatlas.yaml` (or a per-workspace
  override at `config/unfallatlas/<slug>.yaml`), or accepts a
  `--url-pattern "https://…/{year}.csv"` for one-off imports
- Unfallatlas connector now supports a `bbox` config option and, when a
  workspace with bounds is supplied at sync time, automatically clips rows
  outside the workspace bounding box. Makes importing the national CSV
  feasible for a single municipality
- Leipzig demo workspace ships a BikeMaps.org data source by default
  (collisions and near-misses; hazards opt-in)

### Changed
- Leipzig demo: GTFS data sources now point at the gtfs.de nationwide local
  transit feed (`nv_free`, CC BY 4.0) instead of empty placeholder URLs, so
  the three transit layers (stops, routes, coverage) sync out of the box
  for the Leipzig demo. The same zip feeds all three layers — only the
  derived `layer` view differs

### Fixed
- Syncing a data source with an incomplete configuration (e.g. the GTFS
  example sources shipped with an empty `url`) used to surface the raw
  `requests.MissingSchema: Invalid URL ''` traceback. The sync runner now
  validates the connector config before fetching and stores a clear
  "Configuration incomplete: …" message instead

### Fixed (Map filtering pass)
- Layer toggles in the workspace map now actually take effect on first render:
  layers are added with the visibility implied by the sidebar checkbox state
  instead of always defaulting to "visible"
- Switching the accidents view between Circles and Heatmap no longer leaves the
  inactive sub-layer ghosted on; the layer-toggle checkbox and view-mode buttons
  now share state and restore the correct sub-layer when re-enabled
- The map's GeoJSON endpoint (`/api/v1/workspaces/<slug>/features/<layer>/`) now
  aggregates features across every data source publishing the same layer kind.
  Workspaces with multiple sources for one layer (e.g. one Unfallatlas source
  per year) used to return HTTP 500 with `MultipleObjectsReturned`
- Layer sidebar labels now use the translated `LayerKind` choices (e.g.
  "Streets with speed limits", "Districts / neighborhoods") instead of a
  string built from the slug, which previously read as e.g.
  "streets_with_speed" or "streets with speed"
- "Measures" overlay no longer renders before its checkbox is ticked

### Added (Map filtering pass)
- Accidents layer: per-year filter checkboxes in the accidents sidebar.
  Years are auto-discovered from the loaded data; only the most recent year
  is selected by default to keep the map readable. Older years can be toggled
  on individually
- `streets_with_speed` layer is now color-coded by speed limit
  (≤30 km/h green → 40–50 orange → 60–70 red → ≥80 dark red), so it is
  visually distinct from the generic streets layer
- New `districts` Overpass template plus relation-to-polygon assembly in the
  OSM connector — produces proper administrative-boundary polygons from
  `boundary=administrative` relations (admin_level 9 / 10). Falls back to a
  MultiLineString of outer ways when rings cannot be closed
- Both accident connectors (`UnfallatlasConnector`, `AccidentCSVConnector`)
  now emit a top-level `year` property on each feature so the year filter
  works without parsing the date string

### Changed
- Leipzig demo workspace: the accidents data source now spans 2021–2025
  (≈40 illustrative points), and the districts data source now uses the OSM
  connector instead of three hardcoded polygons. The static fallback YAML
  blocks are documented inline as commented examples for operators who need
  fully offline demo data

### Added (Phase 9 — Public Transit Network as a First-Class Layer)
- Full `GTFSConnector` (`gtfs`) — reads a static GTFS zip (stops, routes,
  trips, stop_times, calendar, shapes) and emits one of three normalized
  layers depending on the `layer` config field:
  - `transit_stops` — stops enriched with `wheelchair_boarding`
    (yes/no/unknown), `modes` (bus/tram/rail/subway/…), `daily_trips`,
    `avg_headway_min`, and `night_service` (any trip 22:00–05:00)
  - `transit_routes` — LineString per route, using `shapes.txt` when
    available and falling back to the stop sequence otherwise
  - `transit_coverage` — buffer polygons (default 400 m, configurable via
    `coverage_buffer_m`) around every active stop for catchment analysis
- Optional `agency_filter` and `route_type_filter` config fields restrict the
  output to a specific agency or to selected GTFS route types
- New layer kind `transit_coverage` added to `DataSource.LayerKind`
- New measure categories: `transit_frequency`, `transit_accessibility`,
  `transit_gap` (the existing coverage rule now files under `transit_gap`)
- Two new measure rules:
  - `rule_transit_frequency` — flags workspaces where ≥25 % of stops have an
    average daytime headway above 20 min
  - `rule_transit_accessibility` — flags workspaces where ≥20 % of rated stops
    are not wheelchair-accessible
- Workspace dashboard now shows a "Public transit" KPI strip when transit
  data is present: stop count, average headway (min), population coverage %
  (with absolute resident estimate), night-service share, and barrier-free
  share
- `/api/v1/workspaces/<slug>/` now returns a `transit_kpis` object with the
  same numbers, so dashboards consuming the API can re-render the strip
- Map: `transit_routes` rendered as blue lines, `transit_coverage` as
  translucent buffer polygons; both layers honour the existing layer toggle
### Fixed
- Demo accidents layer now visible on the Leipzig map out of the box:
  added 15 illustrative accident points (mix of severities and modes) to the
  Leipzig seed workspace, and `seed_demo` now auto-syncs `manual` data sources
  on first boot so districts and accidents appear on the map without a manual
  sync step

### Added (Phase 8 — Accidents as a First-Class Layer, complete)
### Fixed
- Workspace map view now sets `Referrer-Policy: strict-origin-when-cross-origin`
  on its response. Django's project-wide default of `same-origin` strips the
  `Referer` header from cross-origin tile requests, which the OpenStreetMap
  volunteer tile servers reject with an "access blocked" tile (per their
  [tile usage policy](https://operations.osmfoundation.org/policies/tiles/)).
  Sending the origin (no path or query) on cross-origin requests satisfies the
  check without leaking the workspace URL to the tile provider.
- Workspace map page now renders correctly under non-English locales (e.g. German).
  Map center coordinates and default zoom embedded in the inline `<script>` are now
  passed through Django's `unlocalize` filter, so floats like `12.3731` are no longer
  formatted as `12,3731` — which previously produced a JavaScript `SyntaxError`
  (`const CENTER_LON = 12,3731;`) and prevented MapLibre from initializing, leaving
  `/<workspace>/map/` blank.
- `OSMOverpassConnector` now sends a descriptive `User-Agent` header
  (`OpenMobilityOS/<version> (+<repo-url>)`) and an explicit `Accept: application/json`
  header when calling the Overpass API. The public Overpass endpoint rejects requests
  with the default `python-requests` User-Agent with `HTTP 406 Not Acceptable`,
  which broke all OSM dataset syncs.

### Added (Phase 8 — Accidents as a First-Class Layer)
- `UnfallatlasConnector` (`unfallat`) — reads German Destatis Unfallatlas CSV format
  (semicolon-delimited, UKATEGORIE severity key, XGCSWGS84/YGCSWGS84 coordinates) and
  normalizes to the standard accident schema
- `AccidentCSVConnector` (`accident_csv`) — generic international accident CSV importer
  with freely configurable column mapping for severity, involved modes, date, and coordinates
- Standard accident property schema enforced by both connectors:
  `severity` (fatal/serious/minor), `date`, `time_of_day`, `weather`, `involved_modes`,
  `vulnerable_road_user`, `speed_limit`, `intersection_type`
- Map: accident layer rendered with severity-coded circle markers
  (dark red = fatal, orange = serious, yellow = minor) using MapLibre GL JS paint expressions
- Map: accident filter panel — filter visible accidents by severity level and involved mode
  (cyclist, pedestrian, car, truck) without a page reload
- Extended `accident_hotspot` measure rule: weighted severity scoring (fatal×3, serious×2,
  minor×1); generates a second VRU-specific measure candidate when ≥3 accidents involve
  cyclists or pedestrians
- Map: heatmap density view for the accidents layer with severity-weighted intensity
  (fatal=1×, serious=0.67×, minor=0.33×) and a yellow→orange→dark-red colour ramp;
  toggled via a Circles/Heatmap segmented control in the accident filter panel

### Added
- Version badge in the public footer and on `/about/` now links directly to the matching GitHub release (`…/releases/tag/v<version>`); footer also gains a persistent "GitHub" link to the source repository
- Django admin screens now display the OpenMobility OS version below the branding, linked to the matching GitHub release, plus a "Source on GitHub" shortcut and the current deployment mode
- `PROJECT_REPO_URL` setting (overridable via `.env`) exposes the canonical source repository URL to templates and the public meta API
- `/api/v1/meta/` now returns `repo_url` and `release_url` so downstream dashboards can link back to the running version's source

### Changed
- Django admin: localized site title and header ("OpenMobility OS · Administration") replace the default "Django administration" chrome
- `README` quickstart: automatic `SECRET_KEY` and `ADMIN_TOKEN` generation via Python one-liner
- `README`: expanded step-by-step setup guide for novice users (Docker installation, each step explained)
- Extracted a shared `core.utils.get_active_workspace` helper; `datasets`, `workspaces`, `measures`, `maps`, and `api` views now use it instead of each app maintaining its own copy of the lookup
- Simplified the scoring strategy override logic into a single `STRATEGY_OVERRIDES` dict instead of an if/if/if chain
- Hardcoded GitHub URL removed from the `/about/` self-hosting snippet — it now interpolates `PROJECT_REPO_URL` so forks and mirrors render the correct clone command

### Fixed
- Stray `>>` characters after the global stylesheet `<link>` in the base template (visible as duplicate markup in some browsers)
- Workspace wizard form: labels now use `for=` bindings to their inputs, and static placeholder examples (`"DE"`, `"Europe/Berlin"`, bounding-box coordinates) are either translated or wrapped in `{% trans %}` so they stay city-agnostic in every locale
- Data source detail screen: action buttons (test, sync, delete) now carry `aria-label`s, explicit `type="submit"`/`"button"`, and visible focus rings; result + spinner regions use `role="status"` + `aria-live="polite"` for screen readers
- `README`: replaced ASCII header logo that rendered as "SMOS" with a correct "OMOS" wordmark
- Custom domains now work: `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are both configurable via `.env`, preventing `DisallowedHost` 400 errors when deployed behind a reverse proxy on a public domain
- Added `.dockerignore` so the host `.env` file is no longer baked into the Docker image; environment variables are now exclusively supplied at runtime via `env_file` in `docker-compose.yml`

### Added
- `ROADMAP.md` — public phased development plan covering Phases 0–11
- `CONTRIBUTING.md` — first-contribution guide with quickstart, PR checklist, and project structure overview
- `CODE_OF_CONDUCT.md` — Contributor Covenant v2.1
- `SECURITY.md` — responsible disclosure process and self-hosting hardening checklist
- `NOTICE` — third-party license attributions for all backend and frontend dependencies
- GitHub Actions CI workflow: Ruff lint, Django system check + test suite, Docker build check
- GitHub issue templates: bug report, feature request, new connector proposal
- GitHub pull request template referencing CLAUDE.md governance rules
- Production deployment guide in README (reverse proxy, TLS, backups, custom tile server, Overpass endpoint)
- Screenshots placeholder section in README

### Added (initial prototype)
- Initial project scaffold for OpenMobility OS — an open, free, self-hostable
  decision platform for municipal mobility transition.
- `CLAUDE.md` with binding contributor guidelines, project philosophy, and
  governance rules (versioning, changelog, README policies).
- `VERSION` file as the single source of truth for the current semantic
  version.
- Docker Compose setup with PostgreSQL 16 + PostGIS 3 and a Django web
  container. `docker compose up --build` brings up the full stack.
- `.env.example` covering database URL, admin token, deployment mode
  (`public-demo` / `single-city` / `multi-city`), map tile URL, and
  Overpass API endpoint.
- Django project skeleton with apps `workspaces`, `datasets`, `connectors`,
  `measures`, `goals`, `maps`, and `api`.
- Split settings (`base`, `development`, `production`) with GeoDjango,
  internationalization (German + English), and DRF configured.
- Tailwind CSS pipeline (pre-compiled, no runtime Node dependency).
- Workspace data model supporting arbitrary cities, municipalities, regions,
  and administrative units worldwide — path-based multi-tenancy via
  `/<workspace-slug>/` URLs.
- Platform landing page listing all workspaces with demo badges.
- Workspace dashboard with KPIs, goals, and top measures.
- Interactive MapLibre GL JS map view per workspace with configurable layers.
- GeoJSON feature API for consumption by the map frontend.
- Three fully implemented data connectors: CSV upload/URL, GeoJSON URL, and
  OSM Overpass with six built-in query templates.
- Stub connector interfaces for GTFS, CKAN, WFS, and generic REST.
- Data hub UI with per-workspace data source listing, test connection, and
  sync trigger (admin-token protected).
- Rule-based measures engine generating prioritized interventions from
  available datasets.
- Transparent scoring across nine dimensions (climate, safety, quality of
  life, social impact, feasibility, cost, visibility, political viability,
  goal alignment) with fully explained rationales and source links.
- Prioritization view with strategy presets (Quick Wins, Vision Zero,
  Maximum Climate Impact, Fair Citywide Distribution).
- Public shareable measure detail pages with evidence and score breakdown.
- Methodology pages (global + per-workspace) explaining every calculation.
- New workspace wizard for adding any city or municipality in three steps.
- Seed data for three demo workspaces: Leipzig (rich data), Musterstadt
  (small town, sparse data), and Muster-Landkreis (regional, empty profile).
- German and English locale files for all UI strings.
- Language switcher with path-based locale prefix (`/de/`, `/en/`).
- Admin-token middleware protecting write actions.
- README quickstart covering single-city, multi-city, and public-demo
  deployments.

[Unreleased]: https://github.com/richardkfm/openmobility-os/compare/v0.1.0...HEAD
