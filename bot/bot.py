"""Bot ArchiWorld v0 — raccoglie gli annunci di stage ogni mattina.

Uso:  python bot/bot.py            (giro completo)
      python bot/bot.py --solo-feed (solo i portali con elenco pubblico, veloce)

Cosa fa:
1. Portali con elenco pubblico (bot/feeds.json): legge tutti gli annunci e tiene
   quelli che sono stage (intern, stage, praktikum, tirocinio...).
2. Tutte le altre pagine ufficiali di data/stage.json: le scarica e confronta il
   testo con quello di ieri. Se cambia, lo segnala da ricontrollare.
3. Ogni annuncio nuovo riceve "visibile_dal" = prossime 09:00 ora di Parigi.
   Il sito lo mostra solo da quel minuto in poi.
4. Scrive data/annunci.json, bot/stato/*.json e un rapporto in bot/rapporti/.

Il bot non inventa niente: salva titolo, sede e link così come sono nella fonte.
"""
import hashlib
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
BOT = ROOT / "bot"
STATO = BOT / "stato"
RAPPORTI = BOT / "rapporti"
PARIGI = ZoneInfo("Europe/Paris")
ORA_PUBBLICAZIONE = 9  # 09:00 Parigi
UA = {"User-Agent": "Mozilla/5.0 (compatible; ArchiWorld-stage-bot/0.1)"}
TIMEOUT = 25
PAUSA = 1.0  # secondi tra una richiesta e l'altra allo stesso sito: gentili con i siti
SITI_INSIEME = 12  # siti diversi letti in parallelo (con centinaia di pagine il giro in fila non finirebbe)

PAROLE_STAGE = re.compile(
    r"\b(intern|interns|internship|internships|stage|stagiaire|stagiair|praktik\w*|tirocin\w*|"
    r"trainee|traineeship|placement|fellowship|werkstudent|working student|summer student|year out|part 1)\b",
    re.I,
)


def adesso():
    return datetime.now(PARIGI)


def prossime_nove(t):
    """Le prossime 09:00 di Parigi a partire da t (oggi se è prima delle 9, sennò domani)."""
    nove = t.replace(hour=ORA_PUBBLICAZIONE, minute=0, second=0, microsecond=0)
    return nove if t <= nove else nove + timedelta(days=1)


