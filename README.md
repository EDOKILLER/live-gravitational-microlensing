# Live Gravitational Microlensing (Lenti gravitazionali in diretta)

<img src="lenti_gravitazionali.png" alt="icon" width="128" align="right">

**Microlensing events toward the centre of the Milky Way, fitted on your own computer.**

When a star (the *lens*) passes almost in front of a more distant star (the *source*), its gravity bends and
magnifies the source's light for days or weeks. The brightening is symmetric and the same in every colour.
Surveys toward the Galactic bulge find thousands of these events every year and publish their light curves.
If the lens has a planet, a short extra spike can appear: microlensing is one of the ways to find cold planets
far from their star, and planets with no star at all.

This program downloads the public events, fits them and tells you what the lens probably is.

## What it does
- **Event lists** from the [OGLE Early Warning System](https://ogle.astrouw.edu.pl/ogle4/ews/ews.html)
  (OGLE-III 2002–2009, OGLE-IV 2011–2019 and 2022–today) and from
  [KMTNet](https://kmtnet.kasi.re.kr/ulens/) (2016–today), with their I-band light curves.
- **Point-source point-lens (Paczyński) fit**: t0, u0, Einstein time tE, plus source and blend flux for each
  telescope; errors rescaled per data set (robust), isolated outliers removed; warnings when the fit is at the
  edge of the allowed range or when the peak was not observed.
- **OGLE + KMTNet together**: the same event seen by both surveys can be fitted jointly (up to 7 telescopes).
- **Anomaly search**: runs of consecutive points on the same side of the model near the peak (possible planets
  or binary lenses), shown in purple.
- **Probable lens mass and distance** from tE alone, with a simple Galactic model (exponential disk + Dwek bar,
  Kroupa mass function with white dwarfs, neutron stars and black holes, simple kinematics; Monte Carlo):
  probabilities, not a measurement – without parallax the mass cannot be measured.
- **Published planets** from the NASA Exoplanet Archive are recognised (also through the related-event names
  given by KMTNet).
- **Sky map** of the events in Galactic coordinates and distribution of tE; **"In progress"** tab with the events
  closest to today (from November to February the bulge is behind the Sun and the program says so).
- **Outputs in English**: PDF + PNG event sheet, fit CSV, event-list CSV.
- Window in Italian, text size 100–200 %, built with the shared window library `finestra_comune.py` 1.1.

## Test results (6 December 2026)
| Event | This program | Published |
|---|---|---|
| OGLE-2005-BLG-390 (cold super-Earth) | tE = 11.34 ± 0.32 d, u0 = 0.342; lens 0.25 M☉ (0.09–0.55) at 7.5 kpc | Beaulieu et al. 2006: tE 11.03 d, u0 0.359, host 0.22 M☉ at 6.6 kpc |
| OGLE-2026-BLG-0001 | tE = 42.25 ± 0.80 d | OGLE EWS 42.9 d |
| OGLE-2025-BLG-0001 | tE = 28.88 ± 1.01 d | OGLE EWS 28.56 d |
| KMT-2025-BLG-0001 (+ OGLE-2025-BLG-0100) | tE = 10.72 ± 0.21 d, 7 telescopes | KMTNet 9.99 d |
| KMT-2024-BLG-0001 | flagged anomaly (asymmetric rise) | – |

OGLE alone has no points during the planetary anomaly of OGLE-2005-BLG-390 (10 August 2005): the planet was
seen by the PLANET and RoboNet networks, which are not used here.

## Running it
```
python3 microlensing.py                               # window
python3 microlensing.py --autotest                    # tests (calculations, real events, window at 100/150/200 %)
python3 microlensing.py --evento OGLE-2005-BLG-390    # PDF + PNG + CSV sheet without window (--unisci: join surveys)
python3 microlensing.py --elenco KMT --anno 2025      # event list as CSV
bash crea_eseguibile_ubuntu.sh                        # build with PyInstaller and install in the Ubuntu menu
```
Requirements: Python 3, numpy, scipy, matplotlib, Pillow, tkinter (see `requirements.txt`). Data are cached in
`~/Scrivania/Astronomia/Microlensing/cache/` (past years forever, current year refreshed every 6 hours).
Every request is IPv4-only and has a timeout.

## Files
- `microlensing.py` – window, command line and self-test
- `motore_microlensing.py` – data access, Paczyński fit, anomalies, lens mass, plots, PDF and CSV
- `finestra_comune.py` – shared Tk window library (version 1.1)
- `crea_icona.py` – draws the icon; `crea_eseguibile_ubuntu.sh` – build and install; `LEGGIMI.txt` – Italian notes

## Data, credits and data policy
- **OGLE**: Udalski 2003, AcA 53, 291 (EWS); Udalski, Szymański & Szymański 2015, AcA 65, 1 (OGLE-IV).
- **KMTNet**: Kim et al. 2016, JKAS 49, 37. *This research has made use of publicly available data
  (https://kmtnet.kasi.re.kr/ulens/) from the KMTNet system operated by the Korea Astronomy and Space Science
  Institute (KASI) at three host sites of CTIO in Chile, SAAO in South Africa, and SSO in Australia. Data transfer
  from the host site to KASI was supported by the Korea Research Environment Open NETwork (KREONET).*
  **KMTNet data are proprietary until 1 July of the year after discovery**: they may be looked at, but results
  based on them must not be published before that date. The program says so on every sheet. No KMTNet data are
  stored in this repository.
- **NASA Exoplanet Archive** (planet list).
- Models: Paczyński 1986, ApJ 304, 1; Dwek et al. 1995, ApJ 445, 716; Kroupa 2001, MNRAS 322, 231;
  Gould 2000, ApJ 535, 928; Han & Gould 1995, ApJ 447, 53.

MOA/PRIME alerts are not used (their server was not reachable when this version was written).
This project is independent and not endorsed by any of these institutions.

## Version
1.0 (2026-12-06). Status: stable for single-lens fits. Ideas for 1.1: annual parallax, finite source,
binary-lens model for anomalies, KMTNet DIA light curves, alerts for high-magnification events.

## License
Code: [BSD 3-Clause](LICENSE) © 2026 Edoardo Battistel. If you use it in research, see
[`CITATION.cff`](CITATION.cff).

---
Part of a series of astronomy programs by Edoardo Battistel – see also
[Galaxy Rotation Curves](https://github.com/EDOKILLER/galaxy-rotation-curves) and the other repositories on
[this profile](https://github.com/EDOKILLER?tab=repositories).
