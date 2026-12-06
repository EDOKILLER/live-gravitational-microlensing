#!/usr/bin/env bash
# =============================================================================
# Lenti gravitazionali in diretta 1.0 – crea l'eseguibile per Ubuntu, lo prova e lo installa (menu + Scrivania)
# © 2026 Edoardo Battistel
#
# Uso:  cd ~/Claude/Astropy/programma_microlensing/versione_1.0
#       bash crea_eseguibile_ubuntu.sh 2>&1 | tee ~/Claude/Astropy/microlensing_compila.txt
# Usa il venv ~/Claude/Astropy/venv_compila (PyInstaller), che vede numpy, scipy,
# matplotlib e Pillow di sistema. Astropy non serve. L'autotest usa la rete (OGLE, KMTNet,
# Exoplanet Archive): la prima volta 2–4 minuti, poi i dati restano nella cache.
# =============================================================================
set -e
cd "$(dirname "$(readlink -f "$0")")"
PY="$HOME/Claude/Astropy/venv_compila/bin/python"

for f in microlensing.py motore_microlensing.py finestra_comune.py lenti_gravitazionali.png; do
    [ -f "$f" ] || { echo "ERRORE: manca $f in questa cartella ($(pwd))."; exit 1; }
done
[ -x "$PY" ] || { echo "ERRORE: non trovo $PY"; exit 1; }
grep -q 'VERSIONE_FINESTRA = "1.1"' finestra_comune.py || { echo "ERRORE: finestra_comune.py non è la 1.1"; exit 1; }

echo "=== 1/4  Autotest dallo script (apre la finestra; con la rete 2–4 minuti) ==="
if ! "$PY" microlensing.py --autotest; then
    echo "L'autotest dello script è FALLITO: mandami il testo qui sopra."
    exit 1
fi

META=""
for m in numpy scipy pillow matplotlib packaging; do
    if "$PY" -c "import importlib.metadata as im, sys; im.version(sys.argv[1])" "$m" 2>/dev/null; then
        META="$META --copy-metadata $m"
    fi
done

echo "=== 2/4  Creazione dell'eseguibile (qualche minuto) ==="
"$PY" -m PyInstaller --noconfirm --clean --onefile --windowed \
    --name LentiGravitazionali \
    --add-data "lenti_gravitazionali.png:." \
    $META \
    --hidden-import motore_microlensing \
    --hidden-import finestra_comune \
    --hidden-import matplotlib.backends.backend_tkagg \
    --hidden-import matplotlib.backends.backend_pdf \
    --hidden-import matplotlib.backends.backend_agg \
    --hidden-import PIL._tkinter_finder \
    --hidden-import scipy.optimize \
    --exclude-module astropy --exclude-module sklearn --exclude-module IPython --exclude-module pandas \
    --exclude-module healpy --exclude-module h5py --exclude-module lal \
    microlensing.py

echo "=== 3/4  Verifica dell'eseguibile (autotest) ==="
if ! ./dist/LentiGravitazionali --autotest > autotest.txt 2>&1; then
    cat autotest.txt
    echo
    echo "L'autotest dell'eseguibile è FALLITO: i dettagli sono in $(pwd)/autotest.txt"
    echo "L'eseguibile non è stato installato."
    rm -rf build LentiGravitazionali.spec
    exit 1
fi
cat autotest.txt

echo "=== 4/4  Installazione nella home e icona nel menu ==="
DEST="$HOME/.local/bin"
ICONE="$HOME/.local/share/icons/hicolor/512x512/apps"
mkdir -p "$DEST" "$HOME/.local/share/applications" "$ICONE"
cp lenti_gravitazionali.png "$ICONE/lenti_gravitazionali.png"
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
cp dist/LentiGravitazionali "$DEST/LentiGravitazionali"
chmod +x "$DEST/LentiGravitazionali"

# tk.Tk(className="LentiGravitazionali") -> classe della finestra "Lentigravitazionali" (solo l'iniziale maiuscola)
SCRIVANIA="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Scrivania")"
cat > "$HOME/.local/share/applications/lenti_gravitazionali.desktop" <<FINE
[Desktop Entry]
Type=Application
Name=Lenti gravitazionali in diretta
Comment=Microlensing verso il centro della Galassia: OGLE e KMTNet, modello di Paczyński, pianeti e massa della lente – © 2026 Edoardo Battistel
Exec=$DEST/LentiGravitazionali
Icon=$ICONE/lenti_gravitazionali.png
StartupWMClass=Lentigravitazionali
Terminal=false
Categories=Science;Astronomy;Education;
FINE
chmod +x "$HOME/.local/share/applications/lenti_gravitazionali.desktop"
update-desktop-database -q "$HOME/.local/share/applications" 2>/dev/null || true
if [ -d "$SCRIVANIA" ]; then
    cp "$HOME/.local/share/applications/lenti_gravitazionali.desktop" "$SCRIVANIA/"
    chmod +x "$SCRIVANIA/lenti_gravitazionali.desktop"
    gio set "$SCRIVANIA/lenti_gravitazionali.desktop" metadata::trusted true 2>/dev/null || true
fi

rm -rf build LentiGravitazionali.spec
echo
echo "FATTO."
echo "  Eseguibile:  $DEST/LentiGravitazionali   (copia anche in $(pwd)/dist/)"
echo "  Avvio:       'Lenti gravitazionali in diretta' nel menu o doppio clic sull'icona sulla Scrivania"
echo "               (la prima volta: tasto destro -> 'Consenti avvio')."
echo "  Controllo dell'icona nella barra: xwininfo -root -tree | grep -i lentigravitazionali"
