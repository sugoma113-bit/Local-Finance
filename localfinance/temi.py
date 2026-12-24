"""Temi scuri dell'app: B «Blu notte e azzurro» (predefinito), A «Antracite e verde acqua» e
P «Personalizzato» (colore principale e sfondo scelti dall'utente).

I colori con significato (verde, rosso, giallo) sono gli stessi in tutti i temi; con l'opzione
per daltonici diventano azzurro, arancio e giallo chiaro (tavolozza Okabe-Ito).
"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Tema:
    chiave: str
    nome: str
    sfondo: str          # area dei contenuti
    superficie: str      # riquadri, barra superiore, menu completo
    superficie_alta: str  # elementi in rilievo, campo al passaggio del cursore
    striscia: str        # striscia di icone
    bordo: str
    testo: str
    testo_secondario: str
    principale: str      # colore del tema: pulsanti, selezione, grafici
    su_principale: str   # testo sopra il colore principale
    verde: str = "#4ADE80"
    rosso: str = "#F87171"
    giallo: str = "#FBBF24"


TEMI: dict[str, Tema] = {
    "B": Tema(
        chiave="B",
        nome="Blu notte e azzurro",
        sfondo="#111827",
        superficie="#1F2937",
        superficie_alta="#2B3748",
        striscia="#0B1220",
        bordo="#334155",
        testo="#E5E7EB",
        testo_secondario="#94A3B8",
        principale="#60A5FA",
        su_principale="#0B1220",
    ),
    "A": Tema(
        chiave="A",
        nome="Antracite e verde acqua",
        sfondo="#1E2124",
        superficie="#2A2E33",
        superficie_alta="#353A40",
        striscia="#16181B",
        bordo="#3F454C",
        testo="#E8EAED",
        testo_secondario="#9AA3AB",
        principale="#2DD4BF",
        su_principale="#0F1A19",
    ),
}
TEMA_PREDEFINITO = "B"
CHIAVE_PERSONALIZZATO = "P"
CHIAVI_TEMA = ("B", "A", CHIAVE_PERSONALIZZATO)


def tema(chiave: str | None) -> Tema:
    """Il tema richiesto; il predefinito se la chiave non è valida (il personalizzato si costruisce
    con tema_personalizzato)."""
    return TEMI.get(chiave or "", TEMI[TEMA_PREDEFINITO])


# ------------------------------------------------------------ tema personalizzato

@dataclass(frozen=True)
class Sfondo:
    chiave: str
    nome: str
    sfondo: str
    superficie: str
    superficie_alta: str
    striscia: str
    bordo: str
    testo: str
    testo_secondario: str


SFONDI: dict[str, Sfondo] = {
    "blu_notte": Sfondo("blu_notte", "Blu notte", "#111827", "#1F2937", "#2B3748", "#0B1220", "#334155",
                        "#E5E7EB", "#94A3B8"),
    "antracite": Sfondo("antracite", "Antracite", "#1E2124", "#2A2E33", "#353A40", "#16181B", "#3F454C",
                        "#E8EAED", "#9AA3AB"),
    "nero": Sfondo("nero", "Nero", "#0A0A0A", "#161616", "#222222", "#000000", "#2E2E2E", "#EDEDED", "#A3A3A3"),
    "grigio_caldo": Sfondo("grigio_caldo", "Grigio caldo", "#1C1917", "#292524", "#36302D", "#141110", "#44403C",
                           "#F5F5F4", "#A8A29E"),
}
SFONDO_PREDEFINITO = "blu_notte"

COLORI_PRINCIPALI: tuple[tuple[str, str], ...] = (
    ("Azzurro", "#60A5FA"),
    ("Verde acqua", "#2DD4BF"),
    ("Viola", "#A78BFA"),
    ("Indaco", "#818CF8"),
    ("Rosa", "#F472B6"),
    ("Arancio", "#FB923C"),
    ("Oro", "#EAB308"),
    ("Lime", "#A3E635"),
)
COLORE_PREDEFINITO = "#60A5FA"

DALTONICI = {"verde": "#56B4E9", "rosso": "#E69F00", "giallo": "#F0E442"}
SCALE_TESTO = {"piccolo": 0.9, "normale": 1.0, "grande": 1.2}
TESTO_PREDEFINITO = "normale"


def valido(colore) -> bool:
    c = str(colore or "")
    return len(c) == 7 and c.startswith("#") and all(x in "0123456789abcdefABCDEF" for x in c[1:])


def _rgb(colore: str) -> tuple[int, int, int]:
    c = colore.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def luminanza(colore: str) -> float:
    """Luminanza relativa secondo WCAG 2."""
    def canale(v: int) -> float:
        x = v / 255
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(colore)
    return 0.2126 * canale(r) + 0.7152 * canale(g) + 0.0722 * canale(b)


def contrasto(a: str, b: str) -> float:
    """Rapporto di contrasto WCAG (1 = nessuno, 21 = massimo)."""
    la, lb = sorted((luminanza(a), luminanza(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def testo_sopra(colore: str) -> str:
    """Il colore del testo più leggibile sopra «colore» (quasi nero o quasi bianco)."""
    scuro, chiaro = "#0B0F14", "#F8FAFC"
    return scuro if contrasto(colore, scuro) >= contrasto(colore, chiaro) else chiaro


def _mescola(a: str, b: str, quota: float) -> str:
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#{:02X}{:02X}{:02X}".format(round(ra + (rb - ra) * quota), round(ga + (gb - ga) * quota),
                                         round(ba + (bb - ba) * quota))


CONTRASTO_MINIMO = 3.0  # WCAG per elementi grafici e testo grande


def correggi_leggibilita(colore: str, sfondo: str) -> str:
    """Schiarisce (o scurisce) il colore finché si legge bene sullo sfondo."""
    verso = "#FFFFFF" if luminanza(sfondo) < 0.5 else "#000000"
    for i in range(0, 21):
        c = _mescola(colore, verso, i * 0.05)
        if contrasto(c, sfondo) >= CONTRASTO_MINIMO + 0.3:
            return c
    return _mescola(colore, verso, 1.0)


def simile_a_significato(colore: str, daltonici: bool = False) -> str | None:
    """Nome del colore con significato a cui «colore» somiglia troppo (può confondere), oppure None."""
    riferimenti = DALTONICI if daltonici else {"verde": "#4ADE80", "rosso": "#F87171", "giallo": "#FBBF24"}
    r, g, b = _rgb(colore)
    for nome, rif in riferimenti.items():
        r2, g2, b2 = _rgb(rif)
        if ((r - r2) ** 2 + (g - g2) ** 2 + (b - b2) ** 2) ** 0.5 < 70:
            return nome
    return None


def valuta_leggibilita(colore: str, sfondo_chiave: str) -> tuple[bool, float]:
    f = SFONDI.get(sfondo_chiave, SFONDI[SFONDO_PREDEFINITO])
    rapporto = min(contrasto(colore, f.sfondo), contrasto(colore, f.superficie))
    return rapporto >= CONTRASTO_MINIMO, rapporto


def tema_personalizzato(colore: str | None, sfondo_chiave: str | None) -> Tema:
    colore = colore if valido(colore) else COLORE_PREDEFINITO
    f = SFONDI.get(sfondo_chiave or "", SFONDI[SFONDO_PREDEFINITO])
    return Tema(
        chiave=CHIAVE_PERSONALIZZATO, nome="Personalizzato",
        sfondo=f.sfondo, superficie=f.superficie, superficie_alta=f.superficie_alta, striscia=f.striscia,
        bordo=f.bordo, testo=f.testo, testo_secondario=f.testo_secondario,
        principale=colore.upper(), su_principale=testo_sopra(colore),
    )


def con_daltonici(t: Tema) -> Tema:
    return replace(t, verde=DALTONICI["verde"], rosso=DALTONICI["rosso"], giallo=DALTONICI["giallo"])


def con_trasparenza(colore: str, alfa: float) -> str:
    """Colore esadecimale #RRGGBB come rgba() di Qt con l'opacità indicata (0–1)."""
    c = colore.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return f"rgba({r}, {g}, {b}, {int(round(alfa * 255))})"