def carica(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def salva(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


SESSION = requests.Session()
SESSION.headers.update(UA)


def get(url, tentativi=2):
    for i in range(tentativi):
        try:
            r = SESSION.get(url, timeout=TIMEOUT)
            if r.status_code == 429 and i + 1 < tentativi:  # troppe richieste: aspetta e riprova
                time.sleep(10)
                continue
            r.raise_for_status()
            return r
        except requests.exceptions.SSLError:
            if i + 1 == tentativi:
                raise
            time.sleep(3)


def segna_errore(errori, url, t0):
    """Conta i giorni diversi di fila in cui una fonte non risponde (non i giri)."""
    oggi = t0.date().isoformat()
    e = errori.get(url)
    if not isinstance(e, dict):  # formato vecchio: solo un numero
        e = {"giorni": 0, "ultimo": None}
    if e["ultimo"] != oggi:
        e = {"giorni": e["giorni"] + 1, "ultimo": oggi}
    errori[url] = e
    return e["giorni"]


# ---------- lettori dei portali ----------

def leggi_personio(url):
    root = ET.fromstring(get(url).content)
    out = []
    for p in root.findall("position"):
        pid = p.findtext("id")
        base = url.split("/xml")[0]
        out.append({"id": pid, "titolo": p.findtext("name") or "", "sede": p.findtext("office") or "",
                    "tipo_contratto": p.findtext("recruitingCategory") or "", "link": f"{base}/job/{pid}"})
    return out


def leggi_recruitee(url):
    out = []
    for o in get(url).json().get("offers", []):
        out.append({"id": str(o.get("id")), "titolo": o.get("title", ""),
                    "sede": o.get("location") or o.get("city") or "",
                    "tipo_contratto": o.get("employment_type_code") or "", "link": o.get("careers_url", "")})
    return out


def leggi_teamtailor(url):
    root = ET.fromstring(get(url).content)
    out = []
    for it in root.iter("item"):
        link = it.findtext("link") or ""
        out.append({"id": it.findtext("guid") or link, "titolo": it.findtext("title") or "",
                    "sede": "", "tipo_contratto": "", "link": link})
    return out


def leggi_lever(url):
    out = []
    for o in get(url).json():
        c = o.get("categories", {})
        out.append({"id": o.get("id"), "titolo": o.get("text", ""), "sede": c.get("location", ""),
                    "tipo_contratto": c.get("commitment", ""), "link": o.get("hostedUrl", "")})
    return out


def leggi_greenhouse(url):
    out = []
    for j in get(url).json().get("jobs", []):
        out.append({"id": str(j.get("id")), "titolo": j.get("title", ""),
                    "sede": (j.get("location") or {}).get("name", ""), "tipo_contratto": "",
                    "link": j.get("absolute_url", "")})
    return out


def leggi_successfactors(url):
    """Portali SAP SuccessFactors (jobs.ferrari.com e simili): feed RSS pubblico di una ricerca.
    url es. https://jobs.ferrari.com/services/rss/job/?locale=en_US&keywords=(internship)
    Il titolo arriva come "Ruolo (Sede, PAESE)": la sede va nel suo campo."""
    root = ET.fromstring(get(url).content)
    out, visti = [], set()
    for it in root.iter("item"):
        link = (it.findtext("link") or "").split("?")[0]  # via i parametri di tracciamento del feed
        m = re.search(r"/(\d{6,})/?$", link)
        jid = m.group(1) if m else link
        titolo = it.findtext("title") or ""
        if titolo in visti:  # il feed ripete ogni annuncio (una copia per lingua, ID diversi)
            continue
        visti.add(titolo)
        sm = re.match(r"^(.*)\s\(([^()]*)\)\s*$", titolo)
        out.append({"id": jid, "titolo": sm.group(1) if sm else titolo, "sede": sm.group(2) if sm else "",
                    "tipo_contratto": "", "link": link})
    return out


def leggi_workday(url):
    """Portali Workday: API pubblica del sito carriere (la stessa che usa la pagina).
    url es. https://dyson.wd3.myworkdayjobs.com/wday/cxs/dyson/Careers/jobs#intern
    (dopo # il testo da cercare). Legge fino a 100 risultati."""
    base, _, cerca = url.partition("#")
    sito = base.split("/wday/cxs/")[0] + "/" + base.rstrip("/").split("/")[-2]
    out, offset = [], 0
    while offset < 100:
        r = SESSION.post(base, json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": cerca or "intern"},
                         timeout=TIMEOUT)
        r.raise_for_status()
        posts = r.json().get("jobPostings", [])
        for p in posts:
            path = p.get("externalPath", "")
            out.append({"id": path.rsplit("_", 1)[-1] or path, "titolo": p.get("title", ""),
                        "sede": p.get("locationsText", ""), "tipo_contratto": "", "link": sito + path})
        if len(posts) < 20:
            break
        offset += 20
        time.sleep(PAUSA)
    return out


def leggi_smartrecruiters(url):
    """SmartRecruiters: API pubblica. url es. https://api.smartrecruiters.com/v1/companies/BoschGroup/postings?q=intern"""
    azienda = url.split("/companies/")[1].split("/")[0]
    out = []
    for p in get(url + ("&" if "?" in url else "?") + "limit=100").json().get("content", []):
        loc = p.get("location") or {}
        out.append({"id": str(p.get("id")), "titolo": p.get("name", ""),
                    "sede": ", ".join(x for x in (loc.get("city"), loc.get("country", "").upper()) if x),
                    "tipo_contratto": (p.get("typeOfEmployment") or {}).get("label", ""),
                    "link": f"https://jobs.smartrecruiters.com/{azienda}/{p.get('id')}"})
    return out


LETTORI = {"personio": leggi_personio, "recruitee": leggi_recruitee, "teamtailor": leggi_teamtailor,
           "lever": leggi_lever, "greenhouse": leggi_greenhouse, "successfactors": leggi_successfactors,
           "workday": leggi_workday, "smartrecruiters": leggi_smartrecruiters}

# Nelle aziende grandi (auto, prodotto, moda) escono anche stage di contabilità, HR, vendite: fuori dal pubblico
# di ArchiWorld. Per questi feed ("includi": true) si tengono solo gli stage con parole tecniche o di progetto;
# "includi" può anche essere una regex propria (es. Prada: solo store design e architettura). "escludi" toglie il resto.
INCLUDI_TECNICO = (r"\b(engineer\w*|ingegner\w*|design\w*|technolog\w*|technical|r&d|prototyp\w*|development|"
                   r"cad|cae|cfd|aerodynam\w*|vehicle|chassis|powertrain|material\w*|mechanic\w*|mechatronic\w*|"
                   r"structur\w*|architect\w*|interior\w*|exterior\w*|store planning|construction|facilit\w*|bim|"
                   r"concept|model\w*|cmf|colou?r|industriali[sz]\w*|konstruktion|entwicklung|progett\w*|product)\b")


def e_stage(a):
    return bool(PAROLE_STAGE.search(a["titolo"]) or PAROLE_STAGE.search(a.get("tipo_contratto", "")))


def tieni(a, f):
    if not e_stage(a):
        return False
    inc = f.get("includi")
    if inc and not re.search(INCLUDI_TECNICO if inc is True else inc, a["titolo"], re.I):
        return False
    esc = f.get("escludi")
    return not (esc and re.search(esc, a["titolo"], re.I))


# ---------- controllo pagine ----------

def testo_pagina(html):
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
        t.decompose()
    testo = " ".join(soup.get_text(" ").split())
    # togli numeri che cambiano a ogni visita (orari, contatori) per non avere falsi allarmi
    return re.sub(r"\d{1,2}:\d{2}(:\d{2})?", "", testo)


def leggi_sito(voci):
    """Legge una dopo l'altra le pagine di uno stesso sito. Ritorna [(voce, testo, errore)]."""
    out = []
    for s in voci:
        try:
            out.append((s, testo_pagina(get(s["url"]).text), None))
        except Exception as e:  # noqa: BLE001 — un sito giù non deve fermare gli altri
            out.append((s, None, e))
        time.sleep(PAUSA)
    return out


def main():
    solo_feed = "--solo-feed" in sys.argv
    t0 = adesso()
    visibile = prossime_nove(t0).isoformat()
    stage = json.loads((ROOT / "data" / "stage.json").read_text(encoding="utf-8"))["stage"]
    cfg = json.loads((BOT / "feeds.json").read_text(encoding="utf-8"))
    feeds, salta = cfg["feeds"], cfg.get("salta", {})

    annunci = carica(ROOT / "data" / "annunci.json", {"annunci": []})
    noti = {(a["fonte_id"], a["id"]): a for a in annunci["annunci"]}
    pagine = carica(STATO / "pagine.json", {})
    errori = carica(STATO / "errori.json", {})

    nuovi, spariti, cambiate, falliti = [], [], [], []
    visti = set()

    # 1. portali
    for f in feeds:
        try:
            lista = [a for a in LETTORI[f["tipo"]](f["url"]) if tieni(a, f)]
            errori.pop(f["url"], None)
        except Exception as e:  # noqa: BLE001 — un sito giù non deve fermare gli altri
            n = segna_errore(errori, f["url"], t0)
            falliti.append((f["org"], f["url"], str(e)[:120], n))
            visti.update(k for k in noti if k[0] == f["stage_id"])  # non cancellare per un errore
            continue
        for a in lista:
            k = (f["stage_id"], a["id"])
            visti.add(k)
            if k not in noti:
                rec = {"fonte_id": f["stage_id"], "org": f["org"], **a,
                       "trovato_il": t0.isoformat(timespec="minutes"), "visibile_dal": visibile}
                noti[k] = rec
                nuovi.append(rec)
        time.sleep(PAUSA)

    for k in list(noti):
        if k not in visti:
            spariti.append(noti.pop(k))

    # 2. pagine ufficiali
    if not solo_feed:
        feed_ids = {f["stage_id"] for f in feeds}
        siti = {}
        for s in stage:
            if s["id"] in feed_ids or s["id"] in salta or s["url"].lower().endswith(".pdf"):
                continue
            siti.setdefault(urlparse(s["url"]).netloc, []).append(s)
        with ThreadPoolExecutor(SITI_INSIEME) as pool:
            letti = [x for gruppo in pool.map(leggi_sito, siti.values()) for x in gruppo]
        for s, testo, err in letti:
            url = s["url"]
            if err is not None:
                n = segna_errore(errori, url, t0)
                falliti.append((s["org"], url, str(err)[:120], n))
                continue
            h = hashlib.sha256(testo.encode()).hexdigest()
            prima = pagine.get(url)
            if prima and prima["hash"] != h:
                cambiate.append((s["org"], url))
            pagine[url] = {"hash": h, "controllata": t0.isoformat(timespec="minutes"),
                           "parole_stage": len(PAROLE_STAGE.findall(testo))}
            errori.pop(url, None)

    annunci = {"aggiornato": t0.isoformat(timespec="minutes"),
               "annunci": sorted(noti.values(), key=lambda a: (a["org"], a["titolo"]))}
    salva(ROOT / "data" / "annunci.json", annunci)
    salva(STATO / "pagine.json", pagine)
    salva(STATO / "errori.json", errori)

    # 3. rapporto
    righe = [f"# Giro del {t0:%d/%m/%Y %H:%M} (Parigi)", "",
             f"Novità visibili sul sito dalle {prossime_nove(t0):%d/%m %H:%M}.", "",
             f"## Annunci di stage nuovi: {len(nuovi)}"]
    righe += [f"- **{a['org']}** — {a['titolo']} ({a['sede'] or 'sede non indicata'}) {a['link']}" for a in nuovi] or ["- nessuno"]
    righe += ["", f"## Annunci spariti: {len(spariti)}"]
    righe += [f"- {a['org']} — {a['titolo']}" for a in spariti] or ["- nessuno"]
    if not solo_feed:
        righe += ["", f"## Pagine cambiate da ricontrollare: {len(cambiate)}"]
        righe += [f"- {o}: {u}" for o, u in cambiate] or ["- nessuna (o primo giro: si confronta da domani)"]
    righe += ["", f"## Fonti non raggiunte: {len(falliti)}"]
    righe += [f"- {o} ({n} giorni di fila){' ⚠️ da sistemare' if n >= 3 else ''}: {err}" for o, u, err, n in falliti] or ["- nessuna"]
    RAPPORTI.mkdir(parents=True, exist_ok=True)
    (RAPPORTI / f"{t0:%Y-%m-%d}.md").write_text("\n".join(righe) + "\n", encoding="utf-8")

    print(f"nuovi {len(nuovi)} · spariti {len(spariti)} · pagine cambiate {len(cambiate)} · "
          f"fonti non raggiunte {len(falliti)} · annunci attivi {len(noti)}")


if __name__ == "__main__":
    main()
