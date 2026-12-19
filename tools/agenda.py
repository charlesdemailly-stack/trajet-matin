#!/usr/bin/env python3
"""Lit un ou plusieurs agendas iCal (adresses secrètes dans l'environnement), garde les événements d'aujourd'hui et des 2 jours suivants,
puis les CHIFFRE (AES-GCM, clé dérivée de la phrase de passe) avant publication : le dépôt étant public, rien n'est lisible sans la phrase.
Variables : AGENDA_ICAL_URL, AGENDA_ICAL_URL_2, … ; AGENDA_PASSPHRASE.  Usage : agenda.py sortie.json"""
import base64, json, os, re, sys, unicodedata, urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import icalendar, recurring_ical_events
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

OUT = sys.argv[1]
TZ = ZoneInfo("Europe/Paris")
ITER = 200000

def norm(p):  # même règle que dans la page : minuscules, sans accents, espaces simplifiés
    p = unicodedata.normalize("NFD", p)
    p = "".join(c for c in p if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", p.lower()).strip()

def key_for(pw, salt):
    return PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(norm(pw).encode())

pw = os.environ.get("AGENDA_PASSPHRASE", "")
urls = [os.environ[k] for k in sorted(os.environ, key=lambda k: (len(k), k)) if re.fullmatch(r"AGENDA_ICAL_URL(_\d+)?", k) and os.environ[k].strip()]
if not pw or not urls:
    print("secrets manquants"); sys.exit(1)

now = datetime.now(TZ) if not os.environ.get("FAKE_NOW") else datetime.fromisoformat(os.environ["FAKE_NOW"])
start = datetime.combine(now.date(), datetime.min.time(), TZ)
end = start + timedelta(days=3)
events = []
for n, u in enumerate(urls):
    req = urllib.request.Request(u.strip(), headers={"User-Agent": "trajet-matin-agenda"})
    cal = icalendar.Calendar.from_ical(urllib.request.urlopen(req, timeout=40).read())
    for ev in recurring_ical_events.of(cal).between(start, end):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s = ev["DTSTART"].dt
        e = ev["DTEND"].dt if "DTEND" in ev else s
        allday = not isinstance(s, datetime)
        loc = str(ev.get("LOCATION", "") or "").strip().split("\n")[0]
        if loc.startswith("http"):
            host = re.sub(r"^https?://([^/]+).*", r"\1", loc)
            loc = "Zoom" if "zoom" in host else "Visio" if re.search(r"meet|teams|webex", host) else host
        item = {"t": str(ev.get("SUMMARY", "") or "Sans titre"), "l": loc[:60], "src": n}
        if allday:
            item.update(d=s.isoformat(), d2=(e - timedelta(days=1)).isoformat() if isinstance(e, date) else s.isoformat(), a=1)
        else:
            item.update(s=s.astimezone(TZ).isoformat(timespec="minutes"), e=e.astimezone(TZ).isoformat(timespec="minutes"))
        events.append(item)
events.sort(key=lambda x: (x.get("s") or x["d"] + "T00:00", x["t"]))
plain = json.dumps({"events": events}, ensure_ascii=False, separators=(",", ":"))

try:  # rien de changé ? on ne republie pas
    old = json.load(open(OUT))
    k = key_for(pw, base64.b64decode(old["salt"]))
    if AESGCM(k).decrypt(base64.b64decode(old["iv"]), base64.b64decode(old["ct"]), None).decode() == plain and \
       datetime.now(timezone.utc) - datetime.fromisoformat(old["updated"].replace("Z", "+00:00")) < timedelta(hours=1):
        print("inchangé"); sys.exit(0)
except Exception:
    pass

salt, iv = os.urandom(16), os.urandom(12)
ct = AESGCM(key_for(pw, salt)).encrypt(iv, plain.encode(), None)
b = lambda x: base64.b64encode(x).decode()
json.dump({"v": 1, "iter": ITER, "salt": b(salt), "iv": b(iv), "ct": b(ct), "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, open(OUT, "w"))
print("agenda publié :", len(events), "événements")
