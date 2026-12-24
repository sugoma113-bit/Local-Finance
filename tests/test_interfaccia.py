"""Test della finestra: sezioni, barra laterale (si allarga, si fissa, larghezza), temi, preferenze, avvisi."""

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from localfinance import risorse
from localfinance.app import prova_avvio
from localfinance.connessione import ControlloConnessione
from localfinance.finestra import FinestraPrincipale
from localfinance.menu import LARGHEZZA_STRISCIA
from localfinance.preferenze import (
    LARGHEZZA_MENU_MAX,
    LARGHEZZA_MENU_MIN,
    LARGHEZZA_MENU_PREDEFINITA,
    Preferenze,
    limita_larghezza,
)
from localfinance.sezioni import SEZIONI, PaginaSegnaposto
from localfinance.temi import TEMI, foglio_di_stile, tema


@pytest.fixture()
def finestra(qtbot):
    f = FinestraPrincipale(controllo_connessione=False, copie_automatiche=False)
    f.barra_laterale.animata = False
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    qtbot.waitExposed(f)
    qtbot.mouseMove(f.pagine, QPoint(600, 400))  # il cursore non parte sopra la barra
    yield f
    f.close()


def nuova_finestra(qtbot):
    f = FinestraPrincipale(controllo_connessione=False, copie_automatiche=False)
    f.barra_laterale.animata = False
    qtbot.addWidget(f)
    f.show()
    return f


# ---------------------------------------------------------------- risorse e temi

def test_ogni_icona_esiste_e_si_disegna(qapp):
    nomi = {s.icona for s in SEZIONI} | {"menu-2", "pin", "pinned", "refresh", "wifi", "wifi-off",
                                         "chevron-up", "chevron-down"}
    for nome in nomi:
        assert risorse.percorso("icone", f"{nome}.svg").exists(), nome
        assert not risorse.pixmap_icona(nome, "#60A5FA", 22).isNull(), nome
    assert risorse.percorso("icone", "LICENSE-tabler-icons.txt").exists()
    assert risorse.percorso("app.ico").exists() and risorse.percorso("app.png").exists()


def test_temi_completi_e_ripiego_sul_predefinito():
    assert set(TEMI) == {"A", "B"}  # il personalizzato si costruisce a parte
    assert tema("X").chiave == "B" and tema(None).chiave == "B"
    for t in TEMI.values():
        qss = foglio_di_stile(t)
        assert t.sfondo in qss and t.principale in qss
        # i colori con significato sono gli stessi nei due temi
    assert TEMI["A"].verde == TEMI["B"].verde and TEMI["A"].rosso == TEMI["B"].rosso


def test_limiti_larghezza():
    assert limita_larghezza(10) == LARGHEZZA_MENU_MIN
    assert limita_larghezza(9999) == LARGHEZZA_MENU_MAX
    assert limita_larghezza("abc") == LARGHEZZA_MENU_PREDEFINITA
    assert limita_larghezza(250) == 250


def test_preferenze_predefinite_e_valori_non_validi(tmp_path):
    p = Preferenze(str(tmp_path / "p.ini"))
    assert p.tema == "B" and p.menu_fisso is False and p.larghezza_menu == LARGHEZZA_MENU_PREDEFINITA
    p.tema = "Z"
    p.larghezza_menu = 5000
    assert p.tema == "B" and p.larghezza_menu == LARGHEZZA_MENU_MAX


# ----------------------------------------------------------------------- sezioni

def test_avvio_su_panoramica_con_tutte_le_sezioni(finestra):
    assert finestra.sezione_corrente == "panoramica"
    assert finestra.barra.titolo.text() == "Panoramica"
    assert finestra.pagine.count() == len(SEZIONI)
    assert finestra.barra_laterale.voci["panoramica"].isChecked()
    assert finestra.menu_aperto is False and finestra.barra_laterale.width() == LARGHEZZA_STRISCIA


