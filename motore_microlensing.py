#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
motore_microlensing.py – Lenti gravitazionali in diretta 1.0 (motore, senza finestra)
© 2026 Edoardo Battistel · licenza BSD-3

- elenchi degli eventi: OGLE Early Warning System (lenses.par, OGLE-III 2002–2009 e OGLE-IV 2011–oggi)
  e KMTNet (listpage.dat, 2016–oggi); pianeti pubblicati dal NASA Exoplanet Archive;
- curve di luce: OGLE phot.dat (I) e KMTNet pySIS (pysis.tar.gz, flusso differenziale, solo banda I);
- adattamento del modello di Paczyński (lente puntiforme, sorgente puntiforme) a uno o più insiemi di dati,
  con flusso della sorgente e del fondo per ogni insieme, errori ricalibrati e punti isolati scartati;
- ricerca di anomalie (gruppi di punti consecutivi dallo stesso lato del modello: lente doppia o pianeta);
- massa probabile della lente dal solo tE con un modello semplice della Galassia (Monte Carlo);
- grafici (curva, massa, cielo), scheda PDF/PNG e CSV in inglese.
Rete: solo IPv4, tempo massimo per ogni richiesta, cache su disco (anni passati per sempre, anno in corso 6 ore).
"""
import csv
import io
import json
import math
import os
import re
import socket
import tarfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

VERSIONE = "1.0"
NOME_EN = "Live gravitational microlensing"
FIRMA = "© 2026 Edoardo Battistel"
UA = "LentiGravitazionali/1.0 (Astropy personal project; python-urllib)"

CARTELLA_DATI = Path.home() / "Scrivania" / "Astronomia" / "Microlensing"
CACHE = CARTELLA_DATI / "cache"
RISULTATI = CARTELLA_DATI / "Risultati"

OGLE4 = "https://www.astrouw.edu.pl/ogle/ogle4/ews"
OGLE3 = "https://www.astrouw.edu.pl/ogle/ogle3/ews"
OGLE_PAGINA = "https://ogle.astrouw.edu.pl/ogle4/ews/ews.html"
OGLE_RECENTI = "https://ogle.astrouw.edu.pl/ogle4/ews/recent.dat"
KMT = "https://kmtnet.kasi.re.kr/~ulens/event"
EXO_TAP = ("https://exoplanetarchive.ipac.caltech.edu/TAP/sync?query="
           "select+pl_name,hostname,disc_year,pl_bmasse,pl_bmassj,pl_orbsmax,sy_dist+from+ps+"
           "where+discoverymethod='Microlensing'+and+default_flag=1&format=csv")

ANNI_OGLE = list(range(2026, 2021, -1)) + list(range(2019, 2010, -1)) + list(range(2009, 2001, -1))
ANNI_KMT = list(range(2026, 2015, -1))
FRESCO_ORE = 6.0
TEMPO_MASSIMO = 40

ZP = 18.0                       # flusso OGLE: F = 10^(-0,4 (I - 18))
JD_UNIX = 2440587.5


# =========================================================================== tempo e coordinate
def jd_ora():
    return time.time() / 86400.0 + JD_UNIX


def jd_data(jd):
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(days=float(jd) - JD_UNIX)


def testo_data(jd, ore=False):
    if jd is None or not np.isfinite(jd):
        return "–"
    d = jd_data(jd)
    return d.strftime("%Y-%m-%d %H:%M" if ore else "%Y-%m-%d")


def sessagesimale(testo, ore):
    s = testo.strip()
    segno = -1.0 if s.startswith("-") else 1.0
    a, b, c = (float(x) for x in s.lstrip("+-").split(":"))
    v = a + b / 60 + c / 3600
    return segno * v * (15.0 if ore else 1.0)


_RG = np.array([[-0.0548755604162154, -0.8734370902348850, -0.4838350155487132],
                [+0.4941094278755837, -0.4448296299600112, +0.7469822444972189],
                [-0.8676661490190047, -0.1980763734312015, +0.4559837761750669]])


def galattiche(ra, dec):
    """(RA, Dec) J2000 in gradi → (l, b) in gradi; l tra -180 e 180."""
    ra, dec = np.radians(np.asarray(ra, float)), np.radians(np.asarray(dec, float))
    v = np.array([np.cos(dec) * np.cos(ra), np.cos(dec) * np.sin(ra), np.sin(dec)])
    g = np.tensordot(_RG, v, axes=1)
    l = np.degrees(np.arctan2(g[1], g[0]))
    b = np.degrees(np.arcsin(np.clip(g[2], -1, 1)))
    return (l + 180) % 360 - 180, b


# =========================================================================== rete e cache
_orig_gai = socket.getaddrinfo


def _gai_ipv4(host, port, family=0, type=0, proto=0, flags=0):
    if family in (0, socket.AF_UNSPEC):
        family = socket.AF_INET
    return _orig_gai(host, port, family, type, proto, flags)


def scarica(url, timeout=TEMPO_MASSIMO, prove=2):
    """Scarica un URL con solo IPv4 e tempo massimo. Solleva l'ultima eccezione."""
    ultima = None
    for prova in range(prove):
        socket.getaddrinfo = _gai_ipv4
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                raise
            ultima = e
        except Exception as e:  # noqa: BLE001
            ultima = e
        finally:
            socket.getaddrinfo = _orig_gai
        time.sleep(1.5 * (prova + 1))
    raise ultima


def in_cache(nome, url, fresco_ore=None, rete=True, avvisa=None, minimo_byte=10):
    """Legge dalla cache; scarica se manca o è vecchio (fresco_ore=None = valido per sempre).
    Se la rete non va, usa la copia vecchia se c'è."""
    p = CACHE / nome
    vecchio = None
    if p.exists() and p.stat().st_size >= minimo_byte:
        eta = (time.time() - p.stat().st_mtime) / 3600
        if fresco_ore is None or eta < fresco_ore or not rete:
            return p.read_bytes()
        vecchio = p
    if not rete:
        raise FileNotFoundError(f"{nome}: non è nella cache e la rete è spenta")
    if avvisa:
        avvisa(f"scarico {url.split('//')[-1][:70]}…")
    try:
        dati = scarica(url)
    except Exception:
        if vecchio is not None:
            if avvisa:
                avvisa(f"rete non disponibile: uso la copia del {time.strftime('%d/%m %H:%M', time.localtime(vecchio.stat().st_mtime))}")
            return vecchio.read_bytes()
        raise
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(dati)
    os.replace(tmp, p)
    return dati


def anno_in_corso():
    return jd_data(jd_ora()).year


def fresco_per(anno):
    return FRESCO_ORE if anno >= anno_in_corso() - (1 if jd_data(jd_ora()).month <= 2 else 0) else None


# =========================================================================== nomi degli eventi
_SIGLE = {"OB": "OGLE", "KB": "KMT", "MB": "MOA", "PB": "PRIME"}


def chiave_evento(nome):
    """'OGLE-2005-BLG-390', 'OGLE-2005-BLG-0390L', 'OB050390' → ('OGLE', 2005, 390)."""
    s = str(nome).strip().upper()
    m = re.match(r"^(OB|KB|MB|PB)(\d{2})(\d{3,4})$", s)
    if m:
        return _SIGLE[m.group(1)], 2000 + int(m.group(2)), int(m.group(3))
    m = re.match(r"^(OGLE|KMT|MOA|PRIME)-(\d{4})-BLG-(\d+)", s)
    if m:
        return m.group(1), int(m.group(2)), int(m.group(3))
    return None


def nome_evento(survey, anno, numero):
    if survey == "OGLE":
        return f"OGLE-{anno}-BLG-{numero:03d}" if anno < 2010 else f"OGLE-{anno}-BLG-{numero:04d}"
    if survey == "MOA":
        return f"MOA-{anno}-BLG-{numero:03d}"
    return f"{survey}-{anno}-BLG-{numero:04d}"


def kmt_riservato(anno, jd=None):
    """Regola di KMTNet: dati riservati fino al 1° luglio dell'anno dopo (niente pubblicazioni prima)."""
    d = jd_data(jd or jd_ora())
    return (d.year, d.month) < (anno + 1, 7)


# =========================================================================== elenchi degli eventi
def leggi_lenses_par(testo, anno):
    eventi = []
    for riga in testo.splitlines():
        t = riga.split()
        if len(t) < 14 or not re.match(r"^\d{4}-BLG-\d+$", t[0]):
            continue
        try:
            num = int(t[0].split("-")[-1])
            ra, dec = sessagesimale(t[3], True), sessagesimale(t[4], False)
            ev = dict(nome=nome_evento("OGLE", anno, num), survey="OGLE", anno=anno, numero=num,
                      cartella=f"blg-{t[0].split('-')[-1]}", campo=t[1], ra=ra, dec=dec,
                      t0=float(t[5]), tE=float(t[7]), u0=float(t[8]), Amax=float(t[9]),
                      fbl=float(t[11]), Ibl=float(t[12]), I0=float(t[13]), legami=[])
        except (ValueError, IndexError):
            continue
        ev["adattato"] = not (ev["u0"] == 0 and ev["Amax"] > 9999)
        eventi.append(ev)
    return eventi


