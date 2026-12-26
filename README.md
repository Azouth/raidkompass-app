# Raidkompass

*English below*

Hi, ich bin Geoffrey. Raidkompass ist meine kostenlose Windows-App für Raids in Guild Wars 2: Sie wertet deine Logs auf
deinem PC aus, zeigt dir, woran du gestorben bist, und erklärt die Bosse mit animierten Guides.

**Du willst sie nur benutzen?** Dann ab auf [raidkompass.de](https://raidkompass.de).

Der Code liegt hier, damit du nachschauen kannst, was die App auf deinem PC macht.

- `raidkompass/`: die App
- `server/`: der Server für Anmeldung, Termine und Raid-Abende
- `kern/`: Fenster und Oberfläche

**Was fehlt:** Boss-Bilder (gehören ArenaNet), ein Teil der Raid-Builds (da habe ich keine Erlaubnis zum Weitergeben), meine
Serverdaten, die Tests und interne Werkzeuge. Selbst gebaut ist die App deshalb nicht exakt dieselbe wie die von der Webseite.

**KI:** Beim Programmieren setze ich KI-Werkzeuge ein. Jede Funktion wird getestet, bevor sie erscheint.

## Selbst starten
Windows, Python ab 3.11:

    python -m venv .venv
    .venv\Scripts\pip install -e ".\kern[ui]" -e ".[server]" pyinstaller
    .venv\Scripts\python -m raidkompass.app.start

Für die Auswertung brauchst du noch Elite Insights, das baut `python -m raidkompass.werkzeuge.ei_bauen` (mit .NET 10 in
`.werkzeuge/dotnet10`). Betreibst du einen eigenen Server, trag in `raidkompass/konfig/app.json` deine eigenen Angaben ein.

## Lizenz
[GPL-3.0](LICENSE), ohne Gewährleistung. Was nicht darunter fällt, steht in [THIRD-PARTY.md](THIRD-PARTY.md).
Fehler gefunden? [CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücke? [SECURITY.md](SECURITY.md).

---

## English

Hi, I'm Geoffrey. Raidkompass is my free Windows app for Guild Wars 2 raids. It reads your logs on your own PC, shows you what
killed you and explains the bosses with animated guides. Just want to use it? Head to [raidkompass.de/en](https://raidkompass.de/en/).

The code is here so you can check what the app does on your PC. Comments are in German.

**What's missing:** boss images (they belong to ArenaNet), some raid builds (I don't have permission to share them), my server
details, the tests and internal tools. So a build from this code isn't exactly the same as the app from the website.

**AI:** I use AI tools for programming. Every feature is tested before it's released.

Licensed under [GPL-3.0](LICENSE), without warranty. Exceptions are in [THIRD-PARTY.md](THIRD-PARTY.md).

---

Unofficial fan project, not affiliated with ArenaNet or NCSOFT. © ArenaNet LLC. All rights reserved. NCSOFT, ArenaNet, Guild
Wars and Guild Wars 2 and all associated logos and designs are trademarks or registered trademarks of NCSOFT Corporation.