def foglio_di_stile(t: Tema, scala: float = 1.0, freccia_su: str = "", freccia_giu: str = "") -> str:
    """Foglio di stile Qt (QSS) dell'intera app per il tema indicato; «scala» ingrandisce i testi.
    «freccia_su» e «freccia_giu» sono file di icone per i campi numerici e le tendine."""
    selezione = con_trasparenza(t.principale, 0.18)
    passaggio = con_trasparenza(t.testo, 0.07)
    frecce = ""
    if freccia_su and freccia_giu:
        frecce = f"""
QAbstractSpinBox {{ padding-right: 22px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ subcontrol-origin: border; width: 20px; border: none; border-left: 1px solid {t.bordo}; background: {t.superficie_alta}; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 6px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 6px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {selezione}; }}
QAbstractSpinBox::up-arrow {{ image: url("{freccia_su}"); width: 12px; height: 12px; }}
QAbstractSpinBox::down-arrow {{ image: url("{freccia_giu}"); width: 12px; height: 12px; }}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{freccia_giu}"); width: 12px; height: 12px; }}
"""

    def pt(valore: float) -> str:
        return f"{valore * scala:.1f}pt"

    return f"""
* {{ outline: 0; }}
QWidget {{ color: {t.testo}; background: transparent; }}
QMainWindow, #centrale, #contenuti, QStackedWidget > QWidget {{ background: {t.sfondo}; }}
QToolTip {{ background: {t.superficie_alta}; color: {t.testo}; border: 1px solid {t.bordo}; padding: 4px 8px; border-radius: 6px; }}

#barraLaterale {{ background: {t.striscia}; border-right: 1px solid {t.bordo}; }}
#barraLaterale QToolButton#voceBarra {{ border: none; border-radius: 8px; padding: 0 9px; text-align: left; font-size: {pt(10.5)}; }}
#barraLaterale QToolButton#voceBarra:hover {{ background: {passaggio}; }}
#barraLaterale QToolButton#voceBarra:checked {{ background: {selezione}; color: {t.testo}; }}
#separatoreStriscia {{ background: {t.bordo}; max-height: 1px; min-height: 1px; margin: 4px 10px; }}
#barraLaterale QToolButton#puntina {{ border: none; border-radius: 6px; padding: 4px; }}
#barraLaterale QToolButton#puntina:hover {{ background: {passaggio}; }}
#barraLaterale QToolButton#puntina:checked {{ background: {selezione}; }}
#titoloMenu {{ font-size: {pt(11)}; font-weight: 600; }}
#maniglia {{ background: transparent; }}
#maniglia:hover {{ background: {con_trasparenza(t.principale, 0.45)}; }}

#barraSuperiore {{ background: {t.superficie}; border-bottom: 1px solid {t.bordo}; }}
#titoloSezione {{ font-size: {pt(14)}; font-weight: 600; }}
#statoConnessione, #dataDati {{ color: {t.testo_secondario}; font-size: {pt(9.5)}; }}

QPushButton {{ background: {t.superficie_alta}; border: 1px solid {t.bordo}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {t.principale}; }}
QPushButton:pressed {{ background: {selezione}; }}
QPushButton#principale {{ background: {t.principale}; color: {t.su_principale}; border: 1px solid {t.principale}; font-weight: 600; }}
QPushButton#principale:hover {{ background: {con_trasparenza(t.principale, 0.85)}; }}
QPushButton#principale:disabled {{ background: {t.superficie}; color: {t.testo_secondario}; border: 1px solid {t.bordo}; }}
QToolButton#pulsanteAiuto {{ padding: 0px; border: none; border-radius: 15px; background: transparent; }}
QToolButton#pulsanteAiuto:hover {{ background: {passaggio}; }}

#riquadro {{ background: {t.superficie}; border: 1px solid {t.bordo}; border-radius: 12px; }}
#titoloRiquadro {{ font-size: {pt(11.5)}; font-weight: 600; }}
#titoloPagina {{ font-size: {pt(18)}; font-weight: 600; }}
#testoSecondario {{ color: {t.testo_secondario}; }}
#etichettaTappa {{ background: {selezione}; color: {t.principale}; border-radius: 10px; padding: 3px 12px; font-weight: 600; }}

QRadioButton, QCheckBox {{ spacing: 8px; padding: 4px 0; }}
QRadioButton::indicator, QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {t.testo_secondario}; background: {t.sfondo}; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator:checked, QCheckBox::indicator:checked {{ background: {t.principale}; border-color: {t.principale}; }}

QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.bordo}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t.testo_secondario}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}

#avviso {{ background: {t.superficie_alta}; color: {t.testo}; border: 1px solid {t.bordo}; border-left: 3px solid {t.principale}; border-radius: 8px; padding: 10px 14px; }}

QDialog, QMessageBox {{ background: {t.superficie}; }}
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{ background: {t.sfondo}; border: 1px solid {t.bordo}; border-radius: 6px; padding: 5px 8px; selection-background-color: {selezione}; }}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{ border-color: {t.principale}; }}
QLineEdit:disabled, QPushButton:disabled {{ color: {t.testo_secondario}; }}
QComboBox QAbstractItemView {{ background: {t.superficie_alta}; border: 1px solid {t.bordo}; selection-background-color: {selezione}; }}
QToolButton#campione {{ border: 2px solid {t.bordo}; border-radius: 14px; }}
QToolButton#campione:hover {{ border-color: {t.testo_secondario}; }}
QToolButton#campione:checked {{ border: 3px solid {t.testo}; }}
#percorso {{ font-family: Consolas, "Cascadia Mono", monospace; color: {t.testo}; }}
#notaOk {{ color: {t.verde}; }}
#notaAttenzione {{ color: {t.giallo}; }}
#notaErrore {{ color: {t.rosso}; }}
#sottotitolo {{ font-weight: 600; }}
#numeroGrande {{ font-size: {pt(20)}; font-weight: 600; }}
QTableWidget, QListWidget {{ background: {t.sfondo}; border: 1px solid {t.bordo}; border-radius: 8px; gridline-color: {t.bordo}; }}
QTableWidget::item, QListWidget::item {{ padding: 6px 8px; border: none; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {selezione}; color: {t.testo}; }}
QListWidget::item:hover {{ background: {passaggio}; }}
QHeaderView::section {{ background: {t.superficie}; color: {t.testo_secondario}; border: none; border-bottom: 1px solid {t.bordo}; padding: 6px 8px; font-weight: 600; font-size: {pt(9.5)}; }}
QTableView, QTableWidget, QTreeView {{ font-size: {pt(10)}; }}
QTableCornerButton::section {{ background: {t.superficie}; border: none; }}
QPushButton:checked {{ background: {selezione}; border-color: {t.principale}; }}
QPushButton#pulsantePeriodo {{ padding: 4px 12px; min-width: 0px; font-weight: 600; }}
QPushButton#collegamento {{ background: transparent; border: none; color: {t.principale}; padding: 2px 4px; min-width: 0px; }}
QPushButton#collegamento:hover {{ text-decoration: underline; }}
QPushButton#pulsantePeriodo:checked {{ background: {t.principale}; color: {t.su_principale}; border-color: {t.principale}; font-weight: 600; }}
QDateEdit {{ background: {t.sfondo}; border: 1px solid {t.bordo}; border-radius: 6px; padding: 4px 6px; }}
QCalendarWidget QWidget {{ background: {t.superficie}; color: {t.testo}; }}
QCalendarWidget QAbstractItemView:enabled {{ selection-background-color: {t.principale}; selection-color: {t.su_principale}; }}
#bandaDemo {{ background: {con_trasparenza(t.giallo, 0.12)}; border: 1px solid {con_trasparenza(t.giallo, 0.6)}; border-radius: 10px; }}
#etichettaDemo {{ background: {t.giallo}; color: #1A1A1A; border-radius: 8px; padding: 2px 10px; font-weight: 700; }}
#avvisoRosso, #avvisoGiallo, #avvisoBlu {{ background: {t.sfondo}; border: 1px solid {t.bordo}; border-radius: 8px; }}
#avvisoRosso {{ border-left: 4px solid {t.rosso}; }}
#avvisoGiallo {{ border-left: 4px solid {t.giallo}; }}
#avvisoBlu {{ border-left: 4px solid {t.principale}; }}
{frecce}"""


# Tema con cui nascono le pagine: la finestra lo imposta prima di crearle, così non le ridisegnano subito dopo.
_tema_iniziale: Tema | None = None


def imposta_tema_iniziale(t: Tema) -> None:
    global _tema_iniziale
    _tema_iniziale = t


def tema_iniziale() -> Tema:
    return _tema_iniziale or TEMI["B"]