def test_navigazione_dalla_barra_aggiorna_titolo_e_selezione(finestra, qtbot):
    qtbot.mouseClick(finestra.barra_laterale.voci["analisi"], Qt.MouseButton.LeftButton)
    assert finestra.sezione_corrente == "analisi"
    assert finestra.barra.titolo.text() == "Analisi"
    assert finestra.barra_laterale.voci["analisi"].isChecked()
    assert "Analisi" in finestra.windowTitle()
    assert finestra.preferenze.sezione == "analisi"


def test_sezioni_segnaposto_indicano_la_tappa(finestra):
    for s in SEZIONI:
        if s.chiave in ("impostazioni", "aiuto", "dati", "analisi", "portafoglio", "panoramica", "pianifica", "bilancio",
                        "mercati", "assistente"):
            continue
        pagina = finestra.pagina[s.chiave]
        assert isinstance(pagina, PaginaSegnaposto)
        testi = " ".join(l.text() for l in pagina.findChildren(type(finestra.barra.titolo)))
        assert f"tappa {s.tappa}" in testi and s.titolo in testi


def test_sezione_sconosciuta_torna_alla_panoramica(finestra):
    finestra.vai_a("inesistente")
    assert finestra.sezione_corrente == "panoramica"


# ---------------------------------------------------------------- barra laterale

def test_non_c_e_piu_il_menu_a_scomparsa(finestra):
    assert not hasattr(finestra, "striscia") and not hasattr(finestra, "menu")
    assert not finestra.barra_laterale.titolo.isVisible() and not finestra.barra_laterale.puntina.isVisible()
    v = finestra.barra_laterale.voci["analisi"]
    assert v.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly and v.toolTip() == "Analisi"


def test_si_allarga_al_passaggio_del_mouse_e_si_stringe_uscendo(finestra, qtbot):
    bl = finestra.barra_laterale
    x_pagine = finestra.pagine.mapTo(finestra, QPoint(0, 0)).x()
    bl.enterEvent(None)
    qtbot.waitUntil(lambda: bl.espansa, timeout=2000)
    assert bl.width() == finestra.preferenze.larghezza_menu
    assert bl.voci["analisi"].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
    assert bl.puntina.isVisible() and bl.titolo.isVisible()
    QApplication.processEvents()
    # non fissata copre le pagine senza spostarle
    assert finestra.pagine.mapTo(finestra, QPoint(0, 0)).x() == x_pagine
    bl.leaveEvent(None)
    qtbot.waitUntil(lambda: not bl.espansa, timeout=2000)
    assert bl.width() == LARGHEZZA_STRISCIA


def test_scelta_di_una_sezione_la_stringe(finestra, qtbot):
    finestra.apri_menu()
    qtbot.mouseClick(finestra.barra_laterale.voci["portafoglio"], Qt.MouseButton.LeftButton)
    assert finestra.sezione_corrente == "portafoglio" and not finestra.menu_aperto


def test_si_stringe_con_clic_sulla_pagina_o_esc_ma_non_con_clic_dentro(finestra, qtbot):
    finestra.apri_menu()
    qtbot.mouseClick(finestra.barra_laterale, Qt.MouseButton.LeftButton, pos=QPoint(100, 500))
    assert finestra.menu_aperto
    qtbot.mouseClick(finestra.pagine.currentWidget().viewport(), Qt.MouseButton.LeftButton, pos=QPoint(900, 400))
    assert not finestra.menu_aperto
    finestra.apri_menu()
    qtbot.keyClick(finestra, Qt.Key.Key_Escape)
    assert not finestra.menu_aperto


def test_con_la_tastiera_si_allarga(finestra, qtbot):
    bl = finestra.barra_laterale
    finestra.activateWindow()
    qtbot.waitUntil(finestra.isActiveWindow, timeout=2000)
    bl.voci["dati"].setFocus(Qt.FocusReason.MouseFocusReason)
    QApplication.processEvents()
    assert not bl.espansa  # il fuoco col mouse (o all'avvio) non la allarga
    bl.voci["analisi"].setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: bl.espansa, timeout=2000)
    finestra.barra.aggiorna.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: not bl.espansa, timeout=2000)