def leggi_listpage(testo, anno):
    eventi = []
    for riga in testo.splitlines():
        t = riga.split()
        if len(t) < 12 or not t[0].startswith("KMT-"):
            continue
        try:
            i = next(k for k, x in enumerate(t) if ":" in x)
            num = int(t[0].split("-")[-1])
            t0 = float(t[i + 2])
            t0 += 2450000.0 if t0 < 20000 else 2400000.0      # 2016: HJD-2450000; dal 2017 circa: HJD-2400000
            ev = dict(nome=t[0], survey="KMT", anno=anno, numero=num, campo=t[1].split(".")[0],
                      ra=sessagesimale(t[i], True), dec=sessagesimale(t[i + 1], False), t0=t0,
                      tE=float(t[i + 3]), u0=float(t[i + 4]), Is=float(t[i + 5]), Ibase=float(t[i + 6]),
                      classe=t[2], legami=[])
            for x in t[i + 10:]:
                k = chiave_evento(x)
                if k:
                    ev["legami"].append(nome_evento(*k))
        except (ValueError, IndexError, StopIteration):
            continue
        u = max(ev["u0"], 1e-4)
        ev["Amax"] = (u * u + 2) / (u * math.sqrt(u * u + 4))
        ev["adattato"] = ev["tE"] > 0
        eventi.append(ev)
    return eventi


def con_coordinate(eventi):
    if eventi:
        l, b = galattiche([e["ra"] for e in eventi], [e["dec"] for e in eventi])
        for e, li, bi in zip(eventi, np.atleast_1d(l), np.atleast_1d(b)):
            e["l"], e["b"] = float(li), float(bi)
    return eventi


def elenco(survey, anno, rete=True, avvisa=None):
    if survey == "OGLE":
        base = OGLE3 if anno < 2010 else OGLE4
        dati = in_cache(f"ogle/{anno}_lenses.par", f"{base}/{anno}/lenses.par", fresco_per(anno), rete, avvisa, 200)
        ev = leggi_lenses_par(dati.decode("latin-1"), anno)
    else:
        dati = in_cache(f"kmt/{anno}_listpage.dat", f"{KMT}/{anno}/listpage.dat", fresco_per(anno), rete, avvisa, 200)
        ev = leggi_listpage(dati.decode("latin-1"), anno)
    if not ev:
        raise ValueError(f"nessun evento letto per {survey} {anno}")
    return con_coordinate(ev)


def pianeti(rete=True, avvisa=None):
    """Pianeti scoperti con il microlensing (NASA Exoplanet Archive): chiave dell'evento → lista di pianeti."""
    try:
        dati = in_cache("exo/pianeti_microlensing.csv", EXO_TAP, 24.0 * 7, rete, avvisa, 100)
    except Exception as e:  # noqa: BLE001
        if avvisa:
            avvisa(f"elenco dei pianeti non disponibile ({type(e).__name__})")
        return {}
    uscita = {}
    for r in csv.DictReader(io.StringIO(dati.decode("utf-8", "replace"))):
        host = (r.get("hostname") or "").strip()
        k = chiave_evento(re.sub(r"L$", "", host))
        if not k:
            continue

        def num(c):
            try:
                return float(r.get(c) or "nan")
            except ValueError:
                return float("nan")
        mt = num("pl_bmasse")
        if not np.isfinite(mt):
            mt = num("pl_bmassj") * 317.83
        uscita.setdefault(k, []).append(dict(nome=r.get("pl_name", ""), anno=r.get("disc_year", ""),
                                             massa_terre=mt, massa_giove=num("pl_bmassj"),
                                             a=num("pl_orbsmax"), distanza_pc=num("sy_dist")))
    return uscita


def pianeti_di(ev, tabella):
    trovati = []
    for n in [ev["nome"]] + list(ev.get("legami", [])):
        k = chiave_evento(n)
        if k and k in tabella:
            for p in tabella[k]:
                if p not in trovati:
                    trovati.append(p)
    return trovati


def ultime_misure_ogle(rete=True, avvisa=None):
    """recent.dat: per ogni evento OGLE dell'anno in corso l'ultima misura (HJD, I) e I - I_base."""
    try:
        dati = in_cache("ogle/recent.dat", OGLE_RECENTI, FRESCO_ORE, rete, avvisa, 50).decode("latin-1")
    except Exception:  # noqa: BLE001
        return {}
    uscita = {}
    for riga in dati.splitlines():
        t = riga.split()
        if len(t) >= 5 and re.match(r"^\d{4}-BLG-\d+$", t[0]):
            try:
                anno, num = int(t[0][:4]), int(t[0].split("-")[-1])
                uscita[("OGLE", anno, num)] = dict(jd=float(t[1]) + 2450000.0, I=float(t[2]), dI=float(t[4]))
            except ValueError:
                pass
    return uscita


# =========================================================================== curve di luce
def leggi_phot_ogle(testo):
    a = []
    for riga in testo.splitlines():
        t = riga.split()
        if len(t) < 3:
            continue
        try:
            jd, I, e = float(t[0]), float(t[1]), float(t[2])
        except ValueError:
            continue
        if 5 < I < 30 and 0 < e < 1.5 and jd > 2.4e6:
            a.append((jd, I, e))
    if not a:
        raise ValueError("nessuna misura nella curva di luce OGLE")
    a = np.array(a)
    f = 10 ** (-0.4 * (a[:, 1] - ZP))
    return dict(nome="OGLE I", survey="OGLE", t=a[:, 0], f=f, e=f * 0.4 * math.log(10) * a[:, 2], mag=True,
                fondo_positivo=True)


def leggi_pysis(testo, nome):
    """pySIS di KMTNet: HJD, Δflux, errore e (in banda I) mag, mag_err calibrate.
    Con le magnitudini il flusso è calibrato come OGLE (sorgente e fondo hanno un senso); senza, flusso differenziale."""
    intest = next((r for r in testo.splitlines() if r.lstrip().startswith("#")), "")
    con_mag = " mag " in f" {intest.replace(chr(9), ' ')} " and "mag_err" in intest
    righe = [r for r in testo.splitlines() if r.strip() and not r.lstrip().startswith("#")]
    a = []
    for r in righe:
        t = r.split()
        try:
            if con_mag:
                jd, I, e = float(t[0]), float(t[3]), float(t[4])
                if not (5 < I < 30 and 0 < e < 1.5):
                    continue
            else:
                jd, I, e = float(t[0]), float(t[1]), float(t[2])
                if not (e > 0 and np.isfinite(I)):
                    continue
        except (ValueError, IndexError):
            continue
        if jd > 2.4e6:
            a.append((jd, I, e))
    if len(a) < 5:
        return None
    a = np.array(a)
    if con_mag:
        f = 10 ** (-0.4 * (a[:, 1] - ZP))
        return dict(nome=nome, survey="KMT", t=a[:, 0], f=f, e=f * 0.4 * math.log(10) * a[:, 2], mag=True,
                    fondo_positivo=True)
    return dict(nome=nome, survey="KMT", t=a[:, 0], f=a[:, 1], e=a[:, 2], mag=False)


def leggi_tar_kmt(dati):
    insiemi = []
    with tarfile.open(fileobj=io.BytesIO(dati), mode="r:gz") as tar:
        for m in sorted(tar.getmembers(), key=lambda x: x.name):
            nome = os.path.basename(m.name)
            if not m.isfile() or not re.match(r"^KMT[ACS]\d\d_I\.pysis$", nome):
                continue
            f = tar.extractfile(m)
            if f is None:
                continue
            d = leggi_pysis(f.read().decode("latin-1"), nome.replace(".pysis", "").replace("_I", ""))
            if d is not None:
                insiemi.append(d)
    if not insiemi:
        raise ValueError("nessun file pySIS in banda I nell'archivio KMTNet")
    return insiemi


def curva_di_luce(ev, rete=True, avvisa=None):
    anno = ev["anno"]
    if ev["survey"] == "OGLE":
        base = OGLE3 if anno < 2010 else OGLE4
        dati = in_cache(f"ogle/{anno}/{ev['cartella']}_phot.dat", f"{base}/{anno}/{ev['cartella']}/phot.dat",
                        fresco_per(anno), rete, avvisa, 30)
        return [leggi_phot_ogle(dati.decode("latin-1"))]
    codice = f"KB{anno % 100:02d}{ev['numero']:04d}"
    dati = in_cache(f"kmt/{anno}/{codice}_pysis.tar.gz", f"{KMT}/{anno}/data/{codice}/pysis/pysis.tar.gz",
                    fresco_per(anno), rete, avvisa, 100)
    return leggi_tar_kmt(dati)


def controparte(ev, rete=True, avvisa=None, elenchi=None):
    """Lo stesso evento nell'altra survey (OGLE ↔ KMTNet), dai legami dell'elenco KMTNet. None se non c'è."""
    elenchi = elenchi if elenchi is not None else {}

    def lista(survey, anno):
        k = (survey, anno)
        if k not in elenchi:
            elenchi[k] = elenco(survey, anno, rete, avvisa)
        return elenchi[k]
    anno = ev["anno"]
    try:
        if ev["survey"] == "KMT":
            for n in ev.get("legami", []):
                k = chiave_evento(n)
                if k and k[0] == "OGLE" and k[1] in ANNI_OGLE:
                    return next((e for e in lista("OGLE", k[1]) if e["numero"] == k[2]), None)
        elif anno in ANNI_KMT:
            chiave = chiave_evento(ev["nome"])
            for e in lista("KMT", anno):
                if any(chiave_evento(n) == chiave for n in e.get("legami", [])):
                    return e
    except Exception as e:  # noqa: BLE001
        if avvisa:
            avvisa(f"altra survey non disponibile: {type(e).__name__}: {e}")
    return None


