<img width="1248" height="832" alt="OpenMobility OS" src="https://github.com/user-attachments/assets/96b2105a-cbf2-4324-bbc0-2f86815f8ae6" />

# OpenMobility OS

[English](README.md) · **Deutsch**

**Version:** 0.59.5 (Vorabversion), siehe [CHANGELOG.md](CHANGELOG.md) ·
**Lizenz:** [GPL-3.0](LICENSE)

> Das offene, kostenlose und selbst betreibbare System zwischen offenen
> Mobilitätsdaten und politischen Entscheidungen. Für jede Kommune. In jedem Land.

OpenMobility OS (OMOS) macht aus offenen Daten zu Straßen, Unfällen, Nahverkehr
und Parken Karten, Vorschläge und Zahlen, über die eine Stadt sprechen kann. Es
zeigt, wo zuerst gehandelt werden sollte, wie viel Platz ein Umbau braucht und
wie sicher eine Aussage ist.

OMOS ist **kein** Routenplaner. Lesen geht ohne Anmeldung, Daten ändern nur mit
einem Admin-Token.

![Karte von Utrecht: Radunfälle als Heatmap über geschützten Radwegen und markierten Streifen](docs/images/map-cycling-gaps.de.webp)

*Themenansicht „Lücken im Radnetz“: wo sich Radunfälle häufen und wo ein sicherer
Radweg fehlt. Daten: © OpenStreetMap-Mitwirkende; BRON, Rijkswaterstaat.*

## Was Sie damit tun können