def test_puntina_la_tiene_allargata_sposta_le_pagine_e_viene_ricordata(finestra, qtbot):
    bl = finestra.barra_laterale
    finestra.apri_menu()
    qtbot.mouseClick(bl.puntina, Qt.MouseButton.LeftButton)
    assert finestra.menu_fisso and finestra.menu_aperto
    assert finestra.pagina_impostazioni.casella_fisso.isChecked()
    qtbot.mouseClick(bl.voci["mercati"], Qt.MouseButton.LeftButton)
    assert finestra.sezione_corrente == "mercati" and finestra.menu_aperto  # resta allargata
    bl.leaveEvent(None)
    qtbot.wait(500)
    assert finestra.menu_aperto
    QApplication.processEvents()
    assert finestra.pagine.mapTo(finestra, QPoint(0, 0)).x() >= bl.width()  # le pagine le fanno posto
    assert finestra.preferenze.menu_fisso is True
    finestra.close()
    seconda = nuova_finestra(qtbot)
    assert seconda.menu_fisso and seconda.menu_aperto and seconda.barra_laterale.puntina.isChecked()
    seconda.close()


def test_casella_nelle_impostazioni_e_puntina_sbloccano(finestra, qtbot):
    finestra.pagina_impostazioni.casella_fisso.setChecked(True)
    assert finestra.menu_fisso and finestra.barra_laterale.puntina.isChecked() and finestra.menu_aperto
    qtbot.mouseClick(finestra.barra_laterale.puntina, Qt.MouseButton.LeftButton)
    assert not finestra.menu_fisso and not finestra.menu_aperto
    assert not finestra.pagina_impostazioni.casella_fisso.isChecked()
    QApplication.processEvents()
    assert finestra.pagine.mapTo(finestra, QPoint(0, 0)).x() == LARGHEZZA_STRISCIA


def test_larghezza_con_la_maniglia_limiti_ripristino_e_memoria(finestra, qtbot):
    finestra.imposta_menu_fisso(True)
    bl = finestra.barra_laterale
    maniglia = bl.maniglia
    QApplication.processEvents()
    centro = maniglia.rect().center()
    qtbot.mousePress(maniglia, Qt.MouseButton.LeftButton, pos=centro)
    qtbot.mouseMove(maniglia, centro + QPoint(60, 0))
    qtbot.mouseRelease(maniglia, Qt.MouseButton.LeftButton, pos=centro + QPoint(60, 0))
    assert bl.width() == LARGHEZZA_MENU_PREDEFINITA + 60
    assert finestra.preferenze.larghezza_menu == LARGHEZZA_MENU_PREDEFINITA + 60
    assert "300 px" in finestra.pagina_impostazioni.etichetta_larghezza.text()
    QApplication.processEvents()
    assert finestra.pagine.mapTo(finestra, QPoint(0, 0)).x() >= LARGHEZZA_MENU_PREDEFINITA + 60
    bl._trascinata(10_000)
    assert bl.width() == LARGHEZZA_MENU_MAX
    qtbot.mouseDClick(maniglia, Qt.MouseButton.LeftButton, pos=maniglia.rect().center())
    assert bl.width() == LARGHEZZA_MENU_PREDEFINITA
    assert finestra.preferenze.larghezza_menu == LARGHEZZA_MENU_PREDEFINITA


def test_larghezza_regolabile_anche_non_fissata(finestra):
    finestra.apri_menu()
    finestra.barra_laterale._trascinata(320)
    assert finestra.barra_laterale.geometry().width() == 320 and finestra.menu_aperto
    finestra.barra_laterale.larghezzaConfermata.emit(320)
    assert finestra.preferenze.larghezza_menu == 320


