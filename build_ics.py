import io, re, sys, time, requests
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from pypdf import PdfReader

# ---------- CONFIG ----------
OWN = {"Bionics Buccinasco", "C R A C BIONICS"}
UISP_TEAM = "Bionics Buccinasco"
UISP_TEAMS = ["Bionics Buccinasco", "EDILPLUS Basket Corsico U 13", "Centro Asteria U13",
              "U13 Starsteam BLU", "STARSTEAM U13 M", "NCS CORSICO U13"]
UISP_SITE = "https://gestionalepallacanestro.uisp.it"
UISP_BASE = UISP_SITE + "/milano/70/130"

FIP_PDF = "https://backend.fip.it/api/v1/calendario.pdf"
FIP_PARAMS = {"comitato_codice": "RLO", "regione_codice": "LO", "sesso": "M",
              "codice_campionato": "U13S/M", "codice_fase": "3", "codice_girone": "87383",
              "codice_andata_ritorno": "1", "giornata": "1"}
FIP_TEAM = "C R A C BIONICS"
FIP_TEAMS = ["CENTRO SCHUSTER MILANO", "VIRTUS BINASCO", "PALL. MELEGNANO",
             "NUOVA OLYMPIA BK VOGHERA", "C R A C BIONICS",
             "BASKET PIOLTELLO", "BASKET LODI"]

# Partite rinviate: uid -> data/ora che il sito mostra ADESSO ("AAAA-MM-GG HH:MM", ora italiana).
# Finché il sito mostra esattamente quella data/ora, la partita resta nascosta nel calendario.
# Appena il sito la cambia (o la toglie), la partita torna da sola. Quando è riprogrammata, puoi cancellare la riga.
# Esempio: "fip-013348@basket-u13": "2026-12-02 18:00",
RINVIATE = {
}

# Modifiche manuali (orario/campo cambiati ma il sito non è aggiornato):
#   uid -> {"sito": data/ora che il sito mostra ADESSO, "start": data/ora vera, "loc": campo (facoltativo), "note": testo nel titolo (facoltativo)}
# La modifica vale solo finché il sito mostra ancora la data/ora "sito". Quando il sito viene aggiornato, vince il sito.
MODIFICHE = {
    "uisp-10030@basket-u13": {"sito": "2026-12-13 11:45", "start": "2026-12-13 09:30", "note": "orario anticipato"},
}

# Inizio stagione: una data PRIMA di questa è considerata un errore di battitura sull'anno (es. 2026 al posto di 2027)
SEASON_START = datetime(2026, 8, 1, tzinfo=ZoneInfo("Europe/Rome"))
# ----------------------------

