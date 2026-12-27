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
| **Ein Web-Worker** | genau ein Prozess beantwortet die Anfragen, mit höchstens 16 Threads; erneuert wird er in einem ruhigen Moment, und Anfragen, die dabei kommen, warten kurz, statt zu scheitern | [docs/operations.md](../../docs/operations.md#capacity-and-memory) |
| **Ein Schreiber zur selben Zeit** | wer in die internen Datenbanken schreibt, steht in einer Warteschlange und kommt der Reihe nach dran; wer liest, wartet nie | [docs/data.md](../../docs/data.md) |
| **Dokumente in SQLite** | Informationen ohne feste Struktur liegen in SQLites eigenem Schlüssel-Wert-Speicher, den Python mitbringt; eine Sicherung enthält sie als lesbares JSON | [docs/data.md](../../docs/data.md#documents) |
| **Eine Cache-Stufe** | Aquarium Halo hält im Speicher des Prozesses, was oft gelesen wird; bei einem einzigen Web-Worker gibt es niemanden, mit dem er ihn teilen müsste | [docs/architecture.md](../../docs/architecture.md#caches-aquarium-halo) |
| **Eine externe Datenbank in einer Datei** | auf Wunsch eine SQLite-Datei auf einer lokalen Platte für die Arbeitsdaten | [docs/installation.md](../../docs/installation.md#external-database) |
| **Ein Weg nach oben** | wächst dein Programm über Cove hinaus, bringt es ein Werkzeug samt deinem Code nach Reef, und eine Sicherung bringt die Daten | [docs/installation.md](../../docs/installation.md#moving-to-a-larger-variant) |

Oberfläche, Module, Anmeldung, Sicherung, Regeln und Tests sind dieselben wie in jeder Variante.

## Wann eine andere Variante besser passt

- **[Aquarium Reef](../reef/README.de.md)**, wenn viele Leute das Programm zugleich benutzen, wenn Skripte oder
  KI-Agenten es von außen erreichen sollen oder wenn die Arbeitsdaten in PostgreSQL, MariaDB oder MySQL liegen.
- **Aquarium Atoll**, wenn die Arbeit eine GPU oder mehrere eigene Container braucht. Es ist geplant.

Wenn du unsicher bist, fang mit Cove an: Es kann später nach Reef umziehen, umgekehrt geht es nicht.

## Damit anfangen

Der [Schnellstart](../../README.de.md#schnellstart) führt dich vom Button **Use this template** bis zum ersten Gespräch
mit deinem Agenten. Er fragt dich, welche Variante dein Programm wird, und empfiehlt eine. In deinem Projekt gibt es
diesen Ordner nicht mehr, seine Dateien liegen an ihrem Platz im Projekt, und die Seite „Über“ deines Programms nennt
die Variante.

Wenn du Aquarium selbst entwickelst: Was in diesem Ordner liegt und wie sich die Varianten den Rest teilen, steht in
[docs/development.md](../../docs/development.md#variants).
