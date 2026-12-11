"""Avvisa via mail 2 ore prima della prima partita della prossima giornata di Serie A.

Pensato per girare ogni 30 minuti su GitHub Actions. Dati: football-data.org (piano gratuito).
Variabili d'ambiente richieste:
  FOOTBALL_DATA_API_KEY, SMTP_USER, SMTP_PASSWORD, MAIL_TO
Opzionali:
  FORCE_SEND=1  -> invia subito una mail di prova (non aggiorna lo stato)
"""
import json
import os
import smtplib
import sys
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

API_URL = "https://api.football-data.org/v4/competitions/SA/matches"
LEAD = timedelta(hours=2)          # anticipo dell'avviso
MAX_WAIT = timedelta(minutes=30)   # se il controllo parte in anticipo, attende fino a 30 minuti
STATE_FILE = Path("state.json")    # ricorda l'ultima partita già notificata
TZ = ZoneInfo("Europe/Rome")
EXCLUDED = {"POSTPONED", "CANCELLED", "SUSPENDED"}


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def fetch_matches() -> list[dict]:
    resp = requests.get(
        API_URL,
        headers={"X-Auth-Token": os.environ["FOOTBALL_DATA_API_KEY"]},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["matches"]


def next_opening_match(matches: list[dict], now: datetime) -> dict | None:
    """Prima partita (per orario) della prima giornata che non è ancora iniziata."""
    first_by_matchday: dict[int, tuple[datetime, dict]] = {}
    for m in matches:
        if m["status"] in EXCLUDED or m.get("matchday") is None:
            continue
        kickoff = parse_utc(m["utcDate"])
        current = first_by_matchday.get(m["matchday"])
        if current is None or kickoff < current[0]:
            first_by_matchday[m["matchday"]] = (kickoff, m)

    upcoming = [v for v in first_by_matchday.values() if v[0] > now]
    if not upcoming:
        return None
    return min(upcoming, key=lambda v: v[0])[1]


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2))


def send_mail(match: dict, kickoff: datetime, test: bool = False) -> None:
    home, away = match["homeTeam"]["name"], match["awayTeam"]["name"]
    local = kickoff.astimezone(TZ)
    subject = f"{'[PROVA] ' if test else ''}Serie A, giornata {match['matchday']}: {home}-{away} alle {local:%H:%M}"
    body = (
        f"La prima partita della {match['matchday']}ª giornata di Serie A inizia tra circa 2 ore.\n\n"
        f"{home} - {away}\n"
        f"{local:%A %d/%m/%Y, ore %H:%M} (ora italiana)\n"
    )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ["MAIL_TO"]
    msg.set_content(body)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg)


def main() -> int:
    now = datetime.now(timezone.utc)
    match = next_opening_match(fetch_matches(), now)
    if match is None:
        print("Nessuna giornata futura trovata.")
        return 0

    kickoff = parse_utc(match["utcDate"])
    delta = kickoff - now
    print(f"Prossima apertura: giornata {match['matchday']}, "
          f"{match['homeTeam']['name']}-{match['awayTeam']['name']}, "
          f"{kickoff.astimezone(TZ):%d/%m/%Y %H:%M} (tra {delta})")

    if os.environ.get("FORCE_SEND") == "1":
        send_mail(match, kickoff, test=True)
        print("Mail di prova inviata.")
        return 0

    if delta > LEAD + MAX_WAIT:
        print("Ancora troppo presto, nessun avviso.")
        return 0

    state = load_state()
    if state.get("last_notified_match_id") == match["id"]:
        print("Avviso già inviato per questa partita.")
        return 0

    if delta > LEAD:
        wait = (delta - LEAD).total_seconds()
        print(f"Attendo {wait / 60:.0f} minuti per inviare l'avviso a 2 ore esatte dal calcio d'inizio.")
        time.sleep(wait)

    send_mail(match, kickoff)
    save_state({"last_notified_match_id": match["id"]})
    print("Mail inviata.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