# =========================================================================== modello di Paczyński
def amplificazione(t, t0, u0, tE):
    u = np.sqrt(u0 * u0 + ((t - t0) / tE) ** 2)
    return (u * u + 2) / (u * np.sqrt(u * u + 4))


def _lineare(A, f, w, fondo_positivo=False):
    """Miglior fs, fb con F = fs·A + fb (minimi quadrati pesati, w = 1/σ²).
    fondo_positivo: per i flussi calibrati (OGLE, magnitudini KMTNet) il fondo non può essere negativo:
    se lo diventa si rifà con fb = 0 (come si fa di solito)."""
    s, sa, saa = w.sum(), (w * A).sum(), (w * A * A).sum()
    sf, saf = (w * f).sum(), (w * A * f).sum()
    det = s * saa - sa * sa
    if abs(det) < 1e-300:
        return 0.0, sf / s
    fs = (s * saf - sa * sf) / det
    fb = (saa * sf - sa * saf) / det
    if fondo_positivo and fb < 0:
        return saf / saa, 0.0
    return fs, fb


def _residui(p, insiemi):
    t0, lu0, ltE = p
    u0, tE = 10 ** lu0, 10 ** ltE
    uscita = []
    for d in insiemi:
        A = amplificazione(d["t"], t0, u0, tE)
        w = 1 / d["es"] ** 2
        fs, fb = _lineare(A, d["f"], w, d.get("fondo_positivo", False))
        uscita.append((d["f"] - fs * A - fb) / d["es"])
    return np.concatenate(uscita)


def _parti_lineari(t0, u0, tE, insiemi):
    out = []
    for d in insiemi:
        A = amplificazione(d["t"], t0, u0, tE)
        out.append(_lineare(A, d["f"], 1 / d["es"] ** 2, d.get("fondo_positivo", False)))
    return out


def finestra_dati(insiemi, t0, tE):
    mezza = min(2500.0, max(10 * tE, 200.0))
    uscita = []
    for d in insiemi:
        m = np.abs(d["t"] - t0) < mezza
        if m.sum() >= 5:
            # misure con errore molto più grande del solito (nuvole, luna, seeing pessimo): via
            m &= d["e"] <= 5 * np.median(d["e"][m])
        if m.sum() >= 5:
            nuovo = {k: (v[m] if isinstance(v, np.ndarray) else v) for k, v in d.items()}
            o = np.argsort(nuovo["t"])
            for k in ("t", "f", "e"):
                nuovo[k] = nuovo[k][o]
            nuovo["es"] = nuovo["e"].copy()
            uscita.append(nuovo)
    return uscita


