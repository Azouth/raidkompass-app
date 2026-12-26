# Server-Image des Raidkompass. Baukontext ist das Paket von werkzeuge/aufspielen.py
# (coach_server/, kern/ mit __init__.py und sqlite_schema.py, raidkompass/ nur mit Guide- und Plan-Pruefung und Wingman-Abrufgrenzen,
# Rechtstexten (deutsch und englisch) und ihrer Pruefung in uebersetzung.py, requirements.txt).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Eigener Benutzer ohne Anmeldung: ein Fehler im Server gibt keine Root-Rechte im Container.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin coach

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt
# Bricht den Bau ab, wenn SQLCipher oder age im Image nicht laden (sqlcipher3 bringt SQLCipher im
# Wheel mit, manylinux_2_28; ohne beides startet der Server mit LOGIN_MODUS=discord nicht).
RUN python -c "from sqlcipher3 import dbapi2; import pyrage; c = dbapi2.connect(':memory:'); print('SQLCipher', c.execute('PRAGMA cipher_version').fetchone()[0])"
# Ebenso resvg (Glas-Bilder) und die Zeitzonen der Gilden.
RUN python -c "import resvg_py; from zoneinfo import ZoneInfo; ZoneInfo('Europe/Berlin'); print('resvg', resvg_py.__name__)"
COPY kern/ kern/
COPY raidkompass/ raidkompass/
COPY coach_server/ coach_server/

USER coach
# HOST 0.0.0.0 nur im Container-Netz: nach aussen veroeffentlicht compose.yaml allein Caddy.
ENV HOST=0.0.0.0 \
    PORT=8080 \
    DATENBANK=/daten/coach.db
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"]
CMD ["python", "-m", "coach_server"]
