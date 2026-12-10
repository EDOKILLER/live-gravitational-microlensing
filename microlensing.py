#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lenti gravitazionali in diretta 1.0 – microlensing verso il centro della Galassia
© 2026 Edoardo Battistel · licenza BSD-3

Finestra costruita con la libreria comune finestra_comune.py 1.1.
Uso:
    python3 microlensing.py                               finestra
    python3 microlensing.py --autotest                    prove dei calcoli + dati veri + finestra
    python3 microlensing.py --scala 200                   dimensione del testo all'avvio
    python3 microlensing.py --evento OGLE-2005-BLG-390    scheda PDF + PNG + CSV senza finestra
                            (con --unisci: anche i dati dell'altra survey)
    python3 microlensing.py --elenco OGLE --anno 2026     elenco degli eventi in CSV senza finestra
"""
import argparse
import math
import sys
import tempfile
import time
import traceback
from pathlib import Path

import motore_microlensing as mm

VERSIONE = mm.VERSIONE
NOME = "Lenti gravitazionali in diretta"

SURVEY = {"OGLE": "OGLE", "KMTNet": "KMT"}
FILTRI = ("Tutti gli eventi", "Pianeti pubblicati", "Alta amplificazione (u0 < 0,05)", "Brevissimi (tE < 2 giorni)",
          "Lunghi (tE > 100 giorni)")
VISTE = {"Attorno al massimo": "massimo", "Tutto l'evento": "evento", "Tutti i dati": "tutto"}
BASE = dict(survey="OGLE", anno=mm.anno_in_corso(), evento="", filtro=FILTRI[0], vista="Attorno al massimo",
            residui=True, unisci=False)


class Programma:
    def __init__(self, autotest=False, scala=None, rete=True):
        import finestra_comune as fc
        from tkinter import ttk
        import tkinter as tk
        self.fc, self.tk, self.ttk = fc, tk, ttk
        self.autotest = autotest
        self.rete = rete
        f = self.f = fc.Finestra("LentiGravitazionali", f"{NOME} {VERSIONE} – microlensing verso il centro della Galassia",
                                 programma="lenti_gravitazionali", icona="lenti_gravitazionali.png", versione=VERSIONE,
                                 impostazioni_base=BASE, autotest=autotest, scala=scala)
        self.imp = f.impostazioni
        # riga di stato corta (regola 22a): anche i messaggi della libreria passano dall'accorciamento
        f.stato = lambda testo, _orig=fc.Finestra.stato: _orig(f, self.breve(testo))
        self.elenchi = {}            # (survey, anno) → eventi
        self.eventi = []             # eventi dell'anno mostrato
        self.visibili = {}           # etichetta → evento
        self.pianeti = {}
        self.ultime = {}
        self.ev = None
        self.ris = {}                # (nome, unisci) → (ris, massa, insiemi, controparte)
        self.cartella = None
        self.carico = None
        self.calcolo = None
        self.pendente = False
        self.lavoro_scheda = None
        self.lavoro_elenco = None
        self.errori = []
        self._costruisci()
        f.radice.after(200, self.avvio)

    # ------------------------------------------------------------------ finestra
    def _costruisci(self):
        fc, ttk, tk, f = self.fc, self.ttk, self.tk, self.f
        pannello = fc.PannelloDiviso(f.corpo)
        pannello.pack(fill="both", expand=True)
        col = self.colonna = fc.ColonnaScorrevole(pannello)
        destra = ttk.Frame(pannello)
        pannello.metti(col, destra)
        i = col.interno
        intro = fc.Etichetta(i, "Una stella passa davanti a un'altra e la sua gravità ne ingrandisce la luce: scegli un "
                                "evento, il programma adatta il modello e stima la massa della lente.", style="Piccolo.TLabel")
        col.aggiungi(intro)
        f.nascondi_da_scala(intro)
        surv = "KMTNet" if self.imp.get("survey") == "KMT" else "OGLE"
        self.t_survey = col.aggiungi(fc.RigaTendina(i, "Survey", list(SURVEY), tk.StringVar(f.radice, value=surv),
                                                    comando=lambda v: self._cambio_anno()))
        anni = self._anni(SURVEY[surv])
        anno = int(self.imp.get("anno", BASE["anno"]))
        anno = anno if anno in anni else anni[0]
        self.t_anno = col.aggiungi(fc.RigaTendina(i, "Anno", [str(a) for a in anni],
                                                  tk.StringVar(f.radice, value=str(anno)),
                                                  comando=lambda v: self._cambio_anno()))
        filtro = self.imp.get("filtro") if self.imp.get("filtro") in FILTRI else FILTRI[0]
        self.t_filtro = col.aggiungi(fc.RigaTendina(i, "Mostra", FILTRI, tk.StringVar(f.radice, value=filtro), larga=True,
                                                    comando=lambda v: self._cambio("filtro", v, rifiltra=True)))
        self.var_cerca = tk.StringVar(f.radice, value="")
        col.aggiungi(fc.RigaCampo(i, "Cerca (numero o nome)", self.var_cerca, caratteri=10))
        self.var_cerca.trace_add("write", lambda *a: self._filtra())
        self.t_evento = col.aggiungi(fc.RigaTendina(i, "Evento", ["(carico l'elenco…)"], larga=True,
                                                    comando=self._scelta_evento))
        self.info = col.aggiungi(fc.Etichetta(i, ""))
        self.s_unisci = col.aggiungi(fc.Spunta(i, "Unisci i dati dell'altra survey (stesso evento visto da OGLE e KMTNet)",
                                               tk.BooleanVar(f.radice, value=bool(self.imp.get("unisci"))),
                                               comando=self._cambio_unisci))
        vista = self.imp.get("vista") if self.imp.get("vista") in VISTE else BASE["vista"]
        self.t_vista = col.aggiungi(fc.RigaTendina(i, "Curva di luce", list(VISTE), tk.StringVar(f.radice, value=vista),
                                                   larga=True, comando=lambda v: self._cambio("vista", v)))
        self.s_residui = col.aggiungi(fc.Spunta(i, "Residui sotto la curva (dati meno modello)",
                                                tk.BooleanVar(f.radice, value=bool(self.imp.get("residui", True))),
                                                comando=lambda: self._cambio("residui", self.s_residui.get())))
        self.suggerimento = col.aggiungi(fc.Suggerimento(i))
        riga = fc.RigaPulsanti(i)
        self.b_ricarica = riga.pulsante("Riscarica i dati", self.riscarica)
        col.aggiungi(riga)
        col.aggiungi(f.tendina_scala(i))
        # schede (nomi corti, regola 19)
        sc = self.schede = fc.Schede(destra)
        sc.pack(fill="both", expand=True)
        self.g_curva = fc.Grafico(sc.aggiungi("Curva"), nome_file="curva_di_luce")
        self.g_curva.pack(fill="both", expand=True)
        self.g_massa = fc.Grafico(sc.aggiungi("Massa"), nome_file="massa_della_lente")
        self.g_massa.pack(fill="both", expand=True)
        self.g_cielo = fc.Grafico(sc.aggiungi("Cielo"), nome_file="eventi_nel_cielo")
        self.g_cielo.pack(fill="both", expand=True)
        par = sc.aggiungi("Parametri", padding=8)
        par.columnconfigure(0, weight=1)
        par.rowconfigure(0, weight=3)
        par.rowconfigure(1, weight=2)
        # autotest del 6/12: al 200 % l'etichetta era alta 2404 px e usciva dalla finestra; una ColonnaScorrevole
        # nella scheda nascosta (tela larga 1 px → a capo ogni 40 px) ha fatto chiudere X con «BadAlloc
        # X_CreatePixmap». Un campo di testo Tk va a capo e scorre senza immagini giganti.
        riquadro = ttk.Frame(par)
        riquadro.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        riquadro.columnconfigure(0, weight=1)
        riquadro.rowconfigure(0, weight=1)
        sfondo = f.stile.lookup("TFrame", "background") or None
        self.testo_par = tk.Text(riquadro, wrap="word", font="TkDefaultFont", width=1, height=1, relief="flat",
                                 borderwidth=0, highlightthickness=0, padx=6, pady=4, background=sfondo,
                                 state="disabled")
        barra_par = ttk.Scrollbar(riquadro, orient="vertical", command=self.testo_par.yview)
        self.testo_par.configure(yscrollcommand=barra_par.set)
        self.testo_par.grid(row=0, column=0, sticky="nsew")
        barra_par.grid(row=0, column=1, sticky="ns")
        self.tab_par = fc.Tabella(par, [("tel", "Telescopio", "KMTNet South Africa (SAAO) 41"), ("n", "Misure", "99999"),
                                        ("err", "Errori ×", "99,99"), ("fs", "Sorgente I", "99,99"),
                                        ("fb", "Fondo I", "99,99")], altezza=6)
        self.tab_par.grid(row=1, column=0, sticky="nsew")
        self._non_allargare(self.tab_par)
        el = sc.aggiungi("Elenco", padding=8)
        el.columnconfigure(0, weight=1)
        el.rowconfigure(1, weight=1)
        self.testo_elenco = fc.Etichetta(el, "Un clic su una riga apre l'evento.")
        self.testo_elenco.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.tab_elenco = fc.Tabella(el, [("e", "Evento", "OGLE-2026-BLG-0001"), ("t0", "Massimo", "2026-01-24"),
                                          ("te", "tE (giorni)", "999,9"), ("u0", "u0", "0,000"), ("a", "Amax", "9999,9"),
                                          ("l", "l, b (°)", "+10,0 −5,0"), ("p", "Note", "pianeta pubblicato")], altezza=8)
        self.tab_elenco.grid(row=1, column=0, sticky="nsew")
        self._non_allargare(self.tab_elenco)
        self.tab_elenco.albero.bind("<<TreeviewSelect>>", self._riga_elenco, add="+")
        ic = sc.aggiungi("In corso", padding=8)
        ic.columnconfigure(0, weight=1)
        ic.rowconfigure(1, weight=1)
        self.testo_corso = fc.Etichetta(ic, "")
        self.testo_corso.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.tab_corso = fc.Tabella(ic, [("e", "Evento", "OGLE-2026-BLG-0001"), ("t0", "Massimo", "2026-01-24"),
                                         ("te", "tE (giorni)", "999,9"), ("a", "Amax", "9999,9"),
                                         ("s", "Stato", "in attesa (stagione chiusa)"), ("u", "Ultima misura", "2026-11-01")],
                                    altezza=8)
        self.tab_corso.grid(row=1, column=0, sticky="nsew")
        self._non_allargare(self.tab_corso)
        self.tab_corso.albero.bind("<<TreeviewSelect>>", self._riga_corso, add="+")
        note = fc.ColonnaScorrevole(sc.aggiungi("Note"), caratteri=0)
        note.pack(fill="both", expand=True)
        for titolo, testo in mm.NOTE_IT:
            note.aggiungi(fc.Etichetta(note.interno, titolo, style="Titolo.TLabel"), pady=(8, 2))
            note.aggiungi(fc.Etichetta(note.interno, testo), pady=(0, 6))
        self.registro = fc.Registro(sc.aggiungi("Registro"))
        self.registro.pack(fill="both", expand=True)
        b = f.barra
        self.b_scheda = b.pulsante("Salva la scheda (PDF + PNG)", self.salva_scheda, grande=True)
        self.b_elenco = b.pulsante("Salva l'elenco (CSV)", self.salva_elenco)
        b.pulsante("Apri la cartella dei risultati", self.apri_cartella)
        b.pulsante("Esci", f.chiudi)

    @staticmethod
    def _non_allargare(tabella):
        """Regola 22c: una tabella con molte colonne non deve allargare la finestra."""
        tabella.configure(width=200, height=120)
        tabella.grid_propagate(False)

    @staticmethod
    def _anni(survey):
        return mm.ANNI_OGLE if survey == "OGLE" else mm.ANNI_KMT

    # ------------------------------------------------------------------ messaggi
    def avvisa(self, testo):
        self.registro.scrivi(f"{time.strftime('%H:%M:%S')}  {testo}")
        self.f.stato(self.breve(testo))
        if self.autotest:
            print("   ·", testo, flush=True)

    @staticmethod
    def breve(testo, massimo=90):
        riga = str(testo).splitlines()[0] if str(testo).strip() else ""
        riga = " ".join(Path(p).name if "/" in p and len(p) > 25 and "//" not in p else p for p in riga.split(" "))
        return riga if len(riga) <= massimo else riga[:massimo - 1] + "…"

    def _errore(self, titolo, testo):
        self.errori.append(f"{titolo}: {testo[-500:]}")
        self.registro.scrivi(testo)
        ultima = testo.strip().splitlines()[-1] if testo.strip() else testo
        self.avvisa(f"{titolo}: {ultima}")
        if not self.autotest:
            self.f.errore(titolo, testo[-3000:])

    # ------------------------------------------------------------------ elenchi
    def survey(self):
        return SURVEY.get(self.t_survey.get(), "OGLE")

    def anno(self):
        try:
            return int(self.t_anno.get())
        except ValueError:
            return mm.anno_in_corso()

    def avvio(self):
        rete = self.rete

        def lavoro(avvisa, fermo):
            p = mm.pianeti(rete, avvisa)
            u = mm.ultime_misure_ogle(rete, avvisa)
            return p, u

        def fine(valore):
            self.pianeti, self.ultime = valore
            self.avvisa(f"{sum(len(v) for v in self.pianeti.values())} pianeti pubblicati scoperti col microlensing")
            self._cambio_anno(primo=True)
        self.fc.Lavoro(self.f, lavoro, al_termine=fine, al_errore=lambda t: (self._errore("Avvio", t),
                                                                              self._cambio_anno(primo=True)),
                       al_messaggio=self.avvisa)

    def _cambio_anno(self, primo=False, forza=False):
        s = self.survey()
        anni = self._anni(s)
        self.t_anno.imposta_valori([str(a) for a in anni])
        if self.anno() not in anni:
            self.t_anno.set(str(anni[0]))
        a = self.anno()
        self.imp.imposta("survey", s)
        self.imp.imposta("anno", a)
        if self.carico is not None and self.carico.attivo:
            self.f.radice.after(300, lambda: self._cambio_anno(primo, forza))
            return
        rete = self.rete
        if forza:
            self.elenchi.pop((s, a), None)

        def lavoro(avvisa, fermo):
            if (s, a) not in self.elenchi:
                if forza:
                    for nome in (f"ogle/{a}_lenses.par", f"kmt/{a}_listpage.dat"):
                        p = mm.CACHE / nome
                        if p.exists():
                            p.unlink()
                self.elenchi[(s, a)] = mm.elenco(s, a, rete, avvisa)
            return s, a, self.elenchi[(s, a)]
        self.avvisa(f"carico l'elenco {self.t_survey.get()} {a}…")
        self.carico = self.fc.Lavoro(self.f, lavoro, al_termine=lambda v: self._elenco_pronto(v, primo),
                                     al_errore=lambda t: self._errore(f"Elenco {self.t_survey.get()} {a} non disponibile", t),
                                     al_messaggio=self.avvisa, pulsanti=[self.b_ricarica, self.b_elenco])

    def _elenco_pronto(self, valore, primo=False):
        s, a, eventi = valore
        if (s, a) != (self.survey(), self.anno()):
            return
        self.eventi = eventi
        self.avvisa(f"{len(eventi)} eventi {self.t_survey.get()} {a}"
                    + (f" (dati riservati fino al 1° luglio {a + 1})" if s == "KMT" and mm.kmt_riservato(a) else ""))
        self._filtra()
        self._riempi_elenco()
        self._riempi_corso()
        self.g_cielo.disegna(lambda fig: mm.disegna_cielo(fig, self.eventi, self.ev if self.ev in self.eventi else None,
                                                          self.pianeti))
        scelto = None
        nome = self.imp.get("evento", "")
        if nome:
            scelto = next((e for e in eventi if e["nome"] == nome), None)
        if scelto is None:
            scelto = self._predefinito(eventi)
        if scelto is not None:
            self.seleziona(scelto)

    def _predefinito(self, eventi):
        adesso = mm.jd_ora()
        passati = [e for e in eventi if e.get("adattato") and e["tE"] > 0 and e["t0"] < adesso]
        if not passati:
            return eventi[0] if eventi else None
        return max(passati, key=lambda e: e["t0"])

    def etichetta(self, e):
        tE = f"{e['tE']:.1f}".replace(".", ",") if e["tE"] > 0 else "?"
        return f"{e['nome']} · {tE} d" + (" *" if mm.pianeti_di(e, self.pianeti) else "")

    def _passa_filtro(self, e):
        f = self.t_filtro.get()
        if f == FILTRI[1]:
            return bool(mm.pianeti_di(e, self.pianeti))
        if f == FILTRI[2]:
            return e.get("adattato") and 0 < e["u0"] < 0.05
        if f == FILTRI[3]:
            return 0 < e["tE"] < 2
        if f == FILTRI[4]:
            return e["tE"] > 100
        return True

    def _filtra(self):
        testo = self.var_cerca.get().strip().upper().replace(" ", "")
        self.visibili = {}
        for e in self.eventi:
            if not self._passa_filtro(e):
                continue
            if testo:
                if testo.isdigit():
                    if int(testo) != e["numero"]:
                        continue
                elif testo.replace("-", "") not in e["nome"].replace("-", ""):
                    continue
            self.visibili[self.etichetta(e)] = e
        valori = list(self.visibili) or ["(nessun evento)"]
        self.t_evento.imposta_valori(valori)
        if self.ev is not None and self.etichetta(self.ev) in self.visibili:
            self.t_evento.set(self.etichetta(self.ev))
        elif len(self.visibili) == 1 and testo:
            self.seleziona(next(iter(self.visibili.values())))
        self._suggerimento()

    def _scelta_evento(self, valore):
        e = self.visibili.get(valore)
        if e is not None:
            self.seleziona(e)

    def _cambio(self, chiave, valore, rifiltra=False):
        self.imp.imposta(chiave, valore)
        if rifiltra:
            self._filtra()
            self._riempi_elenco()
        self._mostra()

    def _cambio_unisci(self):
        self.imp.imposta("unisci", self.s_unisci.get())
        if self.ev is not None:
            self.calcola()

    def _suggerimento(self):
        testo = ""
        if any(" *" in k for k in self.visibili):
            testo = "* = evento con un pianeta pubblicato (NASA Exoplanet Archive)."
        if self.survey() == "KMT" and mm.kmt_riservato(self.anno()):
            testo = (f"Dati KMTNet {self.anno()} riservati fino al 1° luglio {self.anno() + 1}: si possono guardare, "
                     "non pubblicare. " + testo).strip()
        if self.eventi and not self.visibili:
            testo = "Nessun evento con questo filtro: prova «Tutti gli eventi» o un altro anno."
        self.suggerimento.mostra(testo)

    # ------------------------------------------------------------------ tabelle
    def _riempi_elenco(self):
        alb = self.tab_elenco.albero
        alb.delete(*alb.get_children())
        for etich, e in self.visibili.items():
            note = []
            if mm.pianeti_di(e, self.pianeti):
                note.append("pianeta pubblicato")
            if not e.get("adattato"):
                note.append("non adattato")
            elif 0 < e["u0"] < 0.05:
                note.append("alta amplificazione")
            alb.insert("", "end", iid=e["nome"], values=[
                e["nome"], mm.testo_data(e["t0"]), f"{e['tE']:.1f}".replace(".", ","), f"{e['u0']:.3f}".replace(".", ","),
                f"{e.get('Amax', 0):.1f}".replace(".", ","), f"{e['l']:+.1f} {e['b']:+.1f}".replace(".", ",").replace("-", "−"),
                ", ".join(note)])
        n = len(self.visibili)
        self.testo_elenco.configure(text=f"{n} eventi {self.t_survey.get()} {self.anno()} con il filtro «{self.t_filtro.get()}». "
                                         "Un clic su una riga apre l'evento.")

    def _riga_elenco(self, _evento=None):
        sel = self.tab_elenco.albero.selection()
        if sel and (self.ev is None or sel[0] != self.ev["nome"]):
            e = next((x for x in self.eventi if x["nome"] == sel[0]), None)
            if e is not None:
                self.seleziona(e)

    def _riempi_corso(self):
        alb = self.tab_corso.albero
        alb.delete(*alb.get_children())
        a = self.anno()
        if a != mm.anno_in_corso():
            self.testo_corso.configure(text=f"«In corso» vale per l'anno in corso ({mm.anno_in_corso()}): scegli quell'anno "
                                            "nella colonna a sinistra.")
            return
        recenti, ultima = mm.eventi_recenti(self.eventi, self.ultime)
        adesso = mm.jd_ora()
        if ultima and adesso - ultima > 20:
            testo = (f"La stagione {a} è finita: l'ultima misura OGLE è del {mm.testo_data(ultima)}. Il centro della "
                     "Galassia è dietro al Sole fino a febbraio, poi tornano gli eventi nuovi. Qui sotto gli eventi col "
                     "massimo più vicino alla fine della stagione.")
        else:
            alti = [r for r in recenti if r["alta"] and r["stato"] in ("in salita", "al massimo")]
            testo = (f"Eventi col massimo più vicino a oggi. Ultima misura OGLE: {mm.testo_data(ultima)}. "
                     + (f"Molto amplificati in arrivo: {', '.join(r['ev']['nome'] for r in alti)} (lì i pianeti si vedono "
                        "meglio)." if alti else "Nessun evento molto amplificato in arrivo."))
        self.testo_corso.configure(text=testo)
        for r in recenti:
            e = r["ev"]
            alb.insert("", "end", iid=e["nome"], values=[
                e["nome"], mm.testo_data(e["t0"]), f"{e['tE']:.1f}".replace(".", ","),
                f"{e.get('Amax', 0):.1f}".replace(".", ",") + (" (alta)" if r["alta"] else ""), r["stato"],
                mm.testo_data(r["ultima"]["jd"]) if r["ultima"] else "–"])

    def _riga_corso(self, _evento=None):
        sel = self.tab_corso.albero.selection()
        if sel and (self.ev is None or sel[0] != self.ev["nome"]):
            e = next((x for x in self.eventi if x["nome"] == sel[0]), None)
            if e is not None:
                self.seleziona(e)

    # ------------------------------------------------------------------ calcolo
    def seleziona(self, e):
        self.ev = e
        self.imp.imposta("evento", e["nome"])
        et = self.etichetta(e)
        if et in self.visibili:
            self.t_evento.set(et)
        self._info_evento()
        self.g_cielo.disegna(lambda fig: mm.disegna_cielo(fig, self.eventi, e, self.pianeti))
        self.calcola()

    def _info_evento(self, ris=None):
        e = self.ev
        if e is None:
            return
        righe = [f"Massimo {mm.testo_data(e['t0'], True)} UT, l = {e['l']:+.2f}°, b = {e['b']:+.2f}°"]
        if e.get("adattato"):
            righe.append(f"{self.t_survey.get()}: tE = {e['tE']:.1f} giorni, u0 = {e['u0']:.3f}, Amax = {e.get('Amax', 0):.1f}")
        else:
            righe.append(f"{self.t_survey.get()} non ha ancora adattato questo evento.")
        if e.get("legami"):
            righe.append("Stesso evento: " + ", ".join(e["legami"]))
        for p in mm.pianeti_di(e, self.pianeti):
            righe.append(f"Pianeta pubblicato: {p['nome']}")
        if ris is not None and ris[0].get("anomalie"):
            righe.append(f"{len(ris[0]['anomalie'])} anomalie candidate (in viola nella curva)")
        self.info.configure(text="\n".join(righe).replace(".", ","))

    def unisci(self):
        return bool(self.s_unisci.get())

    def calcola(self):
        if self.ev is None:
            return
        if self.calcolo is not None and self.calcolo.attivo:
            self.pendente = True
            return
        self.pendente = False
        e, unisci, rete = self.ev, self.unisci(), self.rete
        chiave = (e["nome"], unisci)
        if chiave in self.ris:
            self._mostra()
            return

        def lavoro(avvisa, fermo):
            insiemi = mm.curva_di_luce(e, rete, avvisa)
            altro = None
            if unisci:
                altro = mm.controparte(e, rete, avvisa, self.elenchi)
                if altro is not None:
                    try:
                        insiemi = insiemi + mm.curva_di_luce(altro, rete, avvisa)
                        avvisa(f"unisco i dati di {altro['nome']}")
                    except Exception as ex:  # noqa: BLE001
                        avvisa(f"dati di {altro['nome']} non disponibili: {type(ex).__name__}")
                        altro = None
                else:
                    avvisa("nessun evento corrispondente nell'altra survey")
            avvisa(f"adatto il modello di Paczyński a {e['nome']}…")
            ris = mm.adatta(insiemi, e, avvisa)
            massa = None
            try:
                massa = mm.massa_lente(ris["tE"], ris["e_tE"], e["l"], e["b"])
            except Exception as ex:  # noqa: BLE001
                avvisa(f"massa non stimata: {ex}")
            return chiave, (ris, massa, insiemi, altro)

        def fine(valore):
            k, v = valore
            self.ris[k] = v
            if self.pendente or self.ev is None or k != (self.ev["nome"], self.unisci()):
                self.calcola()
                return
            self._mostra()

        def errore(t):
            self._errore(f"{e['nome']}: adattamento non riuscito", t)
            if self.pendente:
                self.calcola()
        self.f.stato(f"scarico e adatto {e['nome']}…")
        self.calcolo = self.fc.Lavoro(self.f, lavoro, al_termine=fine, al_errore=errore, al_messaggio=self.avvisa,
                                      pulsanti=[self.b_scheda])

    def attuale(self):
        if self.ev is None:
            return None
        return self.ris.get((self.ev["nome"], self.unisci()))

    def _mostra(self):
        v = self.attuale()
        e = self.ev
        if v is None or e is None:
            return
        ris, massa, insiemi, altro = v
        vista = VISTE.get(self.t_vista.get(), "massimo")
        residui = self.s_residui.get()
        pp = mm.pianeti_di(e, self.pianeti)
        self.g_curva.nome_file = f"{mm.nome_file(e)}_curva"
        self.g_curva.disegna(lambda fig: mm.disegna_curva(fig, e, ris, vista=vista, residui=residui, pianeti_ev=pp))
        self.g_massa.nome_file = f"{mm.nome_file(e)}_massa"
        self.g_massa.disegna(lambda fig: mm.disegna_massa(fig, massa))
        testo = mm.testo_risultati(e, ris, massa, pp, "it")
        if altro is not None:
            testo += f"\nDati uniti: {e['nome']} + {altro['nome']}."
        self.testo_par.configure(state="normal")
        self.testo_par.delete("1.0", "end")
        self.testo_par.insert("1.0", testo)
        self.testo_par.configure(state="disabled")
        self.tab_par.svuota()
        for d in ris["insiemi"]:
            def mag(x):
                return f"{mm.ZP - 2.5 * math.log10(x):.2f}".replace(".", ",") if d.get("mag") and x > 0 else "–"
            self.tab_par.inserisci([mm.etichetta_insieme(d), len(d["t"]), f"{d['scala_errori']:.2f}".replace(".", ","),
                                    mag(d["fs"]), mag(d["fb"])])
        self._info_evento(v)

    def riscarica(self):
        """Toglie dalla cache elenco e curva dell'evento scelto e li scarica di nuovo."""
        if self.ev is not None:
            e = self.ev
            for p in (mm.CACHE / "ogle" / str(e["anno"])).glob(f"{e.get('cartella', '-')}_phot.dat"):
                p.unlink()
            for p in (mm.CACHE / "kmt" / str(e["anno"])).glob(f"KB{e['anno'] % 100:02d}{e['numero']:04d}_*"):
                p.unlink()
            self.ris = {k: v for k, v in self.ris.items() if k[0] != e["nome"]}
        self._cambio_anno(forza=True)

    # ------------------------------------------------------------------ salvataggi
    def _cartella(self):
        if self.cartella is None:
            self.cartella = mm.cartella_risultati()
        return self.cartella

    def salva_scheda(self):
        v = self.attuale()
        if v is None:
            self.f.messaggio("Scheda", "Aspetta che l'adattamento sia finito.")
            return
        ris, massa, _, _ = v
        e = self.ev
        pp = mm.pianeti_di(e, self.pianeti)
        vista = VISTE.get(self.t_vista.get(), "massimo")
        cartella = self._cartella()

        def fine(file):
            self.avvisa("scheda salvata: " + ", ".join(Path(p).name for p in file))
            if not self.autotest:
                self.f.messaggio("Scheda salvata", "Ho salvato:\n" + "\n".join(str(p) for p in file))
        self.lavoro_scheda = self.fc.Lavoro(self.f, lambda avvisa, fermo: mm.salva_scheda(e, ris, massa, pp, cartella, vista),
                                            al_termine=fine, al_errore=lambda t: self._errore("Scheda non salvata", t),
                                            al_messaggio=self.avvisa, pulsanti=[self.b_scheda])

    def salva_elenco(self):
        if not self.eventi:
            return
        eventi = list(self.visibili.values()) or self.eventi
        adatt = {k[0]: v[0] for k, v in self.ris.items()}
        nome = f"{self.survey()}_{self.anno()}"
        cartella = self._cartella()

        def fine(p):
            self.avvisa(f"elenco salvato: {Path(p).name}")
            if not self.autotest:
                self.f.messaggio("Elenco salvato", f"Ho salvato:\n{p}")
        self.lavoro_elenco = self.fc.Lavoro(self.f, lambda avvisa, fermo: mm.salva_elenco(eventi, adatt, self.pianeti,
                                                                                          cartella, nome),
                                            al_termine=fine, al_errore=lambda t: self._errore("Elenco non salvato", t),
                                            al_messaggio=self.avvisa, pulsanti=[self.b_elenco])

    def apri_cartella(self):
        p = self.cartella or mm.RISULTATI
        p.mkdir(parents=True, exist_ok=True)
        if not self.fc.apri_con_sistema(p):
            self.f.messaggio("Cartella dei risultati", str(p))

    def avvia(self):
        self.f.avvia()


# =========================================================================== senza finestra
def trova_evento(nome, rete=True):
    k = mm.chiave_evento(nome)
    if not k or k[0] not in ("OGLE", "KMT"):
        raise ValueError(f"nome non riconosciuto: {nome} (esempi: OGLE-2005-BLG-390, KMT-2025-BLG-0001)")
    e = next((x for x in mm.elenco(k[0], k[1], rete, print) if x["numero"] == k[2]), None)
    if e is None:
        raise ValueError(f"{nome} non è nell'elenco {k[0]} {k[1]}")
    return e


def senza_finestra(args):
    cartella = Path(args.cartella) if args.cartella else mm.cartella_risultati()
    cartella.mkdir(parents=True, exist_ok=True)
    pt = mm.pianeti(True, print)
    if args.evento:
        e = trova_evento(args.evento)
        insiemi = mm.curva_di_luce(e, True, print)
        if args.unisci:
            altro = mm.controparte(e, True, print)
            if altro is not None:
                insiemi += mm.curva_di_luce(altro, True, print)
                print("uniti i dati di", altro["nome"])
        ris = mm.adatta(insiemi, e, print)
        massa = mm.massa_lente(ris["tE"], ris["e_tE"], e["l"], e["b"])
        print(mm.testo_risultati(e, ris, massa, mm.pianeti_di(e, pt), "en"))
        for p in mm.salva_scheda(e, ris, massa, mm.pianeti_di(e, pt), cartella):
            print("salvato:", p)
    if args.elenco:
        s = "KMT" if args.elenco.upper().startswith("KMT") else "OGLE"
        anno = args.anno or mm.anno_in_corso()
        ev = mm.elenco(s, anno, True, print)
        print("salvato:", mm.salva_elenco(ev, {}, pt, cartella, f"{s}_{anno}"))
    return 0


# =========================================================================== autotest
def autotest(scala=None):
    print(f"=== AUTOTEST {NOME} {VERSIONE} – {time.strftime('%d/%m/%Y %H:%M:%S')}")
    import matplotlib
    import numpy as np
    import scipy
    print(f"Python {sys.version.split()[0]}, numpy {np.__version__}, scipy {scipy.__version__}, matplotlib {matplotlib.__version__}")
    esiti = []
    print("--- 1. Calcoli (senza rete)")
    ok, n = mm.autotest_motore()
    esiti.append(("calcoli", ok == n, f"{ok}/{n}"))
    temp = Path(tempfile.mkdtemp(prefix="lenti_gravitazionali_autotest_"))
    mm.RISULTATI = temp                      # l'autotest non tocca i risultati di Edoardo (la cache sì: è la stessa)
    print("--- 2. Finestra e dati veri (OGLE, KMTNet, Exoplanet Archive)")
    p = Programma(autotest=True, scala=scala)
    import finestra_comune as fc
    r = p.f.radice
    r.deiconify()

    def attendi(condizione, secondi, nome):
        fine = time.time() + secondi
        while time.time() < fine:
            r.update()
            if condizione():
                return True
            time.sleep(0.03)
        print(f"  NO   tempo scaduto: {nome}")
        return False

    def pronto():
        return p.attuale() is not None and not (p.calcolo is not None and p.calcolo.attivo) and not p.pendente

    def apri(survey, anno, numero, unisci=False, secondi=180):
        p.s_unisci.set(unisci)
        p.imp.imposta("unisci", unisci)
        p.t_survey.set("OGLE" if survey == "OGLE" else "KMTNet")
        p.t_anno.set(str(anno))
        p._cambio_anno()
        if not attendi(lambda: p.eventi and p.eventi[0]["anno"] == anno and p.eventi[0]["survey"] == survey
                       and not p.carico.attivo, secondi, f"elenco {survey} {anno}"):
            return None
        e = next((x for x in p.eventi if x["numero"] == numero), None)
        if e is None:
            print(f"  NO   evento {numero} non trovato in {survey} {anno}")
            return None
        p.seleziona(e)
        if not attendi(lambda: pronto() and p.ev is e, secondi, f"adattamento di {e['nome']}"):
            return None
        fc.aspetta(r, 0.5)
        return p.attuale()

    if not attendi(lambda: bool(p.eventi) or p.errori, 240, "primo elenco"):
        esiti.append(("primo elenco", False, "; ".join(p.errori)))
    else:
        esiti.append(("elenco dell'anno in corso", len(p.eventi) > 100, f"{p.t_survey.get()} {p.anno()}: {len(p.eventi)} eventi"))
        esiti.append(("pianeti pubblicati (Exoplanet Archive)", len(p.pianeti) > 100, f"{len(p.pianeti)} eventi con pianeti"))
        # OGLE-2005-BLG-390: la super-Terra fredda (Beaulieu et al. 2006: tE = 11,03 d, u0 = 0,359)
        v = apri("OGLE", 2005, 390)
        if v:
            ris, massa, _, _ = v
            esiti.append(("OGLE-2005-BLG-390: tE e u0 come pubblicati", 9.9 < ris["tE"] < 12.5 and 0.30 < ris["u0"] < 0.39,
                          f"tE = {ris['tE']:.2f} ± {ris['e_tE']:.2f} d (Beaulieu 11,03; EWS 11,73), u0 = {ris['u0']:.3f}"))
            esiti.append(("OGLE-2005-BLG-390: pianeta riconosciuto", bool(mm.pianeti_di(p.ev, p.pianeti)),
                          ", ".join(x["nome"] for x in mm.pianeti_di(p.ev, p.pianeti))))
            esiti.append(("OGLE-2005-BLG-390: massa della stella (Beaulieu 0,22 M☉)",
                          massa is not None and massa["M"][0] < 0.22 < massa["M"][2],
                          f"M = {massa['M'][1]:.2f} ({massa['M'][0]:.2f}–{massa['M'][2]:.2f}) M☉, D_L = {massa['DL'][1]:.1f} kpc"
                          if massa else "manca"))
            p.t_filtro.set(FILTRI[1])
            p._cambio("filtro", FILTRI[1], rifiltra=True)
            fc.aspetta(r, 0.3)
            esiti.append(("filtro «Pianeti pubblicati» (2005)", 2 <= len(p.visibili) <= 15, f"{len(p.visibili)} eventi"))
            p.t_filtro.set(FILTRI[0])
            p._cambio("filtro", FILTRI[0], rifiltra=True)
            for vista in VISTE:
                p.t_vista.set(vista)
                p._cambio("vista", vista)
                fc.aspetta(r, 0.2)
            p.t_vista.set(BASE["vista"])
            p._cambio("vista", BASE["vista"])
            p.salva_scheda()
            attendi(lambda: p.lavoro_scheda is not None and not p.lavoro_scheda.attivo, 90, "scheda PDF")
            pdf = list(p.cartella.glob("*.pdf")) if p.cartella else []
            esiti.append(("scheda PDF + PNG + CSV", bool(pdf) and pdf[0].stat().st_size > 20000 and
                          bool(list(p.cartella.glob("*_fit.csv"))), f"{pdf[0].name} {pdf[0].stat().st_size // 1024} kB" if pdf else "manca"))
        else:
            esiti.append(("OGLE-2005-BLG-390", False, "; ".join(p.errori)[-300:]))
        # KMT-2025-BLG-0001 (= OGLE-2025-BLG-0100), solo KMTNet e poi unito
        v = apri("KMT", 2025, 1)
        if v:
            ris = v[0]
            esiti.append(("KMT-2025-BLG-0001 (6 telescopi KMTNet)", 7.5 < ris["tE"] < 13 and len(ris["insiemi"]) >= 4,
                          f"tE = {ris['tE']:.2f} d (KMTNet 9,99), u0 = {ris['u0']:.3f} (0,839), {len(ris['insiemi'])} insiemi"))
        else:
            esiti.append(("KMT-2025-BLG-0001", False, "; ".join(p.errori)[-300:]))
        v = apri("KMT", 2025, 1, unisci=True)
        if v:
            ris, _, _, altro = v
            esiti.append(("KMTNet + OGLE uniti (OGLE-2025-BLG-0100)", altro is not None and
                          any(d["survey"] == "OGLE" for d in ris["insiemi"]) and 7.5 < ris["tE"] < 13,
                          f"{altro['nome'] if altro else 'manca'}: tE = {ris['tE']:.2f} d, {len(ris['insiemi'])} insiemi"))
        else:
            esiti.append(("KMTNet + OGLE uniti", False, "; ".join(p.errori)[-300:]))
        # anno in corso: elenco «In corso» e CSV
        v = apri("OGLE", mm.anno_in_corso(), 1)
        esiti.append(("tabella «In corso»", len(p.tab_corso.righe()) > 5, f"{len(p.tab_corso.righe())} righe"))
        p.salva_elenco()
        attendi(lambda: p.lavoro_elenco is not None and not p.lavoro_elenco.attivo, 30, "elenco CSV")
        csv = list(p.cartella.glob("*_events.csv")) if p.cartella else []
        esiti.append(("elenco CSV", bool(csv) and csv[0].stat().st_size > 10000, csv[0].name if csv else "manca"))
        p.s_unisci.set(False)
        p.imp.imposta("unisci", False)
        print("--- 3. Controllo della finestra (libreria comune)")
        p.schede.select(p.schede.tabs()[0])
        # autotest del 6/12: al 100 % «al centro c'è niente» per tutti i comandi = un'altra finestra sopra:
        # durante il controllo la finestra resta in primo piano
        try:
            r.attributes("-topmost", True)
        except Exception:  # noqa: BLE001
            pass
        r.lift()
        r.focus_force()
        fc.aspetta(r, 0.8)
        controlli, problemi = fc.controlla_finestra(p.f)
        try:
            r.attributes("-topmost", False)
        except Exception:  # noqa: BLE001
            pass
        esiti.append(("finestra", not problemi, f"{controlli} controlli, {len(problemi)} problemi"))
    esiti.append(("nessun errore nella finestra", not p.errori, "; ".join(p.errori)[:300]))
    print("--- RIASSUNTO")
    for nome, ok, nota in esiti:
        print(f"  {'OK  ' if ok else 'NO  '} {nome}" + (f"  – {nota}" if nota else ""))
    tutti_ok = all(e[1] for e in esiti)
    print(f"{sum(e[1] for e in esiti)}/{len(esiti)} – " + ("AUTOTEST SUPERATO" if tutti_ok else "AUTOTEST NON SUPERATO"))
    try:
        p.f.chiudi()
    except Exception:  # noqa: BLE001
        pass
    return 0 if tutti_ok else 1


def main():
    ap = argparse.ArgumentParser(description=f"{NOME} {VERSIONE} – © 2026 Edoardo Battistel")
    ap.add_argument("--autotest", action="store_true")
    ap.add_argument("--scala", type=int, choices=(100, 125, 150, 175, 200))
    ap.add_argument("--evento", help="es. OGLE-2005-BLG-390 o KMT-2025-BLG-0001: scheda senza finestra")
    ap.add_argument("--unisci", action="store_true", help="con --evento: unisce i dati dell'altra survey")
    ap.add_argument("--elenco", choices=("OGLE", "KMT"), help="elenco degli eventi in CSV senza finestra")
    ap.add_argument("--anno", type=int)
    ap.add_argument("--cartella")
    args = ap.parse_args()
    scala = args.scala / 100 if args.scala else None
    if args.autotest:
        try:
            return autotest(scala)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            print("AUTOTEST NON SUPERATO (eccezione)")
            return 1
    if args.evento or args.elenco:
        import matplotlib
        matplotlib.use("Agg")
        return senza_finestra(args)
    Programma(scala=scala).avvia()
    return 0


if __name__ == "__main__":
    sys.exit(main())