def _stima_iniziale(insiemi, ev):
    t0 = ev.get("t0", np.nan)
    tE = ev.get("tE", np.nan)
    u0 = ev.get("u0", np.nan)
    if not (np.isfinite(t0) and np.isfinite(tE) and tE > 0):
        d = max(insiemi, key=lambda x: len(x["t"]))
        k = max(3, len(d["t"]) // 200)
        liscio = np.convolve(d["f"], np.ones(k) / k, mode="same")
        t0 = float(d["t"][np.argmax(liscio)])
        tE = 20.0
    if not (np.isfinite(u0) and u0 > 1e-4) or not ev.get("adattato", True):
        u0 = 0.1
    return float(t0), float(min(max(u0, 1e-4), 2.5)), float(min(max(tE, 0.1), 1500))


def adatta(insiemi_tutti, ev, avvisa=None):
    """Adatta il modello di Paczyński. Restituisce un dizionario con parametri, errori, χ², flussi e dati usati."""
    from scipy.optimize import least_squares
    t0_i, u0_i, tE_i = _stima_iniziale(insiemi_tutti, ev)
    insiemi = finestra_dati(insiemi_tutti, t0_i, tE_i)
    if sum(len(d["t"]) for d in insiemi) < 15:
        raise ValueError("troppo poche misure attorno al massimo per adattare il modello")
    tmin = min(d["t"].min() for d in insiemi)
    tmax = max(d["t"].max() for d in insiemi)
    basso = [tmin - 50, -5.0, -1.3]
    alto = [tmax + 50, math.log10(3.0), math.log10(1500.0)]

    def prova(p0):
        p0 = np.clip(p0, np.array(basso) + 1e-6, np.array(alto) - 1e-6)
        try:
            r = least_squares(_residui, p0, args=(insiemi,), bounds=(basso, alto), x_scale=[max(tE_i * 0.1, 0.05), 0.3, 0.1],
                              max_nfev=400)
            return r
        except Exception:  # noqa: BLE001
            return None

    def migliore():
        partenze = [(t0_i, u0_i, tE_i)]
        for u in (0.01, 0.1, 0.5, 1.0):
            for fattore in (0.5, 1.0, 2.0):
                partenze.append((t0_i, u, tE_i * fattore))
        best = None
        for t0, u0, tE in partenze:
            r = prova(np.array([t0, math.log10(u0), math.log10(tE)]))
            if r is not None and (best is None or r.cost < best.cost):
                best = r
        return best

    best = migliore()
    if best is None:
        raise ValueError("adattamento non riuscito")
    scartati = 0
    for giro in range(2):
        # errori ricalibrati per ogni insieme (stima robusta: anomalie e punti strani non gonfiano gli errori)
        res = _residui(best.x, insiemi)
        i = 0
        nuovi = []
        for d in insiemi:
            n = len(d["t"])
            r = res[i:i + n] * d["es"] / d["e"]
            i += n
            scala = 1.4826 * np.median(np.abs(r - np.median(r)))
            scala = float(min(max(scala, 0.3), 30.0))
            d["scala_errori"] = scala
            d["es"] = d["e"] * scala
            rr = r / scala
            # punti isolati molto lontani (i vicini sono normali): rumore, non segnale
            vicini = np.maximum(np.abs(np.r_[0, rr[:-1]]), np.abs(np.r_[rr[1:], 0]))
            tieni = ~((np.abs(rr) > 6) & (vicini < 3))
            scartati += int((~tieni).sum())
            if tieni.sum() >= 5:
                for k in ("t", "f", "e", "es"):
                    d[k] = d[k][tieni]
                nuovi.append(d)
        insiemi = nuovi
        r = prova(best.x)
        if r is not None:
            best = r
    t0, lu0, ltE = best.x
    u0, tE = 10 ** lu0, 10 ** ltE
    res = _residui(best.x, insiemi)
    n = len(res)
    chi2 = float((res ** 2).sum())
    dof = max(1, n - 3 - 2 * len(insiemi))
    try:
        J = best.jac
        cov = np.linalg.inv(J.T @ J) * max(1.0, chi2 / dof)
        e_t0, e_lu0, e_ltE = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        e_t0 = e_lu0 = e_ltE = float("nan")
    lin = _parti_lineari(t0, u0, tE, insiemi)
    for d, (fs, fb) in zip(insiemi, lin):
        d["fs"], d["fb"] = float(fs), float(fb)
    ris = dict(t0=float(t0), u0=float(u0), tE=float(tE), e_t0=float(e_t0), e_u0=float(u0 * math.log(10) * e_lu0),
               e_tE=float(tE * math.log(10) * e_ltE), chi2=chi2, dof=dof, n=n, insiemi=insiemi, scartati=scartati,
               Amax=float(amplificazione(np.array([t0]), t0, u0, tE)[0]))
    ogle = next((d for d in insiemi if d["survey"] == "OGLE" and d.get("mag")), None) or \
        next((d for d in insiemi if d.get("mag")), None)
    if ogle is not None and ogle["fs"] > 0:
        ris["rif_flusso"] = etichetta_insieme(ogle)
        ris["Is"] = ZP - 2.5 * math.log10(ogle["fs"])
        tot = ogle["fs"] + ogle["fb"]
        ris["I0"] = ZP - 2.5 * math.log10(tot) if tot > 0 else float("nan")
        ris["fbl"] = ogle["fs"] / tot if tot > 0 else float("nan")
    ris["anomalie"] = cerca_anomalie(ris)
    # quante misure vicino al massimo (il bulge non si vede da metà novembre a metà febbraio: buchi)
    vicino = max(0.3 * tE, 1.0)
    ris["punti_al_massimo"] = int(sum((np.abs(d["t"] - t0) < vicino).sum() for d in insiemi))
    ris["al_limite"] = bool(tE > 1000 or u0 < 2e-5 or u0 > 2.9 or not np.isfinite(ris["e_tE"]) or ris["e_tE"] > tE)
    if avvisa:
        avvisa(f"{ev['nome']}: tE = {tE:.2f} ± {ris['e_tE']:.2f} d, u0 = {u0:.4f}, χ²/gdl = {chi2 / dof:.2f}, "
               f"{len(ris['anomalie'])} anomalie candidate")
    return ris


def amplificazione_dati(ris):
    """Per ogni insieme: A_i = (F_i − fb)/fs e il suo errore: tutti i telescopi sulla stessa scala."""
    uscita = []
    for d in ris["insiemi"]:
        fs = d["fs"] if abs(d["fs"]) > 1e-30 else 1e-30
        uscita.append((d, (d["f"] - d["fb"]) / fs, d["es"] / abs(fs)))
    return uscita


# =========================================================================== anomalie
def cerca_anomalie(ris, soglia_chi2=40.0, finestra_tE=2.0, minimo_punti=3):
    """Gruppi di punti consecutivi (tutti i telescopi in ordine di tempo) dallo stesso lato del modello,
    ciascuno a più di 2σ, vicino al massimo (|t − t0| < 2 tE). Restituisce i gruppi con Δχ² ≥ soglia."""
    t0, u0, tE = ris["t0"], ris["u0"], ris["tE"]
    t, r = [], []
    for d in ris["insiemi"]:
        A = amplificazione(d["t"], t0, u0, tE)
        t.append(d["t"])
        r.append((d["f"] - d["fs"] * A - d["fb"]) / d["es"])
    if not t:
        return []
    t, r = np.concatenate(t), np.concatenate(r)
    o = np.argsort(t)
    t, r = t[o], r[o]
    vicino = np.abs(t - t0) < finestra_tE * tE + 1.0
    gruppi, inizio = [], None
    segno_g = 0
    for i in range(len(t) + 1):
        dentro = i < len(t) and vicino[i] and abs(r[i]) > 2.0
        s = int(np.sign(r[i])) if i < len(t) else 0
        if dentro and (inizio is None or s == segno_g) and (inizio is None or t[i] - t[i - 1] < max(1.0, 0.2 * tE)):
            if inizio is None:
                inizio, segno_g = i, s
            continue
        if inizio is not None:
            fine = i
            n = fine - inizio
            dchi = float((r[inizio:fine] ** 2).sum())
            if n >= minimo_punti and dchi >= soglia_chi2:
                gruppi.append(dict(t_inizio=float(t[inizio]), t_fine=float(t[fine - 1]), n=n, dchi2=dchi,
                                   segno="sopra" if segno_g > 0 else "sotto",
                                   tau=float((0.5 * (t[inizio] + t[fine - 1]) - t0) / tE)))
            inizio = None
            if dentro:
                inizio, segno_g = i, s
    # gruppi dello stesso segno a meno di un giorno l'uno dall'altro = una sola anomalia
    gruppi.sort(key=lambda g: g["t_inizio"])
    uniti = []
    for g in gruppi:
        if uniti and g["segno"] == uniti[-1]["segno"] and g["t_inizio"] - uniti[-1]["t_fine"] < 1.0:
            u = uniti[-1]
            u["t_fine"] = max(u["t_fine"], g["t_fine"])
            u["n"] += g["n"]
            u["dchi2"] += g["dchi2"]
            u["tau"] = float((0.5 * (u["t_inizio"] + u["t_fine"]) - t0) / tE)
        else:
            uniti.append(dict(g))
    uniti.sort(key=lambda g: -g["dchi2"])
    return uniti[:5]


# =========================================================================== massa della lente (modello della Galassia)
R0 = 8.2           # kpc
KAPPA = 8.144      # mas / M☉
_NORMA_BULGE = None


def _bulge_forma(X, Y, Z):
    """Barra di Dwek et al. 1995 (G2), angolo 27°: forma senza normalizzazione."""
    phi = math.radians(27.0)
    x = X * math.cos(phi) + Y * math.sin(phi)
    y = -X * math.sin(phi) + Y * math.cos(phi)
    rs4 = ((x / 1.59) ** 2 + (y / 0.424) ** 2) ** 2 + (Z / 0.424) ** 4
    return np.exp(-0.5 * np.sqrt(rs4))


def _norma_bulge(massa=1.6e10):
    global _NORMA_BULGE
    if _NORMA_BULGE is None:
        g = np.linspace(-5, 5, 121)
        X, Y, Z = np.meshgrid(g, g, np.linspace(-3, 3, 81), indexing="ij")
        dv = (g[1] - g[0]) ** 2 * (6 / 80)
        _NORMA_BULGE = massa / (_bulge_forma(X, Y, Z).sum() * dv)
    return _NORMA_BULGE


def densita(D, l, b):
    """Densità di massa (M☉/kpc³) di disco e bulbo alla distanza D lungo (l, b)."""
    lr, br = math.radians(l), math.radians(b)
    X = R0 - D * math.cos(br) * math.cos(lr)
    Y = D * math.cos(br) * math.sin(lr)
    Z = D * math.sin(br)
    R = np.sqrt(X * X + Y * Y)
    disco = 5e7 * np.exp(-(R - R0) / 2.6) * np.exp(-np.abs(Z) / 0.3) * (1 - np.exp(-(R / 1.5) ** 2))
    bulbo = _norma_bulge() * _bulge_forma(X, Y, Z)
    return disco, bulbo, X, R


def _masse_kroupa(n, rng):
    """Masse iniziali dalla IMF di Kroupa (0,01–120 M☉) e masse attuali (resti per M > 1 M☉, popolazione vecchia)."""
    tratti = [(0.01, 0.08, 0.3), (0.08, 0.5, 1.3), (0.5, 120.0, 2.3)]
    pesi = []
    k = 1.0
    costanti = []
    for i, (a, b, al) in enumerate(tratti):
        if i > 0:
            k *= tratti[i - 1][1] ** (-tratti[i - 1][2]) / a ** (-al)
        costanti.append(k)
        pesi.append(k * (b ** (1 - al) - a ** (1 - al)) / (1 - al))
    pesi = np.array(pesi) / sum(pesi)
    scelta = rng.choice(3, size=n, p=pesi)
    m = np.empty(n)
    for i, (a, b, al) in enumerate(tratti):
        s = scelta == i
        u = rng.random(s.sum())
        m[s] = (a ** (1 - al) + u * (b ** (1 - al) - a ** (1 - al))) ** (1 / (1 - al))
    attuale = m.copy()
    tipo = np.where(m < 0.08, 0, 1)                         # 0 nana bruna, 1 stella
    nb = (m >= 1.0) & (m < 8.0)
    attuale[nb] = 0.109 * m[nb] + 0.394
    tipo[nb] = 2                                            # nana bianca
    ns = (m >= 8.0) & (m < 25.0)
    attuale[ns] = 1.33
    tipo[ns] = 3                                            # stella di neutroni
    bh = m >= 25.0
    attuale[bh] = 7.8
    tipo[bh] = 4                                            # buco nero
    return attuale, tipo


TIPI_EN = ("brown dwarf", "main-sequence star", "white dwarf", "neutron star", "black hole")
TIPI_IT = ("nana bruna", "stella", "nana bianca", "stella di neutroni", "buco nero")


def massa_lente(tE, e_tE, l, b, n=300000, seme=1):
    """Distribuzione a posteriori della massa e della distanza della lente dato SOLO tE (niente parallasse né
    sorgente finita): modello di disco + barra, IMF di Kroupa con resti, velocità semplici.
    Restituisce mediane, intervalli al 68 % e probabilità per tipo di oggetto."""
    rng = np.random.default_rng(seme)
    DS = rng.uniform(4.0, 13.0, n)
    _, bulbo_s, _, _ = densita(DS, l, b)
    w = bulbo_s * DS ** 2
    x = rng.random(n)
    DL = np.maximum(DS * x, 0.05)
    disco, bulbo, X, R = densita(DL, l, b)
    tot = disco + bulbo
    w = w * tot * DL ** 2 * DS                     # lenti nel cono (D²) e pdf uniforme in (0, DS)
    del_bulbo = rng.random(n) < bulbo / np.maximum(tot, 1e-30)
    M, tipo = _masse_kroupa(n, rng)
    # velocità (km/s) nel piano del cielo: (l, b)
    vL_l = np.where(del_bulbo, rng.normal(0, 100, n), 220.0 * X / np.maximum(R, 1e-3) + rng.normal(0, 30, n))
    vL_b = np.where(del_bulbo, rng.normal(0, 100, n), rng.normal(0, 20, n))
    vS_l, vS_b = rng.normal(0, 100, n), rng.normal(0, 100, n)
    vO_l, vO_b = 232.0, 7.0
    vl = vL_l - (1 - x) * vO_l - x * vS_l
    vb = vL_b - (1 - x) * vO_b - x * vS_b
    v = np.hypot(vl, vb)
    mu = v / (4.74 * DL)                           # mas/anno
    pirel = 1 / DL - 1 / DS                        # mas
    thE = np.sqrt(KAPPA * M * np.maximum(pirel, 0))
    tEm = thE / np.maximum(mu, 1e-6) * 365.25
    w = w * thE * mu                               # frequenza degli eventi ∝ θE · μrel
    s = max(0.05, (e_tE / tE) if (e_tE and np.isfinite(e_tE)) else 0.05)
    w = w * np.exp(-0.5 * ((np.log(np.maximum(tEm, 1e-6)) - math.log(tE)) / s) ** 2)
    w[~np.isfinite(w)] = 0
    if w.sum() <= 0:
        raise ValueError("modello della Galassia: nessuna combinazione compatibile con questo tE")
    w = w / w.sum()

    def quantili(v):
        o = np.argsort(v)
        c = np.cumsum(w[o])
        return [float(v[o][np.searchsorted(c, q)]) for q in (0.16, 0.5, 0.84)]
    probs = [float(w[tipo == k].sum()) for k in range(5)]
    neff = 1 / float((w ** 2).sum())
    return dict(M=quantili(M), DL=quantili(DL), DS=quantili(DS), thE=quantili(thE), mu=quantili(mu),
                p_tipo=probs, p_bulbo=float(w[del_bulbo].sum()), n_eff=neff,
                campione=dict(M=M, DL=DL, w=w, tipo=tipo, bulbo=del_bulbo), tE=tE, l=l, b=b)


# =========================================================================== stato degli eventi
def stato_evento(ev, jd=None, ultima_stagione=None):
    """'in salita', 'al massimo', 'in discesa', 'finito' rispetto a oggi; a stagione chiusa (nessuna misura
    da più di 20 giorni) gli eventi non ancora finiti restano 'in attesa (stagione chiusa)'."""
    jd = jd or jd_ora()
    tE = max(ev["tE"], 0.1)
    chiusa = ultima_stagione is not None and jd - ultima_stagione > 20
    rif = min(jd, ultima_stagione + 1) if chiusa else jd
    if ev["t0"] + 2 * tE < rif:
        return "finito"
    if chiusa:
        return "in attesa (stagione chiusa)"
    dt = (jd - ev["t0"]) / tE
    if dt < -0.3:
        return "in salita"
    if dt <= 0.3:
        return "al massimo"
    return "in discesa"


def eventi_recenti(eventi, ultime, jd=None, quanti=30):
    """Gli eventi col massimo più vicino a oggi (o alla fine della stagione), con lo stato e l'ultima misura OGLE."""
    jd = jd or jd_ora()
    ultima_misura = max((u["jd"] for u in ultime.values()), default=None)
    rif = min(jd, ultima_misura) if ultima_misura else jd
    uscita = []
    for e in eventi:
        if e["tE"] <= 0:
            continue
        u = ultime.get(chiave_evento(e["nome"]))
        uscita.append(dict(ev=e, stato=stato_evento(e, jd, ultima_misura), ultima=u,
                           alta=e.get("Amax", 0) > 20 or 0 < e["u0"] < 0.05))
    uscita.sort(key=lambda x: abs(x["ev"]["t0"] - rif))
    return uscita[:quanti], ultima_misura


# =========================================================================== grafici
COLORI = {"OGLE I": "#111827", "KMTA01": "#2563eb", "KMTA41": "#60a5fa", "KMTC01": "#dc2626", "KMTC41": "#f87171",
          "KMTS01": "#059669", "KMTS41": "#34d399"}
NOMI_SITI = {"A": "Australia (SSO)", "C": "Chile (CTIO)", "S": "South Africa (SAAO)"}


def etichetta_insieme(d):
    n = d["nome"]
    if n.startswith("KMT") and len(n) >= 6:
        return f"KMTNet {NOMI_SITI.get(n[3], n[3])} {n[4:]}"
    return n


def disegna_curva(fig, ev, ris, insiemi=None, vista="massimo", residui=True, pianeti_ev=None):
    ax = None
    if ris is None:
        ax = fig.add_subplot(111)
        if not insiemi:
            ax.text(0.5, 0.5, "No light curve yet", ha="center", va="center", transform=ax.transAxes)
            ax.set_axis_off()
            return
        for d in insiemi:
            m = np.abs(d["t"] - ev["t0"]) < max(5 * ev["tE"], 60)
            ax.errorbar(d["t"][m] - 2450000, d["f"][m], d["e"][m], fmt=".", ms=3, lw=0.5,
                        color=COLORI.get(d["nome"], None), label=etichetta_insieme(d))
        ax.set_xlabel("HJD − 2450000")
        ax.set_ylabel("flux (arbitrary units)")
        ax.set_title(f"{ev['nome']} – data (not fitted yet)")
        ax.legend(fontsize="small")
        return
    t0, u0, tE = ris["t0"], ris["u0"], ris["tE"]
    if residui:
        gs = fig.add_gridspec(2, 1, height_ratios=[3, 1], hspace=0.05)
        ax = fig.add_subplot(gs[0])
        axr = fig.add_subplot(gs[1], sharex=ax)
    else:
        ax = fig.add_subplot(111)
        axr = None
    mezza = {"massimo": max(1.5 * tE, 2.0), "evento": max(5 * tE, 20.0), "tutto": 1e9}.get(vista, 2 * tE)
    xmin, xmax = np.inf, -np.inf
    for d, A, eA in amplificazione_dati(ris):
        m = np.abs(d["t"] - t0) < mezza
        if not m.any():
            continue
        x = d["t"][m] - t0
        xmin, xmax = min(xmin, x.min()), max(xmax, x.max())
        c = COLORI.get(d["nome"], None)
        ax.errorbar(x, A[m], eA[m], fmt="o", ms=2.5, lw=0.6, color=c, alpha=0.85, label=etichetta_insieme(d))
        if axr is not None:
            Am = amplificazione(d["t"][m], t0, u0, tE)
            axr.errorbar(x, A[m] - Am, eA[m], fmt="o", ms=2.0, lw=0.5, color=c, alpha=0.8)
    if not np.isfinite(xmin):
        xmin, xmax = -mezza, mezza
    xx = np.linspace(xmin, xmax, 3000)
    modello = amplificazione(xx + t0, t0, u0, tE)
    ax.plot(xx, modello, color="#f59e0b", lw=2, zorder=5, label=f"Paczyński: tE = {tE:.2f} d, u0 = {u0:.3f}")
    tutti = np.concatenate([A[np.abs(d["t"] - t0) < mezza] for d, A, _ in amplificazione_dati(ris)] + [modello])
    if len(tutti):
        basso, alto = np.nanpercentile(tutti, [0.3, 99.7])
        alto = max(alto, float(modello.max())) * 1.08
        basso = min(basso, float(modello.min()))
        ax.set_ylim(basso - 0.05 * (alto - basso), alto)
    for g in ris.get("anomalie", []):
        for a in (ax, axr):
            if a is not None:
                a.axvspan(g["t_inizio"] - t0 - 0.05, g["t_fine"] - t0 + 0.05, color="#a855f7", alpha=0.18, lw=0)
    ax.set_ylabel("magnification A")
    titolo = f"{ev['nome']}   (t0 = {testo_data(t0, True)} UT)"
    if pianeti_ev:
        titolo += "   ★ published planet: " + ", ".join(p["nome"] for p in pianeti_ev)
    ax.set_title(titolo, fontsize="medium")
    ax.legend(fontsize="small", loc="upper right")
    ax.grid(alpha=0.25)
    if axr is not None:
        axr.axhline(0, color="#f59e0b", lw=1.2)
        axr.set_ylabel("data − model")
        axr.set_xlabel("days from maximum (t − t0)")
        axr.grid(alpha=0.25)
        if ris.get("anomalie"):
            axr.text(0.01, 0.95, "purple = anomaly candidate", transform=axr.transAxes, va="top", fontsize="x-small",
                     color="#7e22ce")
        for lab in ax.get_xticklabels():
            lab.set_visible(False)
        lim = np.nanpercentile(np.abs(np.concatenate([A - amplificazione(d["t"], t0, u0, tE)
                                                      for d, A, _ in amplificazione_dati(ris)])), 99)
        if np.isfinite(lim) and lim > 0:
            axr.set_ylim(-1.5 * lim, 1.5 * lim)
    else:
        ax.set_xlabel("days from maximum (t − t0)")
    ax.set_xlim(xmin - 0.02 * (xmax - xmin), xmax + 0.02 * (xmax - xmin))


def disegna_massa(fig, massa):
    if massa is None:
        ax = fig.add_subplot(111)
        ax.text(0.5, 0.5, "Fit the event first: the lens mass follows from tE", ha="center", va="center",
                transform=ax.transAxes)
        ax.set_axis_off()
        return
    c = massa["campione"]
    w = c["w"]
    ax1 = fig.add_subplot(1, 3, 1)
    bins = np.logspace(-2.3, 1.3, 50)
    ax1.hist(c["M"], bins=bins, weights=w, color="#2563eb", alpha=0.8)
    ax1.set_xscale("log")
    ax1.set_xlabel("lens mass (M☉)")
    ax1.set_ylabel("probability")
    m = massa["M"]
    ax1.axvline(m[1], color="#f59e0b", lw=2)
    ax1.axvspan(m[0], m[2], color="#f59e0b", alpha=0.15)
    ax1.axvline(0.08, color="#6b7280", ls=":", lw=1)
    ax1.text(0.075, ax1.get_ylim()[1] * 0.95, "H burning\nlimit", ha="right", va="top", fontsize="x-small", color="#6b7280")
    ax1.set_title(f"M = {m[1]:.2f} (+{m[2] - m[1]:.2f}/−{m[1] - m[0]:.2f}) M☉", fontsize="medium")
    ax2 = fig.add_subplot(1, 3, 2)
    ax2.hist(c["DL"][~c["bulbo"]], bins=np.linspace(0, 12, 49), weights=w[~c["bulbo"]], color="#059669", alpha=0.8,
             label=f"disk ({100 * (1 - massa['p_bulbo']):.0f} %)")
    ax2.hist(c["DL"][c["bulbo"]], bins=np.linspace(0, 12, 49), weights=w[c["bulbo"]], color="#dc2626", alpha=0.6,
             label=f"bulge ({100 * massa['p_bulbo']:.0f} %)")
    d = massa["DL"]
    ax2.set_xlabel("lens distance (kpc)")
    ax2.set_title(f"D_L = {d[1]:.1f} (+{d[2] - d[1]:.1f}/−{d[1] - d[0]:.1f}) kpc", fontsize="medium")
    ax2.legend(fontsize="small")
    ax3 = fig.add_subplot(1, 3, 3)
    p = np.array(massa["p_tipo"]) * 100
    colori = ["#92400e", "#f59e0b", "#93c5fd", "#7c3aed", "#111827"]
    ax3.barh(range(5), p, color=colori)
    ax3.set_yticks(range(5))
    ax3.set_yticklabels(TIPI_EN)
    ax3.invert_yaxis()
    for i, v in enumerate(p):
        ax3.text(v + 1, i, f"{v:.0f} %", va="center", fontsize="small")
    ax3.set_xlim(0, max(100, p.max() + 15))
    ax3.set_xlabel("probability (%)")
    ax3.set_title("what is the lens?", fontsize="medium")
    fig.suptitle(f"Galactic model, tE = {massa['tE']:.1f} d only (no parallax): probabilities, not a measurement",
                 fontsize="small", color="#6b7280")


def disegna_cielo(fig, eventi, sel=None, pianeti_tab=None):
    ax = fig.add_subplot(1, 2, 1)
    ax2 = fig.add_subplot(1, 2, 2)
    if not eventi:
        ax.set_axis_off()
        ax2.set_axis_off()
        return
    l = np.array([e["l"] for e in eventi])
    b = np.array([e["b"] for e in eventi])
    tE = np.array([e["tE"] if e["tE"] > 0 else np.nan for e in eventi])
    sc = ax.scatter(l, b, c=np.log10(np.clip(tE, 0.3, 300)), cmap="viridis", s=9, vmin=-0.5, vmax=2.5, alpha=0.85)
    cb = fig.colorbar(sc, ax=ax, shrink=0.8)
    cb.set_label("log10 tE (days)")
    if pianeti_tab:
        pp = [e for e in eventi if pianeti_di(e, pianeti_tab)]
        if pp:
            ax.scatter([e["l"] for e in pp], [e["b"] for e in pp], marker="*", s=120, facecolor="none",
                       edgecolor="#dc2626", lw=1.2, label="published planet")
    if sel is not None and "l" in sel:
        ax.scatter([sel["l"]], [sel["b"]], marker="o", s=220, facecolor="none", edgecolor="#f59e0b", lw=2.5,
                   label=sel["nome"])
    ax.plot([0], [0], "+", color="#111827", ms=12, mew=2)
    ax.annotate("Sgr A*", (0, 0), xytext=(4, 4), textcoords="offset points", fontsize="x-small")
    ax.set_xlim(max(11, np.nanmax(l) + 0.5), min(-11, np.nanmin(l) - 0.5))
    ax.set_ylim(max(-8, np.nanmin(b) - 0.5), min(6, np.nanmax(b) + 0.5))
    ax.set_xlabel("Galactic longitude l (°)")
    ax.set_ylabel("Galactic latitude b (°)")
    ax.set_aspect("equal")
    ax.grid(alpha=0.25)
    ax.set_title(f"{len(eventi)} events toward the Galactic bulge", fontsize="medium")
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize="x-small", loc="lower left")
    tE_ok = tE[np.isfinite(tE) & (tE > 0)]
    ax2.hist(tE_ok, bins=np.logspace(-1, 3, 41), color="#2563eb", alpha=0.85)
    ax2.set_xscale("log")
    ax2.set_xlabel("Einstein time tE (days)")
    ax2.set_ylabel("events")
    if len(tE_ok):
        ax2.axvline(np.median(tE_ok), color="#f59e0b", lw=2, label=f"median {np.median(tE_ok):.1f} d")
    if sel is not None and sel.get("tE", 0) > 0:
        ax2.axvline(sel["tE"], color="#dc2626", lw=2, ls="--", label=f"{sel['nome']}: {sel['tE']:.1f} d")
    ax2.axvspan(0.05, 0.5, color="#a855f7", alpha=0.12, label="free-floating planet range")
    ax2.legend(fontsize="x-small")
    ax2.set_title("distribution of tE", fontsize="medium")