- [Verwaltung und Planung](#verwaltung-und-planung)
- [Kommunalpolitik](#kommunalpolitik)
- [Verbände und Einwohner:innen](#verbände-und-einwohnerinnen)
- [Journalismus und Forschung](#journalismus-und-forschung)

### Verwaltung und Planung

*„Welche Straßen bauen wir zuerst um, und woher kommt der Platz?“*

- **Zielgebiet planen.** Sie zeichnen ein Gebiet auf der Karte und setzen ein
  Ziel. OMOS ordnet die Straßenabschnitte für den Umbau, nennt die erwartete
  Wirkung mit Quelle und Spanne und zählt, wie viele Stellplätze und Fahrspuren
  dafür wegfallen. [Mehr](docs/AREA_TARGETS.md)
- **Vorschläge aus eigenen Daten.** Zehn offengelegte Regeln suchen nach Lücken
  im Radnetz, Unfallschwerpunkten, schwachem Nahverkehr, Bedarf an Schulstraßen,
  Hitze, fehlenden Ladepunkten und unterversorgten Quartieren.
- **Eine Straße nachschlagen.** Das Straßenprofil zeigt Querschnitt, Tempolimit,
  Unfälle, Fußverkehr, Parken, Radverkehr und die meist zuständige Stelle.
  [Mehr](docs/STREET_CARD.md)
- **Daten im Browser anbinden.** Sie laden eine Datei hoch oder verbinden ein
  Open-Data-Portal, einen Geodienst oder einen Fahrplan.
  [Alle Konnektoren](docs/CONNECTORS.md)
- **Export für die Akte.** Mit dem Admin-Token speichern Sie Maßnahmen, Ziele und
  Datenquellen als PDF, CSV oder JSON.

![Plan für ein Zielgebiet mit erwartetem Ergebnis, Platzbedarf und vorgeschlagenen Abschnitten](docs/images/target-area-plan.de.webp)

### Kommunalpolitik

*„Was entscheiden wir zuerst, und wie erklären wir es?“*

- **Prioritäten vergleichen.** Dieselben Maßnahmen lassen sich nach verschiedenen
  Strategien ordnen: schnelle Erfolge, Vision Zero, größte Klimawirkung oder
  gerechte Verteilung.
- **Sehen, warum eine Maßnahme oben steht.** Neun Kriterien, jeweils mit Wert,
  Begründung und Quelle. Feste Annahmen sind als solche gekennzeichnet.
- **Ziele prüfen.** Das Dashboard zeigt den heutigen Wert, das Ziel und den
  Abstand dazwischen.
- **In die Sitzung mitnehmen.** Jede Maßnahme hat einen eigenen Link. Karten
  lassen sich im Vollbild zeigen und als Bild mit Legende und Quelle speichern.

Bei Getöteten und Schwerverletzten lässt OMOS nur ein Ziel zu: null.
[Warum](docs/AREA_TARGETS.md#ethics-why-there-is-no-90--fewer-deaths-option)

![Liste der Maßnahmen mit Priorität, Aufwand und Angabe zur Datengrundlage](docs/images/measures.de.webp)

### Verbände und Einwohner:innen

*„Was stimmt mit meiner Straße nicht, und wer ist zuständig?“*

- **Die eigene Straße antippen** und sehen, was über sie bekannt ist und was
  nicht. Das Straßenprofil lässt sich teilen und drucken. Hat die Stadt einen Link
  zum Melden von Problemen hinterlegt, steht er dabei.
- **Sehen, wo Unfälle passieren**, gefiltert nach Jahr, Schwere und Beteiligten,
  als Punkte, als Heatmap oder je Straße.
- **Parken sichtbar machen.** Geparkte Autos sind maßstäblich am Straßenrand
  eingezeichnet, ihr Platzbedarf lässt sich also zählen. Die Karte zeigt, wie
  viele hineinpassen, nicht wie viele gerade dort stehen.
- **Gehen bewerten.** Jede Straße ist *angenehm*, *brauchbar*, *eng*, *abweisend*
  oder hat *nicht genug Daten*. [So funktioniert es](docs/PARKING_AND_WALKING.md)

![Straßenprofil einer Wohnstraße neben geparkten Autos und Gehqualität auf der Karte](docs/images/map-street-card.de.webp)

### Journalismus und Forschung

*„Kann ich das zitieren, und kann ich es nachprüfen?“*

- **Wissen, worauf eine Zahl beruht.** Überall gelten vier Wörter: *gemessen*,
  *modelliert*, *Beispiel* oder *unbekannt*. „Warum?“ öffnet Quellen, Annahmen
  und Grenzen.
- **Zitieren.** Maßnahmen und Straßenprofile bieten einen fertigen Quellenhinweis.
  Beruht eine Maßnahme auf Beispieldaten, fehlt er. Ein Straßenprofil nennt die
  Zeilen, die Sie nicht zitieren sollten.
- **Daten herunterladen.** Jede Kartenebene als GeoJSON oder CSV, mit Quelle und
  Lizenz in der Datei.
- **Mit einer Frage beginnen.** Sieben Themenansichten verbinden Ebenen zu Lücken
  im Radnetz, Schulwegen, Verkehrssicherheit, Hitze, Hochwasser, kühlem Grün sowie
  Parken und Gehen. Eine Ansicht erscheint, sobald ihre Daten vorliegen.
- **Nachrechnen.** Formeln und Gewichte stehen auf den Methodikseiten, die
  öffentliche API braucht keinen Schlüssel (`/api/v1/`), und der Code ist offen.

![Seite einer Maßnahme mit Prioritätswert, Datengrundlage und Bewertung](docs/images/measure-detail.de.webp)

## Schnellstart

Sie brauchen [Docker](https://www.docker.com/products/docker-desktop) mit Docker
Compose und Python 3 für die eine Zeile, die die Passwörter erzeugt.

```bash
git clone https://github.com/richardkfm/openmobility-os.git
cd openmobility-os
cp .env.example .env
# Erzeugt zufällige Werte für SECRET_KEY und ADMIN_TOKEN
python3 -c "import secrets; print(f'\nSECRET_KEY={secrets.token_hex(50)}\nADMIN_TOKEN={secrets.token_hex(32)}')" >> .env
docker compose up --build
```

Öffnen Sie **http://localhost:8000**. Sie sehen vier Demo-Arbeitsbereiche:
**Leipzig**, **Utrecht**, **Musterstadt** und **Muster-Landkreis**.

- **Der erste Start dauert einige Minuten**, weil Straßen, Radnetz und Grünflächen
  aus OpenStreetMap geladen werden. Spätere Starts nutzen die gespeicherten Daten.
- **Unfälle sind anfangs Beispieldaten** und so gekennzeichnet. Für echte Daten
  melden Sie sich mit dem `ADMIN_TOKEN` aus `.env` an und synchronisieren im
  Daten-Hub von Utrecht die Quelle *BRON*, oder Sie
  [fügen den Unfallatlas](docs/USER_GUIDE.md#adding-unfallatlas-accident-data)
  einem deutschen Arbeitsbereich hinzu. Danach lassen Sie auf der Maßnahmenseite
  die Maßnahmen neu erzeugen.
- **Die eigene Stadt anlegen** Sie auf der Startseite. Geben Sie den Namen ein,
  der Kartenausschnitt wird ausgefüllt.
- **Beenden** mit `Strg+C`. Ihre Daten bleiben erhalten, bis Sie
  `docker compose down -v` ausführen.

> **Betrieb auf einem Server?** Tragen Sie dessen Namen oder IP-Adresse in `.env`
> unter `ALLOWED_HOSTS` ein, sonst antwortet jede Seite mit `400 Bad Request`.
> [Anleitung zum Betrieb](docs/DEPLOYMENT.md)

## Datenquellen

OMOS arbeitet mit dem, was vor Ort vorhanden ist. OpenStreetMap deckt weltweit die
Grundlagen ab, alles andere ist freiwillig.

| Thema | Konnektoren |
|---|---|
| Überall | CSV, GeoJSON, OpenStreetMap (22 Vorlagen), manuelle Eingabe |
| Unfälle | Unfallatlas (Deutschland), BRON (Niederlande), beliebige Unfall-CSV, BikeMaps.org |
| Nahverkehr und Sharing | GTFS-Fahrpläne, GBFS für Räder, Roller und Autos |
| Portale und Geodienste | CKAN, WFS, REST/JSON, Mobilithek |
| Amtliche deutsche Daten | Ladepunkte, Luftqualität, Klimastationen, Verkehrszählung, Zensus-Gitter |

Verspätungen in Echtzeit (GTFS-RT) sind geplant, aber noch nicht verfügbar.
Einzelheiten: [docs/CONNECTORS.md](docs/CONNECTORS.md) (Englisch)

## Wer es betreibt

Sie stellen `DEPLOYMENT_MODE` in `.env` ein:

| Modus | Für |
|---|---|
| `single-city` | Eine Kommune mit eigener Instanz. Setzen Sie auch `DEFAULT_WORKSPACE_SLUG` |
| `multi-city` | Landkreis, Region oder Verkehrsverbund mit vielen Orten |
| `public-demo` | Offene Instanz mit Beispielen (Standard) |

Die Oberfläche gibt es auf Deutsch und Englisch, in heller und dunkler
Darstellung. Nichts hängt von einem kostenpflichtigen Dienst ab: Kartenkacheln,
Ortssuche und OpenStreetMap-Server lassen sich durch eigene ersetzen.

**Technik:** Django 5, PostGIS, HTMX, Alpine.js, Tailwind CSS und MapLibre.
Aufbau und Grundsätze: [CLAUDE.md](CLAUDE.md)

## Dokumentation

Die ausführlichen Anleitungen sind auf Englisch.

| Anleitung | Inhalt |
|---|---|
| [Benutzerhandbuch](docs/USER_GUIDE.md) | Jede Seite und jede Admin-Aufgabe |
| [Konnektoren](docs/CONNECTORS.md) | Was jede Datenquelle braucht und liefert |
| [Zielgebiete](docs/AREA_TARGETS.md) | Ziele, Platzbedarf und die Begründung dahinter |
| [Straßenprofil](docs/STREET_CARD.md) | Das Profil, die vier Wörter, zuständige Stellen |
| [Parken und Gehen](docs/PARKING_AND_WALKING.md) | Wie geparkte Autos und Gehqualität berechnet werden |
| [Sharing](docs/SHARED_MOBILITY.md) | Wo und wann Leihfahrzeuge fehlen |
| [Betrieb](docs/DEPLOYMENT.md) | Server, TLS, Backups, Kartenkacheln, Einstellungen |

Jede laufende Instanz erklärt ihre Formeln und Quellen auch unter `/methodology/`.

## Was als Nächstes kommt

- Verspätungen im Nahverkehr in Echtzeit (GTFS-RT)
- Vorher-Nachher-Vergleich für Maßnahmen
- Rückmeldungen von Einwohner:innen zu Maßnahmen
- Weitere Sprachen

Vollständige Liste: [ROADMAP.md](ROADMAP.md)

## Mitmachen

Kommunen, Planungsbüros, Entwickler:innen, Redaktionen und Forschende sind
willkommen. Beginnen Sie mit [CONTRIBUTING.md](CONTRIBUTING.md). Lizenzen Dritter
stehen in [NOTICE](NOTICE).
