#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Icona di Lenti gravitazionali in diretta: una stella-lente dorata al centro con l'anello di Einstein
azzurro e due archi luminosi (le due immagini della sorgente), sotto una curva di luce dorata a campana
con un piccolo picco in più (il pianeta). Fondo blu notte stellato con un alone viola.
© 2026 Edoardo Battistel"""
import math
import random
from PIL import Image, ImageDraw, ImageFilter

LATO = 512
S = 4


def crea(png="lenti_gravitazionali.png", ico="lenti_gravitazionali.ico"):
    L = LATO * S
    fondo = Image.new("RGBA", (L, L))
    d = ImageDraw.Draw(fondo)
    for y in range(L):
        u = y / L
        d.line([(0, y), (L, y)], fill=(int(12 + 10 * u), int(16 + 4 * u), int(52 - 18 * u), 255))
    maschera = Image.new("L", (L, L), 0)
    ImageDraw.Draw(maschera).rounded_rectangle([0, 0, L - 1, L - 1], radius=int(0.18 * L), fill=255)
    img = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    img.paste(fondo, (0, 0), maschera)
    vuoto = Image.new("RGBA", (L, L), (0, 0, 0, 0))

    # stelline
    d = ImageDraw.Draw(img)
    rnd = random.Random(2005390)
    for _ in range(170):
        x, y = rnd.uniform(0.05, 0.95) * L, rnd.uniform(0.05, 0.95) * L
        r = rnd.choice((1, 1, 1, 2, 2, 3)) * S * 0.6
        a = rnd.randint(90, 230)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, a))

    cx, cy = 0.5 * L, 0.40 * L
    R = 0.215 * L
    # alone viola attorno all'anello
    alone = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    da = ImageDraw.Draw(alone)
    for k in range(30, 0, -1):
        r = R * (0.9 + 0.9 * k / 30)
        da.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(150, 95, 235, 8))
    alone = alone.filter(ImageFilter.GaussianBlur(S * 10))
    img = Image.alpha_composite(img, Image.composite(alone, vuoto, maschera))

    # anello di Einstein sottile + due archi brillanti (le due immagini della sorgente)
    luce = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    dl = ImageDraw.Draw(luce)
    dl.ellipse([cx - R, cy - R, cx + R, cy + R], outline=(120, 190, 255, 150), width=int(S * 3))
    for centro, ampiezza, spessore, raggio in ((205, 70, 15, R * 1.06), (25, 34, 9, R * 0.93)):
        dl.arc([cx - raggio, cy - raggio, cx + raggio, cy + raggio], centro - ampiezza / 2, centro + ampiezza / 2,
               fill=(190, 230, 255, 255), width=int(S * spessore))
    bagliore = luce.filter(ImageFilter.GaussianBlur(S * 6))
    img = Image.alpha_composite(img, Image.composite(bagliore, vuoto, maschera))
    img = Image.alpha_composite(img, Image.composite(luce, vuoto, maschera))

    # stella-lente dorata con raggi corti
    stella = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    ds = ImageDraw.Draw(stella)
    for k in range(24, 0, -1):
        r = 0.075 * L * k / 24
        c = int(255 * (1 - k / 24) ** 0.5)
        ds.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 200 + c // 5, 90 + c // 2, int(60 + 195 * (1 - k / 24))))
    for ang in range(0, 360, 45):
        a = math.radians(ang)
        lun = 0.10 * L if ang % 90 == 0 else 0.06 * L
        ds.line([(cx + 0.03 * L * math.cos(a), cy + 0.03 * L * math.sin(a)),
                 (cx + lun * math.cos(a), cy + lun * math.sin(a))], fill=(255, 225, 150, 200), width=int(S * 3))
    stella = stella.filter(ImageFilter.GaussianBlur(S * 1.2))
    img = Image.alpha_composite(img, Image.composite(stella, vuoto, maschera))

    # curva di luce di Paczyński con il picco del pianeta
    curva = Image.new("RGBA", (L, L), (0, 0, 0, 0))
    dc = ImageDraw.Draw(curva)
    x0, x1 = 0.10 * L, 0.90 * L
    base, alto = 0.88 * L, 0.66 * L
    dc.line([(x0, base + 0.035 * L), (x1, base + 0.035 * L)], fill=(160, 170, 210, 120), width=int(S * 2))
    punti = []
    for i in range(400):
        t = -3 + 6 * i / 399
        u = math.sqrt(0.35 ** 2 + t * t)
        A = (u * u + 2) / (u * math.sqrt(u * u + 4))
        A += 0.55 * math.exp(-0.5 * ((t - 1.15) / 0.06) ** 2)          # il pianeta
        y = base - (A - 1) / (3.6 - 1) * (base - alto)
        punti.append((x0 + (x1 - x0) * i / 399, y))
    dc.line(punti, fill=(255, 196, 60, 255), width=int(S * 6), joint="curve")
    bag = curva.filter(ImageFilter.GaussianBlur(S * 5))
    img = Image.alpha_composite(img, Image.composite(bag, vuoto, maschera))
    img = Image.alpha_composite(img, Image.composite(curva, vuoto, maschera))
    # punti misurati sulla curva
    d = ImageDraw.Draw(img)
    for i in range(0, 400, 22):
        x, y = punti[i]
        r = S * 4.5
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 245, 220, 255))

    finale = img.resize((LATO, LATO), Image.LANCZOS)
    finale.save(png)
    finale.save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return png


if __name__ == "__main__":
    print(crea())
