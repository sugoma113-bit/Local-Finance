"""Temi scuri dell'app: B «Blu notte e azzurro» (predefinito) e A «Antracite e verde acqua».

I colori con significato (verde, rosso, giallo) sono gli stessi in entrambi i temi.
"""

from __future__ import annotations

from dataclasses import dataclass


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


def tema(chiave: str | None) -> Tema:
    """Il tema richiesto; il predefinito se la chiave non è valida."""
    return TEMI.get(chiave or "", TEMI[TEMA_PREDEFINITO])


def con_trasparenza(colore: str, alfa: float) -> str:
    """Colore esadecimale #RRGGBB come rgba() di Qt con l'opacità indicata (0–1)."""
    c = colore.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return f"rgba({r}, {g}, {b}, {int(round(alfa * 255))})"


def foglio_di_stile(t: Tema) -> str:
    """Foglio di stile Qt (QSS) dell'intera app per il tema indicato."""
    selezione = con_trasparenza(t.principale, 0.18)
    passaggio = con_trasparenza(t.testo, 0.07)
    return f"""
* {{ outline: 0; }}
QWidget {{ color: {t.testo}; background: transparent; }}
QMainWindow, #centrale, #contenuti, QStackedWidget > QWidget {{ background: {t.sfondo}; }}
QToolTip {{ background: {t.superficie_alta}; color: {t.testo}; border: 1px solid {t.bordo}; padding: 4px 8px; border-radius: 6px; }}

#striscia {{ background: {t.striscia}; border-right: 1px solid {t.bordo}; }}
#striscia QToolButton {{ border: none; border-radius: 8px; padding: 0; }}
#striscia QToolButton:hover {{ background: {passaggio}; }}
#striscia QToolButton:checked {{ background: {selezione}; }}
#separatoreStriscia {{ background: {t.bordo}; max-height: 1px; min-height: 1px; margin: 4px 10px; }}

#menuCompleto {{ background: {t.superficie}; border-right: 1px solid {t.bordo}; }}
#menuCompleto QToolButton#voceMenu {{ border: none; border-radius: 8px; padding: 8px 10px; text-align: left; font-size: 10.5pt; }}
#menuCompleto QToolButton#voceMenu:hover {{ background: {passaggio}; }}
#menuCompleto QToolButton#voceMenu:checked {{ background: {selezione}; color: {t.testo}; }}
#menuCompleto QToolButton#puntina {{ border: none; border-radius: 6px; padding: 4px; }}
#menuCompleto QToolButton#puntina:hover {{ background: {passaggio}; }}
#menuCompleto QToolButton#puntina:checked {{ background: {selezione}; }}
#titoloMenu {{ font-size: 11pt; font-weight: 600; }}
#maniglia {{ background: transparent; }}
#maniglia:hover {{ background: {con_trasparenza(t.principale, 0.45)}; }}

#barraSuperiore {{ background: {t.superficie}; border-bottom: 1px solid {t.bordo}; }}
#titoloSezione {{ font-size: 14pt; font-weight: 600; }}
#statoConnessione, #dataDati {{ color: {t.testo_secondario}; font-size: 9.5pt; }}

QPushButton {{ background: {t.superficie_alta}; border: 1px solid {t.bordo}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {t.principale}; }}
QPushButton:pressed {{ background: {selezione}; }}
QPushButton#principale {{ background: {t.principale}; color: {t.su_principale}; border: 1px solid {t.principale}; font-weight: 600; }}
QPushButton#principale:hover {{ background: {con_trasparenza(t.principale, 0.85)}; }}

#riquadro {{ background: {t.superficie}; border: 1px solid {t.bordo}; border-radius: 12px; }}
#titoloRiquadro {{ font-size: 11.5pt; font-weight: 600; }}
#titoloPagina {{ font-size: 18pt; font-weight: 600; }}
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
"""
