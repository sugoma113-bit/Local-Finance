"""Rotella sopra i grafici (scorre la pagina, Ctrl fa lo zoom, niente date impossibili) e primo avvio del Bilancio."""

from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget


def _rotella(vista, ctrl: bool, passi: int = 1) -> None:
    vp = vista.viewport()
    pos = QPointF(vp.width() / 2, vp.height() / 2)
    mod = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    for _ in range(passi):
        e = QWheelEvent(pos, vp.mapToGlobal(pos), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton, mod,
                        Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(vp, e)


def _dati(n=300):
    idx = pd.bdate_range(end="2026-12-01", periods=n)
    c = pd.Series(np.linspace(100, 150, n), index=idx)
    return pd.DataFrame({"apertura": c, "massimo": c + 1, "minimo": c - 1, "chiusura": c, "volume": 1000.0}), c


def test_date_impossibili_non_fanno_cadere_l_app(qapp):
    from localfinance.grafici_widget import AsseDate, da_secondi

    assert str(da_secondi(-1e12)) == "1970-01-01" and str(da_secondi(1e15)) == "2100-01-01"
    assert str(da_secondi(float("nan"))) == "1970-01-01"
    asse = AsseDate(orientation="bottom")
    assert asse.tickValues(-5e11, 9e13, 500)            # il caso del crash: nessun errore
    assert asse.tickStrings([-1e12, 1e15], 1, 400 * 86400) == ["1970", "2100"]


def test_rotella_scorre_la_pagina_e_ctrl_fa_lo_zoom(qtbot):
    from localfinance.grafici_widget import GIORNO, GraficoPrezzi, GraficoSemplice

    df, c = _dati()
    area = QScrollArea()
    area.setWidgetResizable(True)
    dentro = QWidget()
    lay = QVBoxLayout(dentro)
    g = GraficoPrezzi()
    g.setMinimumHeight(500)
    s = GraficoSemplice()
    s.setMinimumHeight(500)
    lay.addWidget(g)
    lay.addWidget(s)
    area.setWidget(dentro)
    qtbot.addWidget(area)
    area.resize(800, 600)
    area.show()
    g.imposta("linea", df, c, df.index[100].date(), df.index[-1].date())
    s.linee([{"nome": "Prezzo", "date": c.index, "valori": c.values}])
    qtbot.wait(50)
    for vista, plot, rotella in ((g.area, g.prezzi, g.rotella), (s, s.getPlotItem(), s.rotella)):
        area.verticalScrollBar().setValue(0)
        vb = plot.getViewBox()
        prima = vb.viewRange()[0]
        _rotella(vista, ctrl=False)
        assert vb.viewRange()[0] == prima                      # niente zoom
        assert area.verticalScrollBar().value() > 0            # la pagina è scesa
        assert rotella.suggerimento.isVisible() and "Ctrl" in rotella.suggerimento.text()
        _rotella(vista, ctrl=True, passi=80)                    # allontana moltissimo
        a, b = vb.viewRange()[0]
        assert a != prima[0]
        # resta dentro lo storico, con poco margine: mai date assurde
        assert a >= c.index[0].timestamp() - 400 * GIORNO and b <= c.index[-1].timestamp() + 400 * GIORNO


def test_bilancio_invio_crea_i_conti(qtbot, tmp_path):
    from finanza import bilancio as bil
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pb = f.pagina_bilancio
    pb.aggiorna()
    assert pb.vuoto.isVisibleTo(pb) and pb.pulsante_crea.text() == "Crea 5 conti"
    for nome in ("Revolut", "PayPal", "Contanti"):
        pb.caselle_conti[nome][0].setChecked(False)
    assert pb.pulsante_crea.text() == "Crea 2 conti"
    casella, saldo = pb.caselle_conti["Trade Republic"]
    saldo.setFocus()
    saldo.lineEdit().selectAll()
    qtbot.keyClicks(saldo.lineEdit(), "1234")
    qtbot.keyClick(saldo.lineEdit(), Qt.Key.Key_Return)
    saldi = bil.saldi().set_index("nome")["saldo"].round(2)
    assert set(saldi.index) == {"Trade Republic", "Poste Italiane"} and saldi["Trade Republic"] == 1234
    assert pb.pile.currentIndex() == 2 and not pb.vuoto.isVisibleTo(pb)  # si apre la scheda Conti


def test_abbonamenti_esempi_azioni_e_menu(qtbot, tmp_path, monkeypatch):
    from finanza import bilancio as bil
    from localfinance import pagina_bilancio as pbm
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pb = f.pagina_bilancio
    bil.crea_conti_suggeriti(["Revolut"], {"Revolut": 100})
    pb.aggiorna()
    pb.scegli_scheda("abbonamenti")
    assert pb.ab_vuoto.isVisibleTo(pb) and not pb.tabella_abbonamenti.isVisibleTo(pb)
    aperti = []

    def finto_esegui(dialogo):
        aperti.append(dialogo)
        assert dialogo.campo_nome.text() == "Spotify"
        assert dialogo.campo_frequenza.currentData() == "mensile"
        assert not dialogo.altre.isVisibleTo(dialogo)           # opzioni in più nascoste
        dialogo.campo_importo.setValue(11.99)
        dialogo.conferma()
        return True

    monkeypatch.setattr(pb, "_esegui", finto_esegui)
    pb.pulsanti_esempi["Spotify"].click()
    assert len(aperti) == 1
    ab = bil.abbonamenti(tutti=True)
    assert ab["nome"].tolist() == ["Spotify"] and ab["importo"].tolist() == [11.99]
    assert not pb.ab_vuoto.isVisibleTo(pb) and pb.tabella_abbonamenti.isVisibleTo(pb)
    assert not pb.azioni_abbonamento.isVisibleTo(pb)            # nessuna selezione: niente pulsanti
    pb.tabella_abbonamenti.selectRow(0)
    assert pb.azioni_abbonamento.isVisibleTo(pb) and pb.pulsante_disdici.text() == "Disdici"
    pb.disattiva_abbonamento()
    pb.tabella_abbonamenti.selectRow(0)
    assert pb.pulsante_disdici.text() == "Riattiva" and not pb.pulsante_pagato.isEnabled()
    # menu del tasto destro
    voci = []
    class FintoMenu(pbm.QMenu):
        def exec(self, *a):  # noqa: A003
            voci.extend(x.text() for x in self.actions())

    monkeypatch.setattr(pbm, "QMenu", FintoMenu)
    rect = pb.tabella_abbonamenti.visualRect(pb.tabella_abbonamenti.model().index(0, 0))
    pb._menu_abbonamento(rect.center())
    assert voci == ["Modifica…", "Riattiva", "", "Elimina"]
    # con opzioni già compilate la finestra le mostra subito
    d = pbm.DialogoAbbonamento(pb, esistente={**bil.abbonamenti(tutti=True).iloc[0].to_dict(), "nota": "famiglia"})
    qtbot.addWidget(d)
    assert d.altre.isVisibleTo(d)
