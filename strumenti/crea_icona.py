"""Crea l'icona dell'app (app.png e app.ico) nei colori del tema B. Si esegue una volta sola."""

from pathlib import Path

from PIL import Image, ImageDraw

LATO = 1024
SFONDO = (17, 24, 39, 255)        # #111827
BORDO = (51, 65, 85, 255)         # #334155
LINEA = (96, 165, 250, 255)       # #60A5FA
VERDE = (74, 222, 128, 255)       # #4ADE80


def disegna() -> Image.Image:
    img = Image.new("RGBA", (LATO, LATO), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 56
    d.rounded_rectangle([m, m, LATO - m, LATO - m], radius=200, fill=SFONDO, outline=BORDO, width=24)
    for y in (380, 560, 740):
        d.line([(200, y), (824, y)], fill=(51, 65, 85, 255), width=10)
    punti = [(210, 760), (380, 600), (520, 660), (690, 430), (810, 300)]
    d.line(punti, fill=LINEA, width=70, joint="curve")
    for x, y in punti:
        d.ellipse([x - 35, y - 35, x + 35, y + 35], fill=LINEA)
    d.ellipse([810 - 70, 300 - 70, 810 + 70, 300 + 70], fill=VERDE)
    return img


def main() -> None:
    cartella = Path(__file__).resolve().parent.parent / "localfinance" / "risorse"
    img = disegna()
    img.resize((256, 256), Image.LANCZOS).save(cartella / "app.png")
    img.save(cartella / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icona creata in", cartella)


if __name__ == "__main__":
    main()
