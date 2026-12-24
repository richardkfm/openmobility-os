# Street card and evidence

## Street card

Tap a street on the map to open its card. It works on the street layers, and
from zoom level 14 anywhere on the basemap. The card is also a page of its own:

| Address | What it is |
|---|---|
| `/<workspace>/streets/<id>/` | The card as a page to share, print or cite |
| `/<workspace>/map/?street=<id>` | The map with this street selected and its card open |
| `/api/v1/workspaces/<workspace>/streets/<id>/?lang=en` | The same content as JSON (`lang` is `de` or `en`) |
| `/api/v1/workspaces/<workspace>/streets/nearest/?lon=…&lat=…&radius=25` | The id of the closest street, or `null` |

`<id>` is the id of the way in OpenStreetMap.

**One card is one section.** OpenStreetMap splits a street wherever something
changes, for example the speed limit. The card describes the tapped section and
never adds up the whole street.

**What it reads.** The stored layers `streets_with_speed` (or `streets`,
`car_lanes`), `street_parking`, `accidents`, `bike_network`, `footways`,
`pedestrian_crossings`, `obstacles` and the measures. Without a layer, the row
says so. A crash counts for the nearest street, so a crash at a junction counts
for only one of its streets.

**The cross-section** is drawn from recorded widths. Lane widths and parking
spaces use the planning values of the workspace and carry "≈". Hatched strips
marked "?" have no recorded width and are drawn at a placeholder size.

## The four words

| Word | Meaning |
|---|---|
| Measured | Counted, surveyed or recorded in a named source |
| Modelled | Calculated with at least one assumption or estimate |
| Example | Made-up data that shows how the page works; do not quote it |
| Unknown | Nobody has recorded it |

A result is as good as its weakest input. One example input makes the result an
example, one assumption makes it modelled. The rule is in
`backend/datasets/evidence.py` and nowhere else.

"Measured" says where a figure comes from, not that it is complete. What a
source cannot show is listed under "Why?".

## Responsible offices

Administrators enter offices under **Data hub → Responsible offices**. For every
entry you choose road types, or the letters road numbers start with. The first
entry that fits is shown. An entry with neither is the default.

The road type does not settle who is legally responsible, so the card says
"usually responsible" and marks it as modelled. Enter offices, never people.

You can also put the list into the workspace file. `seed_demo` loads it and
leaves entries alone that someone edited by hand:

```yaml
street_contacts:
  - office: Road Authority
    road_types: [motorway]
    ref_prefixes: [A]
    url: https://example.org/roads
    report_url: https://example.org/report
    note_de: "Hinweis"
    note_en: "Note"
    checked_on: 2026-12-24
  - office: City Works Department   # no road types: the default
    url: https://example.org/city
```