# =========================================================================== testi
def testo_risultati(ev, ris, massa, pianeti_ev, lingua="it"):
    it = lingua == "it"
    r = []
    if ris is None:
        return "Adatta il modello per vedere i risultati." if it else "No fit."
    v = lambda x, f=".3f": format(x, f) if x is not None and np.isfinite(x) else "–"   # noqa: E731
    if it:
        r.append(f"{ev['nome']}  –  modello di Paczyński (lente e sorgente puntiformi)")
        r.append(f"t0 = {testo_data(ris['t0'], True)} UT (HJD {ris['t0']:.3f} ± {v(ris['e_t0'])})")
        r.append(f"tE = {ris['tE']:.2f} ± {v(ris['e_tE'], '.2f')} giorni    u0 = {ris['u0']:.4f} ± {v(ris['e_u0'], '.4f')}    "
                 f"Amax = {ris['Amax']:.2f}")
        if "Is" in ris:
            r.append(f"sorgente I = {ris['Is']:.2f}, base I0 = {ris['I0']:.2f}, frazione di luce della sorgente "
                     f"fbl = {ris['fbl']:.2f}")
        r.append(f"χ²/gdl = {ris['chi2'] / ris['dof']:.2f} con errori ricalibrati ({ris['n']} misure"
                 f"{', ' + str(ris['scartati']) + ' scartate' if ris['scartati'] else ''})")
        if ev.get("adattato") and ev.get("tE", 0) > 0:
            r.append(f"{ev['survey']} pubblica: tE = {ev['tE']:.2f} d, u0 = {ev['u0']:.3f}")
        if ris.get("al_limite"):
            r.append("Attenzione: l'adattamento è al limite (tE o u0 non determinati): il modello semplice non basta "
                     "(lente doppia, parallasse o sorgente molto debole e confusa con le stelle vicine).")
        if ris.get("punti_al_massimo", 99) < 5:
            r.append(f"Attenzione: solo {ris.get('punti_al_massimo')} misure vicino al massimo (forse il centro della "
                     "Galassia non era osservabile): u0, tE e fondo sono incerti.")
        for g in ris.get("anomalie", []):
            r.append(f"Anomalia candidata: {testo_data(g['t_inizio'], True)} → {testo_data(g['t_fine'], True)}, "
                     f"{g['n']} punti {g['segno']} il modello, Δχ² = {g['dchi2']:.0f} (a {g['tau']:+.2f} tE dal massimo)")
        if not ris.get("anomalie"):
            r.append("Nessuna anomalia evidente vicino al massimo (con questi dati).")
        if massa:
            m, d = massa["M"], massa["DL"]
            tipo = max(range(5), key=lambda k: massa["p_tipo"][k])
            r.append(f"Massa probabile della lente: {m[1]:.2f} M☉ (68 %: {m[0]:.2f}–{m[2]:.2f}), distanza {d[1]:.1f} kpc "
                     f"({d[0]:.1f}–{d[2]:.1f}); più probabile: {TIPI_IT[tipo]} ({100 * massa['p_tipo'][tipo]:.0f} %). "
                     "Solo probabilità: senza parallasse la massa non si misura.")
        for p in pianeti_ev or []:
            r.append(f"Pianeta pubblicato: {p['nome']} ({p['anno']}), {v(p['massa_terre'], '.1f')} masse terrestri, "
                     f"a = {v(p['a'], '.2f')} UA, distanza {v(p['distanza_pc'] / 1000 if p['distanza_pc'] else float('nan'), '.1f')} kpc")
        if ev["survey"] == "KMT" and kmt_riservato(ev["anno"]):
            r.append(f"Dati KMTNet {ev['anno']} riservati fino al 1° luglio {ev['anno'] + 1}: si possono guardare ma non "
                     "pubblicare.")
    else:
        r.append(f"{ev['nome']} – point-source point-lens (Paczyński) fit")
        r.append(f"t0 = HJD {ris['t0']:.4f} ± {v(ris['e_t0'], '.4f')} ({testo_data(ris['t0'], True)} UT)")
        r.append(f"tE = {ris['tE']:.3f} ± {v(ris['e_tE'])} d;  u0 = {ris['u0']:.4f} ± {v(ris['e_u0'], '.4f')};  "
                 f"Amax = {ris['Amax']:.2f}")
        if "Is" in ris:
            r.append(f"source I = {ris['Is']:.2f}; baseline I0 = {ris['I0']:.2f}; blending fbl = {ris['fbl']:.2f}")
        r.append(f"chi2/dof = {ris['chi2'] / ris['dof']:.2f} (errors rescaled per data set; {ris['n']} points, "
                 f"{ris['scartati']} isolated outliers removed)")
        if ev.get("adattato") and ev.get("tE", 0) > 0:
            r.append(f"{ev['survey']} published values: tE = {ev['tE']:.2f} d, u0 = {ev['u0']:.3f}")
        if ris.get("al_limite"):
            r.append("Warning: fit at the edge of the allowed range (tE or u0 unconstrained): a single lens does not "
                     "describe these data (binary lens, parallax or very faint blended source).")
        if ris.get("punti_al_massimo", 99) < 5:
            r.append(f"Warning: only {ris.get('punti_al_massimo')} points near the peak: u0, tE and blending are uncertain.")
        for g in ris.get("anomalie", []):
            r.append(f"Anomaly candidate: {testo_data(g['t_inizio'], True)} – {testo_data(g['t_fine'], True)} UT, "
                     f"{g['n']} points {'above' if g['segno'] == 'sopra' else 'below'} model, Δχ² = {g['dchi2']:.0f}")
        if not ris.get("anomalie"):
            r.append("No significant anomaly near the peak with these data.")
        if massa:
            m, d = massa["M"], massa["DL"]
            r.append(f"Lens mass (Galactic model, tE only): {m[1]:.2f} M☉ [{m[0]:.2f}, {m[2]:.2f}]; distance "
                     f"{d[1]:.1f} kpc [{d[0]:.1f}, {d[2]:.1f}]; P(brown dwarf) = {100 * massa['p_tipo'][0]:.0f} %, "
                     f"P(star) = {100 * massa['p_tipo'][1]:.0f} %, P(remnant) = {100 * sum(massa['p_tipo'][2:]):.0f} %")
        for p in pianeti_ev or []:
            r.append(f"Published planet: {p['nome']} ({p['anno']}): {v(p['massa_terre'], '.1f')} Earth masses, "
                     f"a = {v(p['a'], '.2f')} au")
        if ev["survey"] == "OGLE":
            r.append("Data: OGLE Early Warning System (" + ("Udalski 2003, AcA 53, 291" if ev["anno"] < 2010 else
                                                         "Udalski et al. 2015, AcA 65, 1") + "; ogle.astrouw.edu.pl).")
        else:
            r.append("Data: KMTNet (Kim et al. 2016, JKAS 49, 37), operated by KASI at CTIO, SAAO and SSO; "
                     "data transfer supported by KREONET.")
            if kmt_riservato(ev["anno"]):
                r.append(f"KMTNet {ev['anno']} data are proprietary until 1 July {ev['anno'] + 1}: not for publication.")
    testo = "\n".join(r)
    if it:      # virgola decimale nei testi italiani (non nei nomi degli eventi)
        testo = re.sub(r"(?<=\d)\.(?=\d)", ",", testo)
        # ☉ (U+2609) è fra i caratteri che su Linux Tk può disegnare a colori e far chiudere la finestra
        # (autotest del 6/12: «emoji nel testo»): nei testi della finestra si scrive per esteso
        testo = testo.replace(" M☉", " masse solari").replace("M☉", "masse solari")
    return testo