def test_pulsante_ripristina_larghezza_nelle_impostazioni(finestra, qtbot):
    finestra.barra_laterale._trascinata(200)
    finestra.barra_laterale.larghezzaConfermata.emit(200)
    finestra.pagina_impostazioni.ripristinaLarghezza.emit()
    assert finestra.barra_laterale.larghezza_allargata == LARGHEZZA_MENU_PREDEFINITA
    assert finestra.preferenze.larghezza_menu == LARGHEZZA_MENU_PREDEFINITA


# -------------------------------------------------------------------------- temi

def test_cambio_tema_immediato_e_ricordato(finestra, qtbot):
    assert finestra.tema_corrente == "B"
    finestra.pagina_impostazioni.scelte_tema["A"].setChecked(True)
    assert finestra.tema_corrente == "A"
    assert TEMI["A"].principale in QApplication.instance().styleSheet()
    assert finestra.preferenze.tema == "A"
    finestra.close()
    seconda = nuova_finestra(qtbot)
    assert seconda.tema_corrente == "A" and seconda.pagina_impostazioni.scelte_tema["A"].isChecked()
    seconda.close()


# ------------------------------------------------------- barra superiore e avvisi

def test_stato_connessione_e_pulsante_aggiorna(finestra, qtbot):
    finestra.barra.imposta_online(True)
    assert finestra.barra.stato.text() == "Online"
    finestra.barra.imposta_online(False)
    assert "Offline" in finestra.barra.stato.text()
    assert not finestra.barra.icona_stato.pixmap().isNull()
    qtbot.mouseClick(finestra.barra.aggiorna, Qt.MouseButton.LeftButton)  # offline: non parte
    assert finestra.avviso.isVisible() and "offline" in finestra.avviso.text()
    assert not finestra.aggiornamento_in_corso
    # l'avviso sta dentro la finestra, in basso a destra
    g = finestra.avviso.geometry()
    assert g.right() <= finestra.centralWidget().width() and g.bottom() <= finestra.centralWidget().height()


def test_controllo_connessione_in_sottofondo(qtbot):
    risultati = []
    c = ControlloConnessione(funzione=lambda: True)
    c.stato.connect(risultati.append)
    with qtbot.waitSignal(c.stato, timeout=3000):
        c.verifica()
    c2 = ControlloConnessione(funzione=lambda: (_ for _ in ()).throw(OSError("rete")))
    with qtbot.waitSignal(c2.stato, timeout=3000) as segnale:
        c2.verifica()
    assert risultati == [True] and segnale.args == [False]


def test_geometria_della_finestra_salvata_e_riletta(finestra, qtbot):
    # Lo schermo finto dei test è piccolo, quindi qui si verifica che la geometria venga
    # salvata e riletta senza errori; la misura reale si guarda nella prova su Windows.
    finestra.resize(1100, 700)
    finestra.close()
    assert finestra.preferenze.geometria is not None and len(finestra.preferenze.geometria) > 0
    seconda = nuova_finestra(qtbot)
    assert seconda.width() >= 980 and seconda.height() >= 640
    seconda.close()


# ------------------------------------------------------------- prova di avvio

def test_prova_di_avvio_salva_le_schermate(qtbot, tmp_path):
    f = FinestraPrincipale(Preferenze(str(tmp_path / "pp.ini")), controllo_connessione=False, copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    cartella = tmp_path / "prova"
    prova_avvio(f, cartella)
    qtbot.waitUntil(lambda: (cartella / "esito.txt").exists(), timeout=240000)
    assert (cartella / "esito.txt").read_text().startswith("OK")
    attese = {f"{t}_{s.chiave}.png" for t in "ABP" for s in SEZIONI} | {
        f"{t}_menu_{m}.png" for t in "ABP" for m in ("aperto", "fisso")} | {
        f"{t}_impostazioni_intera.png" for t in "ABP"} | {"B_impostazioni_testo_grande_daltonici.png"}
    assert attese <= {p.name for p in cartella.iterdir()}
    assert all(Path(cartella / n).stat().st_size > 5000 for n in attese)
