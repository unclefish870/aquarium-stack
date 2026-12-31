# Aquarium Cove

[English](README.md) · **Deutsch**

Die leichte Variante der [Aquarium-Familie](../../README.de.md#welche-passt-zu-dir). Sie ist für kleine Programme mit
wenigen Benutzern gemacht, etwa ein Notizbuch, einen Kalender oder ein Werkzeug für eine Aufgabe, und für Rechner, die
ihren Speicher unter vielen Containern teilen.

Was jede Variante von Aquarium mitbringt, von Aquarium Core bis zu den Regeln für deinen Agenten, steht im
[README der Familie](../../README.de.md). Diese Seite sagt nur, was Cove zu Cove macht.

## Was Cove ausmacht

| Was | Wie Cove es macht | Mehr dazu |
| --- | --- | --- |
| **Ein Web-Worker** | genau ein Prozess beantwortet die Anfragen, mit bis zu 16 Threads, und jeder Job läuft in einem eigenen Prozess; erneuert wird der Web-Worker in einem ruhigen Moment, und Anfragen, die währenddessen eintreffen, warten kurz, statt zu scheitern | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **Ein Schreiber zur selben Zeit** | wer in die internen Datenbanken schreibt, die reines SQLite sind, steht in einer Warteschlange und kommt der Reihe nach dran; wer liest, wartet nie | [docs/data.md](../../docs/data.md) |
| **Dokumente in SQLite** | Informationen ohne feste Struktur liegen in `dbm.sqlite3`, dem Schlüssel-Wert-Speicher auf SQLite, den Python mitbringt; eine Sicherung enthält sie als lesbares JSON | [docs/data.md](../../docs/data.md#documents) |
| **Eine Cache-Stufe** | Aquarium Halo hat hier eine Stufe: Halo 1 hält im Speicher des Prozesses, was oft gelesen wird; bei einem einzigen Web-Worker gibt es niemanden, mit dem er ein Halo 2 teilen müsste | [docs/architecture.md](../../docs/architecture.md#caches-aquarium-halo) |
| **Wenig Speicher** | rund 450 MB in Ruhe, ohne optionale Bausteine; mit ihnen kann es etwas mehr werden, und mit der Last steigt er; empfohlen für einen Container mit weniger als 1,5 GiB Speicher | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **Eine externe Datenbank in einer Datei** | auf Wunsch eine SQLite-Datei auf einer lokalen Platte für die Arbeitsdaten | [docs/installation.md](../../docs/installation.md#external-database) |
| **Zugriff vor Ort** | Menschen benutzen die Weboberfläche, Skripte und KI-Agenten die Kommandozeile auf dem Rechner; Zugriffstoken, OAuth-Clients und MCP von außen gehören zu Reef | [docs/cli.md](../../docs/cli.md) |
| **Eine eigene Obergrenze** | `JOBS_MAX_PARALLEL` in `.env`, das jede Variante hat, begrenzt die Jobs, die zugleich laufen, bis hinunter auf einen; der Web-Worker braucht keine Grenze, denn es gibt nur einen | [docs/configuration.md](../../docs/configuration.md) |
| **Ein Weg nach oben** | wächst dein Programm über Cove hinaus, bringt es ein Werkzeug samt deinem Code nach Reef, und eine Sicherung bringt die Daten | [docs/installation.md](../../docs/installation.md#moving-to-a-larger-variant) |

Oberfläche, Jobs und Zeitpläne, Module, Anmeldung, Sicherung, Regeln und Tests sind dieselben wie in jeder Variante.

## Wann eine andere Variante besser passt

- **[Aquarium Reef](../reef/README.de.md)**, wenn viele Leute das Programm zugleich benutzen, wenn Skripte oder
  KI-Agenten es von außen erreichen sollen oder wenn die Arbeitsdaten in PostgreSQL, MariaDB oder MySQL liegen.
  Empfohlen ist es für einen Container mit mindestens 1,5 GiB Speicher.
- **Aquarium Atoll**, wenn die Arbeit eine GPU oder mehrere eigene Container braucht. Es ist geplant.

Wenn du unsicher bist, fang mit Cove an: Es kann später nach Reef umziehen, umgekehrt geht es nicht.

## Damit anfangen

Der [Schnellstart](../../README.de.md#schnellstart) führt dich vom Button **Use this template** bis zum ersten Gespräch
mit deinem Agenten. Er fragt dich, welche Variante dein Programm wird, und empfiehlt eine. In deinem Projekt gibt es
diesen Ordner nicht mehr, seine Dateien liegen an ihrem Platz im Projekt, und die Seite „Über“ deines Programms nennt
die Variante.

Wenn du Aquarium selbst entwickelst: Was in diesem Ordner liegt und wie sich die Varianten den Rest teilen, steht in
[docs/development.md](../../docs/development.md#variants).