NOTE_IT = (
    ("Che cos'è una lente gravitazionale",
     "Quando una stella (la lente) passa quasi davanti a un'altra più lontana (la sorgente), la sua gravità piega la luce "
     "della sorgente e ne fa due immagini troppo vicine per essere separate: la sorgente sembra solo più luminosa. "
     "Lente, sorgente e Terra si muovono, quindi la luminosità sale e scende in giorni o settimane con una curva "
     "simmetrica, uguale in tutti i colori: è il segno che distingue il microlensing da una stella variabile."),
    ("Il modello di Paczyński",
     "Con una lente e una sorgente puntiformi l'amplificazione dipende solo dalla distanza u fra lente e sorgente "
     "in unità del raggio di Einstein: A = (u² + 2) / (u √(u² + 4)). Il moto è rettilineo, quindi "
     "u(t)² = u0² + ((t − t0)/tE)². Tre numeri descrivono tutto: t0 (il massimo), u0 (quanto passa vicino: più piccolo, "
     "più luce) e tE, il tempo di Einstein. Ogni telescopio ha in più due flussi: la sorgente e il fondo di stelle "
     "vicine che non vengono amplificate (blending)."),
    ("Il tempo di Einstein e la massa",
     "tE è l'unico numero che lega l'evento alla fisica della lente: tE = θE / μ, dove θE = √(κ M πrel) cresce con la "
     "massa M e μ è la velocità relativa sul cielo. Massa, distanza e velocità sono mescolate: dal solo tE la massa "
     "si può dire solo in probabilità, con un modello della Galassia (disco e barra, quante stelle di ogni massa, "
     "come si muovono). Il programma fa così e lo scrive sempre. Per misurare davvero la massa servono la parallasse "
     "(la Terra che gira attorno al Sole deforma la curva) e la dimensione della sorgente."),
    ("Pianeti",
     "Se la lente ha un pianeta, il pianeta fa una sua piccola lente: per qualche ora o qualche giorno la curva si "
     "stacca dal modello semplice con un picco o un buco. Il programma cerca gruppi di punti consecutivi tutti dallo "
     "stesso lato del modello: sono 'anomalie candidate'. Non tutte sono pianeti (stelle doppie, sorgenti doppie, "
     "rumore), e quelle vere vanno studiate con un modello a lente doppia (prossime versioni). Nei grandi eventi molto "
     "amplificati (u0 piccolo) i pianeti si vedono meglio. Le lenti senza stella, i pianeti vagabondi, danno eventi "
     "brevissimi: tE di poche ore."),
    ("OGLE-2005-BLG-390",
     "Il caso famoso: una super-Terra fredda di circa 5 masse terrestri attorno a una nana rossa, a 6–7 kpc. Il "
     "segnale del pianeta durò meno di un giorno, il 10 agosto 2005, circa 10 giorni dopo il massimo. OGLE da sola ha "
     "pochi punti nell'anomalia: furono le reti di telescopi PLANET e RoboNet a vederla bene (Beaulieu et al. 2006)."),
    ("Da dove vengono i dati",
     "OGLE (Varsavia, telescopio di Las Campanas in Cile) pubblica ogni anno l'Early Warning System con tutti gli "
     "eventi e le loro curve in banda I. KMTNet (Corea) ha tre telescopi in Cile, Sudafrica e Australia e segue il "
     "centro della Galassia quasi senza interruzioni: i suoi dati diventano pubblici il 1° luglio dell'anno dopo. "
     "MOA e PRIME (Nuova Zelanda, Sudafrica) al momento non si raggiungono dalla rete di casa. Il centro della Galassia "
     "si osserva da febbraio a ottobre: d'inverno non ci sono eventi nuovi."),
)