MESI = {m: i + 1 for i, m in enumerate(
    "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split())}
GIORNI = {"lun": 0, "mar": 1, "mer": 2, "gio": 3, "ven": 4, "sab": 5, "dom": 6}
TZ, UTC = ZoneInfo("Europe/Rome"), ZoneInfo("UTC")
HDR = {"User-Agent": "Mozilla/5.0 (calendario-basket)"}


def get(url, **kw):
    """GET con 4 tentativi e pause crescenti (10s, 20s, 30s)."""
    last = None
    for i in range(4):
        try:
            r = requests.get(url, headers=HDR, timeout=(15, 45), **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            print(f"Tentativo {i + 1}/4 fallito ({e.__class__.__name__})")
            if i < 3:
                time.sleep(10 * (i + 1))
    raise last


def titolo(label, home, away):
    def nome(n):
        if n in OWN:
            return "Bionics"
        return n.title() if label == "FIP" else n
    return f"🏀 [{label}] {nome(home)} - {nome(away)}"


def scrape_uisp():
    rx = re.compile(r"(\d{1,2}) ([a-zà]+) (\d{4}) \((\w+)\) (\d{2}):(\d{2}) (.+)$", re.I)
    out = {}
    for rnd in (1, 2):
        for n in range(1, 6):
            r = get(UISP_BASE, params={"round": rnd, "roundnumber": n})
            for a in BeautifulSoup(r.text, "html.parser").select("a[href*='/130/']"):
                txt = " ".join(a.get_text(" ").split())
                if UISP_TEAM not in txt:
                    continue
                m = rx.search(txt)
                if not m:
                    continue
                g, mese, y, wd, hh, mm, venue = m.groups()
                if mese.lower() not in MESI:
                    continue
                start = datetime(int(y), MESI[mese.lower()], int(g), int(hh), int(mm), tzinfo=TZ)
                if start < SEASON_START:
                    # Errore di battitura sull'anno nel sito UISP: assumo l'anno successivo
                    fixed = start.replace(year=start.year + 1)
                    ok = GIORNI.get(wd.lower()[:3]) == fixed.weekday()
                    print(f"ATTENZIONE: data UISP {start:%d/%m/%Y} prima dell'inizio stagione, corretta in "
                          f"{fixed:%d/%m/%Y} (giorno della settimana {'coerente' if ok else 'NON coerente'})")
                    start = fixed
                pre = txt[:m.start()]
                opp = next((t for t in UISP_TEAMS if t != UISP_TEAM and t in pre), "?")
                casa = opp == "?" or pre.find(UISP_TEAM) < pre.find(opp)
                home, away = (UISP_TEAM, opp) if casa else (opp, UISP_TEAM)
                href = a["href"]
                if href.startswith("/"):
                    href = UISP_SITE + href
                mid = href.rstrip("/").split("/")[-1]
                out[f"uisp-{mid}@basket-u13"] = (start, titolo("UISP", home, away), venue, href)
    return out


def scrape_fip():
    r = get(FIP_PDF, params=FIP_PARAMS)
    text = " ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)
    text = re.sub(r"\s+", " ", text)
    t = "|".join(re.escape(x) for x in sorted(FIP_TEAMS, key=len, reverse=True))
    rx = re.compile(
        rf"(\d{{6}}) ({t}) ({t}) (\d{{2}})/(\d{{2}})/(\d{{2}}) - (\d{{2}}):(\d{{2}}) (.+?)"
        r"(?= \d{6} | \d Giornata| pag\. \d+ di \d+|$)")
    out = {}
    for m in rx.finditer(text):
        num, home, away, d, mo, y, hh, mm, venue = m.groups()
        if FIP_TEAM not in (home, away):
            continue
        start = datetime(2000 + int(y), int(mo), int(d), int(hh), int(mm), tzinfo=TZ)
        out[f"fip-{num}@basket-u13"] = (start, titolo("FIP", home, away), venue.strip(), r.url)
    return out


def esc(s):
    return s.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")


uisp = scrape_uisp()
# FIP non bloccante: a fine fase il PDF calendario può sparire in attesa del nuovo girone.
# Se non risponde, aggiorniamo comunque l'UISP e conserviamo le partite FIP già nel .ics.
fip, fip_preservate = {}, []
try:
    fip = scrape_fip()
except Exception as e:
    print(f"ATTENZIONE: FIP non raggiungibile ({type(e).__name__}: {e}); aggiorno solo UISP, FIP conservate dal file esistente")
if not fip:
    try:
        vecchio = open("partite.ics", encoding="utf-8").read()
        fip_preservate = [b for b in re.findall(r"BEGIN:VEVENT\r?\n.*?END:VEVENT", vecchio, re.S)
                          if "UID:fip-" in b]
        print(f"FIP: nessuna partita nuova, conservo {len(fip_preservate)} eventi FIP esistenti")
    except FileNotFoundError:
        print("FIP: nessuna partita e nessun file esistente da conservare")
print("UISP:", len(uisp), "| FIP:", len(fip))
if not uisp:
    sys.exit("UISP non ha restituito partite: file NON aggiornato")

events = {**uisp, **fip}
for uid, when in RINVIATE.items():
    ev = events.get(uid)
    if ev is None:
        print(f"Rinviata {uid}: non presente sul sito (resta nascosta, tornerà quando verrà riprogrammata)")
    elif ev[0].strftime("%Y-%m-%d %H:%M") == when:
        del events[uid]
        print(f"Rinviata {uid}: il sito mostra ancora {when} -> nascosta")
    else:
        print(f"Rinviata {uid}: NUOVA data sul sito {ev[0]:%d/%m/%Y %H:%M} -> torna nel calendario (puoi cancellare la riga da RINVIATE)")
for uid, m in MODIFICHE.items():
    ev = events.get(uid)
    if ev is None:
        print(f"Modifica {uid}: partita non presente sul sito, ignorata")
        continue
    st, title, venue, url = ev
    if st.strftime("%Y-%m-%d %H:%M") != m["sito"]:
        print(f"Modifica {uid}: il sito ora mostra {st:%d/%m/%Y %H:%M} (non più {m['sito']}) -> vale il sito, puoi cancellare la riga")
        continue
    new_start = datetime.strptime(m["start"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    if m.get("note"):
        title += f" ({m['note']})"
    events[uid] = (new_start, title, m.get("loc", venue), url)
    print(f"Modifica {uid}: {st:%d/%m %H:%M} -> {new_start:%d/%m %H:%M}")

F = "%Y%m%dT%H%M%SZ"
now = datetime.now(UTC).strftime(F)
out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Basket U13//IT", "CALSCALE:GREGORIAN",
       "X-WR-CALNAME:Basket U13 - Partite", "X-WR-TIMEZONE:Europe/Rome",
       "REFRESH-INTERVAL;VALUE=DURATION:PT3H", "X-PUBLISHED-TTL:PT3H"]
for uid, (st, title, venue, url) in sorted(events.items(), key=lambda x: x[1][0]):
    out += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now}",
            f"DTSTART:{st.astimezone(UTC).strftime(F)}",
            f"DTEND:{(st + timedelta(minutes=90)).astimezone(UTC).strftime(F)}",
            f"SUMMARY:{esc(title)}", f"LOCATION:{esc(venue)}", f"URL:{url}",
            "BEGIN:VALARM", "TRIGGER:-PT90M", "ACTION:DISPLAY", "DESCRIPTION:Partita", "END:VALARM",
            "END:VEVENT"]
for blocco in fip_preservate:
    out += blocco.replace("\r\n", "\n").split("\n")
out.append("END:VCALENDAR")
open("partite.ics", "w", encoding="utf-8", newline="").write("\r\n".join(out) + "\r\n")
