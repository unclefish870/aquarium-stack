# Aquarium Reef

[English](README.md) · **Deutsch**

Die mittlere Variante der [Aquarium-Familie](../../README.de.md#welche-passt-zu-dir). Sie ist für mittelgroße Programme
gemacht: eine vollständige Web-App mit eigener Logik, mit Arbeit im Hintergrund und auf Wunsch einem Datenbankserver
daneben.

Was jede Variante von Aquarium mitbringt, von Aquarium Core bis zu den Regeln für deinen Agenten, steht im
[README der Familie](../../README.de.md). Diese Seite sagt nur, was Reef zu Reef macht.

## Was Reef ausmacht

| Was | Wie Reef es macht | Mehr dazu |
| --- | --- | --- |
| **Ein Container, viele Prozesse** | von zwei Web-Workern bis zu einem je Kern, und jeder Job in einem eigenen Prozess; ihre Zahl folgt der Last und dem Speicher, den der Container gerade hat | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **Viele Schreiber zugleich** | jeder Prozess schreibt zur selben Zeit in die internen Datenbanken, über sqlite-multiwriter; ein Datenbankserver ist dafür nicht nötig | [docs/data.md](../../docs/data.md) |
| **Dokumente mit einem Schreiber** | Informationen ohne feste Struktur liegen in TinyDB, jeder Prozess liest sie aus seinem eigenen Speicher, und ein Schreiber von Aquarium Core, der Scribe, schreibt sie für alle | [docs/architecture.md](../../docs/architecture.md#processes) |
| **Ein Cache, den die Prozesse teilen** | Aquarium Halo hat hier zwei Stufen: Halo 1 in jedem Prozess, Halo 2 für den ganzen Container auf einem tmpfs | [AQUARIUM_CORE.md](../../AQUARIUM_CORE.md#the-tank-and-its-parts) |
| **Speicher, der der Last folgt** | rund 600 MB in Ruhe, ohne optionale Bausteine; mit ihnen kann es etwas mehr werden, und mit der Last und der Zahl der Web-Worker steigt er; empfohlen sind mindestens 1,5 GiB Speicher für den Container | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **Externe Datenbanken** | PostgreSQL, MariaDB, MySQL oder eine SQLite-Datei für die Arbeitsdaten, und eine Sicherung bringt die Daten von jeder in jede andere | [Datenbank wechseln, Daten behalten](../../README.de.md#datenbank-wechseln-daten-behalten) |
| **Zugriff von außen** | Zugriffstoken, OAuth-Clients, MCP für KI-Agenten und eine API-Referenz, als Baustein | [docs/api.md](../../docs/api.md) |
| **Eine eigene Obergrenze** | `WEB_MAX_WORKERS` in `.env` begrenzt die Web-Worker, wenn Reef weniger vom Rechner nehmen soll; `JOBS_MAX_PARALLEL`, das jede Variante hat, begrenzt ebenso die Jobs; das Minimum ist bei beiden immer 2, auch wenn du 1 einstellst | [docs/configuration.md](../../docs/configuration.md) |

## Wann eine andere Variante besser passt

- **[Aquarium Cove](../cove/README.de.md)**, wenn dein Programm klein ist und wenige Benutzer hat oder der Container
  weniger als 1,5 GiB Speicher bekommt. Es kann später nach Reef umziehen, mit deinem Code und deinen Daten.
- **Aquarium Atoll**, wenn die Arbeit eine GPU oder mehrere eigene Container braucht. Es ist geplant.

## Damit anfangen

Der [Schnellstart](../../README.de.md#schnellstart) führt dich vom Button **Use this template** bis zum ersten Gespräch
mit deinem Agenten. Er fragt dich, welche Variante dein Programm wird, und empfiehlt eine. In deinem Projekt gibt es
diesen Ordner nicht mehr, seine Dateien liegen an ihrem Platz im Projekt, und die Seite „Über“ deines Programms nennt
die Variante.

Wenn du Aquarium selbst entwickelst: Was in diesem Ordner liegt und wie sich die Varianten den Rest teilen, steht in
[docs/development.md](../../docs/development.md#variants).