# =========================================================================== salvataggi
def nome_file(ev):
    return ev["nome"].replace(" ", "_")


def cartella_risultati():
    p = RISULTATI / time.strftime("%Y-%m-%d_%H%M")
    p.mkdir(parents=True, exist_ok=True)
    return p


def salva_scheda(ev, ris, massa, pianeti_ev, cartella, vista="massimo"):
    import matplotlib
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    cartella = Path(cartella)
    cartella.mkdir(parents=True, exist_ok=True)
    with matplotlib.rc_context({"font.size": 9}):
        fig = Figure(figsize=(11.69, 8.27), dpi=150, layout="constrained")
        FigureCanvasAgg(fig)
        sf = fig.subfigures(2, 1, height_ratios=[1.35, 1])
        disegna_curva(sf[0], ev, ris, vista=vista, residui=True, pianeti_ev=pianeti_ev)
        basso = sf[1].subfigures(1, 2, width_ratios=[1.25, 1])
        if massa is not None:
            disegna_massa(basso[0], massa)
        ax = basso[1].add_subplot(111)
        ax.set_axis_off()
        ax.text(0.0, 1.0, testo_risultati(ev, ris, massa, pianeti_ev, "en"), va="top", ha="left", fontsize=7.5,
                wrap=True, family="DejaVu Sans")
        fig.suptitle(f"{NOME_EN} {VERSIONE} – {ev['nome']}", fontsize=13, fontweight="bold")
        fig.text(0.995, 0.003, FIRMA, ha="right", va="bottom", fontsize=7, color="#6b7280")
        base = cartella / f"{nome_file(ev)}_microlensing"
        fig.savefig(str(base) + ".pdf")
        fig.savefig(str(base) + ".png", dpi=130)
    righe = salva_csv_adattamento(ev, ris, massa, pianeti_ev, cartella)
    return [Path(str(base) + ".pdf"), Path(str(base) + ".png"), righe]


CAMPI_CSV = ["event", "survey", "year", "ra_deg", "dec_deg", "l_deg", "b_deg", "t0_hjd", "t0_err", "u0", "u0_err",
             "tE_days", "tE_err", "Amax", "chi2_dof", "n_points", "I_source", "I_baseline", "blend_fbl",
             "published_tE", "published_u0", "n_anomaly_candidates", "best_anomaly_dchi2", "lens_mass_msun_p16",
             "lens_mass_msun_p50", "lens_mass_msun_p84", "lens_distance_kpc_p50", "p_brown_dwarf", "p_star",
             "p_remnant", "published_planets"]


def riga_csv(ev, ris, massa, pianeti_ev):
    g = lambda k: ris.get(k, float("nan")) if ris else float("nan")   # noqa: E731
    an = ris.get("anomalie", []) if ris else []
    return {"event": ev["nome"], "survey": ev["survey"], "year": ev["anno"], "ra_deg": f"{ev['ra']:.5f}",
            "dec_deg": f"{ev['dec']:.5f}", "l_deg": f"{ev.get('l', float('nan')):.4f}",
            "b_deg": f"{ev.get('b', float('nan')):.4f}", "t0_hjd": f"{g('t0'):.4f}", "t0_err": f"{g('e_t0'):.4f}",
            "u0": f"{g('u0'):.5f}", "u0_err": f"{g('e_u0'):.5f}", "tE_days": f"{g('tE'):.4f}",
            "tE_err": f"{g('e_tE'):.4f}", "Amax": f"{g('Amax'):.3f}",
            "chi2_dof": f"{g('chi2') / g('dof'):.3f}" if ris else "nan", "n_points": ris["n"] if ris else 0,
            "I_source": f"{g('Is'):.3f}", "I_baseline": f"{g('I0'):.3f}", "blend_fbl": f"{g('fbl'):.3f}",
            "published_tE": f"{ev.get('tE', float('nan')):.3f}", "published_u0": f"{ev.get('u0', float('nan')):.4f}",
            "n_anomaly_candidates": len(an), "best_anomaly_dchi2": f"{an[0]['dchi2']:.1f}" if an else "",
            "lens_mass_msun_p16": f"{massa['M'][0]:.3f}" if massa else "",
            "lens_mass_msun_p50": f"{massa['M'][1]:.3f}" if massa else "",
            "lens_mass_msun_p84": f"{massa['M'][2]:.3f}" if massa else "",
            "lens_distance_kpc_p50": f"{massa['DL'][1]:.2f}" if massa else "",
            "p_brown_dwarf": f"{massa['p_tipo'][0]:.3f}" if massa else "",
            "p_star": f"{massa['p_tipo'][1]:.3f}" if massa else "",
            "p_remnant": f"{sum(massa['p_tipo'][2:]):.3f}" if massa else "",
            "published_planets": "; ".join(p["nome"] for p in pianeti_ev or [])}


