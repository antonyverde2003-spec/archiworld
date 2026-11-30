"""Manda su Telegram il riepilogo degli stage alle 09:00 di Parigi.

Uso:  python bot/notifica.py            manda subito
      python bot/notifica.py --attendi  se sono prima delle 9:00, aspetta fino alle 9:00:00 e poi manda

Servono due variabili d'ambiente (su GitHub: Settings → Secrets → Actions):
  TELEGRAM_TOKEN    il token che ti dà @BotFather
  TELEGRAM_CHAT_ID  il tuo id numerico (te lo dice @userinfobot)
Senza queste il messaggio viene solo stampato, non inviato.
"""
import html
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
PARIGI = ZoneInfo("Europe/Paris")
SITO = "https://archiworld.eu/"
MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]


def d(s):
    p = [int(x) for x in s.split("-")]
    return datetime(p[0], p[1], p[2] if len(p) > 2 else 1, tzinfo=PARIGI).date()


def fmt(x):
    return f"{x.day} {MESI[x.month - 1]}"


def componi(oggi):
    stage = json.loads((ROOT / "data" / "stage.json").read_text(encoding="utf-8"))["stage"]
    ann = json.loads((ROOT / "data" / "annunci.json").read_text(encoding="utf-8"))["annunci"]
    e = html.escape

    nuovi = [a for a in ann if datetime.fromisoformat(a["visibile_dal"]).astimezone(PARIGI).date() == oggi]
    # scadenze vere (bandi e annunci, non candidature spontanee) entro 7 giorni
    scad = sorted(
        [(d(s["chiude"]), s) for s in stage
         if s.get("chiude") and s.get("offerta") in ("bando", "annuncio") and 0 <= (d(s["chiude"]) - oggi).days <= 7],
        key=lambda x: x[0])
    # bandi che riaprono questo mese (secondo l'ultimo ciclo noto)
    riaprono = [s for s in stage if s.get("prossimo") and s.get("offerta") == "bando"
                and s["prossimo"]["mese"] == f"{oggi.year}-{oggi.month:02d}"]

    r = [f"<b>ArchiWorld · {fmt(oggi)}</b>", ""]
    if nuovi:
        r.append(f"🆕 <b>Stage nuovi: {len(nuovi)}</b>")
        r += [f"• <a href=\"{e(a['link'])}\">{e(a['org'])} — {e(a['titolo'])}</a>" for a in nuovi[:15]]
        if len(nuovi) > 15:
            r.append(f"… e altri {len(nuovi) - 15} sul sito")
    else:
        r.append("Nessuno stage nuovo stamattina.")
    if scad:
        r += ["", "⏳ <b>Scadono entro 7 giorni</b>"]
        r += [f"• {fmt(x)} — <a href=\"{e(s['url'])}\">{e(s['org'])}</a>: {e(s['programma'])}" for x, s in scad]
    if riaprono:
        r += ["", "📅 <b>Bandi che riaprono questo mese</b> (stima dal ciclo scorso)"]
        r += [f"• {e(s['org'])}: {e(s['programma'])}" for s in riaprono]
    r += ["", f"<a href=\"{SITO}\">Apri il tracker</a>"]
    return "\n".join(r)


FILE_ULTIMA = ROOT / "bot" / "stato" / "notifica.json"
FINESTRA_MIN = 15  # in modalità --attendi manda solo tra le 09:00 e le 09:15: mai a orari sbagliati


def main():
    ora = datetime.now(PARIGI)
    if "--attendi" in sys.argv:
        # GitHub può far partire i job programmati con ore di ritardo: in quel caso meglio saltare
        # che mandare la notifica alle 18. Una sola notifica al giorno.
        oggi = ora.date().isoformat()
        if FILE_ULTIMA.exists() and json.loads(FILE_ULTIMA.read_text(encoding="utf-8")).get("ultima") == oggi:
            print("notifica di oggi già inviata: niente da fare")
            return
        nove = ora.replace(hour=9, minute=0, second=0, microsecond=0)
        if ora > nove + timedelta(minutes=FINESTRA_MIN):
            print(f"sono le {ora:%H:%M} di Parigi, fuori dalla finestra 09:00-09:{FINESTRA_MIN:02d}: non mando")
            return
        if ora < nove:
            attesa = (nove - ora).total_seconds()
            print(f"aspetto {attesa / 60:.0f} minuti, fino alle 09:00 di Parigi")
            time.sleep(attesa)
            ora = datetime.now(PARIGI)
    testo = componi(ora.date())
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("TELEGRAM_TOKEN o TELEGRAM_CHAT_ID mancanti: non invio. Messaggio:\n")
        print(testo)
        return
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20,
                      data={"chat_id": chat, "text": testo, "parse_mode": "HTML",
                            "disable_web_page_preview": "true"})
    if not r.ok:
        # non stampare mai il token: solo il codice e la descrizione dell'errore
        print("Telegram ha rifiutato il messaggio:", r.status_code, r.json().get("description", ""))
        sys.exit(1)
    print(f"inviato alle {datetime.now(PARIGI):%H:%M:%S} (Parigi)")
    if "--attendi" in sys.argv:
        FILE_ULTIMA.write_text(json.dumps({"ultima": ora.date().isoformat()}) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
