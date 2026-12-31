# Fremde Teile und Ausnahmen / Third-party parts and exceptions

Die GPL-3.0 gilt für unseren Code. Sie gilt **nicht** für Folgendes / GPL-3.0 covers our code, but **not** the following:

| Teil / part | Ort / location | Rechte / licence |
|---|---|---|
| Build-Daten von / build data from [MetaBattle](https://metabattle.com/wiki/Raid_Builds) (gekürzt, übersetzt, ergänzt / shortened, translated, extended) | `raidkompass/konfig/builds/metabattle/` | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), siehe / see `LIZENZ.md` |
| Build-Daten von / build data from [Accessibility Wars](https://aw2.help/) (gekürzt, übersetzt, ergänzt / shortened, translated, extended) | `raidkompass/konfig/builds/aw2/` | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), siehe / see `LIZENZ.md`. **Nicht kommerziell**, auch wenn der Code unter der GPL-3.0 steht / **non-commercial**, even though the code is GPL-3.0 |
| Schrift / font Inter, © The Inter Project Authors | `kern/src/kern/ui/web/schrift/`, `server/coach_server/schrift/` | SIL Open Font License 1.1, `LICENSE.txt` im Ordner / in the folder |
| Namen, Beschreibungen und Symbole aus Guild Wars 2 (Symbole nur als Adresse) / names, descriptions and icons from Guild Wars 2 (icons by URL only) | `raidkompass/konfig/` | © ArenaNet LLC. All rights reserved. |
| Name und Logo "Raidkompass" / the name and logo "Raidkompass" | `docs/design/marke/`, `raidkompass/app/web/bilder/`, `server/coach_server/logo-128.png` | nicht unter der GPL, Logo mit KI erstellt / not covered by the GPL, logo made with AI. Veränderte Fassungen bitte unter anderem Namen und Logo / modified versions must use a different name and logo |

Mechanik-Namen und -Kennungen stammen zum Teil aus [Elite Insights](https://github.com/baaron4/GW2-Elite-Insights-Parser)
(MIT, © 2018 baaron4) / some mechanic names and ids come from Elite Insights (MIT, © 2018 baaron4).

Nicht enthalten, aber beim Einrichten oder Bauen geladen / not included, but downloaded during setup or build: Elite Insights
(MIT), .NET (MIT), Velopack (MIT), PyInstaller (GPL-2.0 mit Ausnahme / with exception), pywebview (BSD-3-Clause) und die Pakete aus
/ and the packages in `pyproject.toml` und / and `server/requirements.txt`. Liste der App / the app's own list:
`raidkompass/konfig/lizenzen.json`.