def salva_csv_adattamento(ev, ris, massa, pianeti_ev, cartella):
    p = Path(cartella) / f"{nome_file(ev)}_fit.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPI_CSV)
        w.writeheader()
        w.writerow(riga_csv(ev, ris, massa, pianeti_ev))
    return p


def salva_elenco(eventi, adattamenti, pianeti_tab, cartella, nome):
    p = Path(cartella) / f"{nome}_events.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        campi = ["event", "survey", "year", "ra_deg", "dec_deg", "l_deg", "b_deg", "t0_hjd", "t0_utc", "tE_days", "u0",
                 "Amax", "related_events", "published_planets", "our_tE_days", "our_u0", "our_anomaly_candidates"]
        w = csv.DictWriter(f, fieldnames=campi)
        w.writeheader()
        for e in eventi:
            a = adattamenti.get(e["nome"])
            w.writerow({"event": e["nome"], "survey": e["survey"], "year": e["anno"], "ra_deg": f"{e['ra']:.5f}",
                        "dec_deg": f"{e['dec']:.5f}", "l_deg": f"{e['l']:.4f}", "b_deg": f"{e['b']:.4f}",
                        "t0_hjd": f"{e['t0']:.4f}", "t0_utc": testo_data(e["t0"], True), "tE_days": f"{e['tE']:.3f}",
                        "u0": f"{e['u0']:.4f}", "Amax": f"{e.get('Amax', float('nan')):.3f}",
                        "related_events": " ".join(e.get("legami", [])),
                        "published_planets": "; ".join(x["nome"] for x in pianeti_di(e, pianeti_tab)),
                        "our_tE_days": f"{a['tE']:.3f}" if a else "", "our_u0": f"{a['u0']:.4f}" if a else "",
                        "our_anomaly_candidates": len(a.get("anomalie", [])) if a else ""})
    return p


# =========================================================================== autotest del motore (senza rete)
def autotest_motore(stampa=print):
    ok = n = 0

    def esito(nome, vero, nota=""):
        nonlocal ok, n
        n += 1
        ok += bool(vero)
        stampa(f"  {'OK  ' if vero else 'NO  '} {nome}" + (f" – {nota}" if nota else ""))
    # coordinate: Sgr A* e il centro della Galassia
    l, b = galattiche(266.41683, -29.00781)
    esito("coordinate galattiche di Sgr A*", abs(l + 0.056) < 0.01 and abs(b + 0.046) < 0.01, f"l = {float(l):.3f}, b = {float(b):.3f}")
    esito("ore e gradi sessagesimali", abs(sessagesimale("17:54:19.19", True) - 268.5799583) < 1e-6
          and abs(sessagesimale("-30:22:38.3", False) + 30.3773056) < 1e-6)
    # nomi
    esito("nomi degli eventi", chiave_evento("OB050390") == ("OGLE", 2005, 390) and
          chiave_evento("OGLE-2005-BLG-390L") == ("OGLE", 2005, 390) and
          nome_evento("OGLE", 2025, 100) == "OGLE-2025-BLG-0100" and chiave_evento("KMT-2024-BLG-2005L") == ("KMT", 2024, 2005))
    esito("regola dei dati KMTNet", kmt_riservato(2026, 2461380.5) and not kmt_riservato(2025, 2461380.5))
    # lettura dei formati
    lp = ("    Event     Field   StarNo  RA(J2000)   Dec(J2000)   Tmax(HJD)   Tmax(UT)      tau     umin  Amax  Dmag   fbl  I_bl    I0\n\n"
          "2005-BLG-390 BLG181.5 138492 17:54:19.19 -30:22:38.3 2453582.755 2005-07-31.25 11.73   0.332  3.136 1.241 0.910 15.561 15.664\n")
    e = leggi_lenses_par(lp, 2005)
    esito("lettura di lenses.par (OGLE-III)", len(e) == 1 and e[0]["nome"] == "OGLE-2005-BLG-390" and e[0]["cartella"] == "blg-390"
          and abs(e[0]["tE"] - 11.73) < 1e-9)
    kp = ("KMT-2025-BLG-0001 BLG01K0303.006782 1 1 17:52:40.01 -30:42:01.51  60748.35834    9.99  0.839  17.03  17.04  17.04 1   1.86  MB250060 OB250100\n"
          "KMT-2016-BLG-0001 SAO02K0103.022072 K2 1 17:54:14.09 -28:40:58.91 7549.19296   39.10  0.704  19.05  19.04  19.04 2   2.14 OB160785\n"
          "KMT-2026-BLG-0001 BLG01K0501.044914 1 17:51:48.16 -30:58:44.00  61114.14070  199.92  0.004  23.88  19.96  19.96 1   2.23\n")
    k = leggi_listpage(kp, 2025)
    esito("lettura di listpage.dat (2016, 2025, 2026)", len(k) == 3 and abs(k[0]["t0"] - 2460748.35834) < 1e-6
          and abs(k[1]["t0"] - 2457549.19296) < 1e-6 and k[0]["legami"] == ["MOA-2025-BLG-060", "OGLE-2025-BLG-0100"]
          and abs(k[2]["tE"] - 199.92) < 1e-9)
    # adattamento di una curva finta con due telescopi e blending
    rng = np.random.default_rng(7)
    vero = (2460500.0, 0.12, 25.0)
    insiemi = []
    for nome, fs, fb, sig, n_ in (("OGLE I", 1.0, 0.6, 0.02, 400), ("KMTC01", 3000.0, -500.0, 80.0, 900)):
        t = np.sort(rng.uniform(vero[0] - 300, vero[0] + 300, n_))
        A = amplificazione(t, *vero)
        f = fs * A + fb
        e_ = np.full(n_, sig) * (1 if nome == "OGLE I" else 1.0)
        insiemi.append(dict(nome=nome, survey=nome[:3].replace("KMT", "KMT").replace("OGL", "OGLE"), t=t,
                            f=f + rng.normal(0, sig, n_), e=e_ * 1.3, mag=False))
    ris = adatta(insiemi, dict(nome="prova", t0=vero[0] + 3, tE=40, u0=0.3, adattato=True))
    d = [(ris["t0"] - vero[0]) / ris["e_t0"], (ris["u0"] - vero[1]) / ris["e_u0"], (ris["tE"] - vero[2]) / ris["e_tE"]]
    esito("adattamento di una curva finta (2 telescopi, blending)", max(abs(x) for x in d) < 4,
          f"tE = {ris['tE']:.2f} ± {ris['e_tE']:.2f} (vero 25), u0 = {ris['u0']:.4f} (vero 0,12), scarti {['%+.1fσ' % x for x in d]}")
    esito("errori ricalibrati (1,3 → 1)", all(abs(dd["scala_errori"] * 1.3 - 1.3) < 0.15 or abs(dd["scala_errori"] - 1 / 1.3) < 0.15
                                              for dd in ris["insiemi"]),
          ", ".join(f"{dd['scala_errori']:.2f}" for dd in ris["insiemi"]))
    esito("nessuna anomalia in una curva semplice", not ris["anomalie"], f"{len(ris['anomalie'])} trovate")
    # pianeta finto: picco di 0,4 in amplificazione per 0,6 giorni a t0 + 8 giorni
    t = np.sort(np.concatenate([rng.uniform(vero[0] - 300, vero[0] + 300, 900), np.linspace(vero[0] + 7.6, vero[0] + 8.4, 25)]))
    A = amplificazione(t, *vero) + 0.4 * np.exp(-0.5 * ((t - vero[0] - 8.0) / 0.12) ** 2)
    ins2 = [dict(nome="KMTC01", survey="KMT", t=t, f=1000 * A + rng.normal(0, 15, len(t)), e=np.full(len(t), 15.0), mag=False)]
    r2 = adatta(ins2, dict(nome="prova2", t0=vero[0], tE=25, u0=0.12, adattato=True))
    an = r2["anomalie"]
    esito("trova un pianeta finto (picco a t0 + 8 d)", bool(an) and abs(0.5 * (an[0]["t_inizio"] + an[0]["t_fine"]) - vero[0] - 8) < 0.5,
          f"Δχ² = {an[0]['dchi2']:.0f}" if an else "non trovato")
    # massa: evento tipico verso il bulge
    m = massa_lente(20.0, 0.5, 1.0, -3.0, n=120000)
    esito("massa per tE = 20 d (tipico: 0,1–1 M☉)", 0.1 < m["M"][1] < 1.0 and 2 < m["DL"][1] < 9,
          f"M = {m['M'][1]:.2f} M☉, D_L = {m['DL'][1]:.1f} kpc, p_bulge = {m['p_bulbo']:.2f}, n_eff = {m['n_eff']:.0f}")
    m2 = massa_lente(0.3, 0.05, 1.0, -3.0, n=120000)
    m3 = massa_lente(150.0, 5.0, 1.0, -3.0, n=120000)
    esito("tE corto → massa piccola, tE lungo → massa grande", m2["M"][1] < m["M"][1] < m3["M"][1],
          f"{m2['M'][1]:.3f} < {m['M'][1]:.2f} < {m3['M'][1]:.2f} M☉; P(resti) tE 150 d = {sum(m3['p_tipo'][2:]):.2f}")
    return ok, n
