"""Panoramica: entrate e spese del mese con il grafico dei flussi e il confronto col mese prima."""

from __future__ import annotations

from datetime import date

from finanza import bilancio as bil
from localfinance.sezioni import SEZIONI


def test_ordine_del_menu():
    assert [s.chiave for s in SEZIONI][:7] == ["panoramica", "portafoglio", "bilancio", "analisi", "pianifica",
                                               "mercati", "dati"]


def test_panoramica_dove_vanno_i_soldi(qtbot, tmp_path):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze

    bil.crea_demo()
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    p = f.pagina_panoramica
    oggi = date.today()
    p.aggiorna()
    r = bil.riepilogo(oggi.year, oggi.month)
    if r.entrate <= 0 and r.uscite <= 0:          # primi giorni del mese: nei dati di prova può non esserci nulla
        return
    assert p.pulsante_flussi.isVisibleTo(p) and p.blocco_flussi.isVisibleTo(p)    # aperto la prima volta
    assert not p.flussi_mese.vuoto()
    assert "€" in p.spese_principali.text() and p.pulsante_flussi.text() == "▾ Dove vanno i soldi"
    p.pulsante_flussi.setChecked(False)
    assert not p.blocco_flussi.isVisibleTo(p) and p.pulsante_flussi.text() == "▸ Dove vanno i soldi"
    assert not f.preferenze.booleano("panoramica/flussi_aperti", True)
    p.aggiorna()
    assert not p.blocco_flussi.isVisibleTo(p)                                       # ricorda la scelta


def test_stessi_giorni_del_mese_prima():
    conto = bil.crea_conti_suggeriti(["Revolut"], {"Revolut": 0})
    assert conto == 1
    uuid = bil.conti()["uuid"].iloc[0]
    for giorno, importo, nota in ((date(2026, 11, 3), -50.0, "spesa"), (date(2026, 11, 20), -200.0, "spesa tardi"),
                                  (date(2026, 11, 5), 1000.0, "stipendio"), (date(2026, 12, 2), -80.0, "spesa")):
        bil.salva_movimento({"conto": uuid, "data": giorno, "importo": importo, "descrizione": nota})
    a, m, entrate, uscite = bil.stessi_giorni_mese_prima(date(2026, 12, 9))
    assert (a, m) == (2026, 11) and entrate == 1000 and uscite == 50          # il 20 novembre non conta
    # 31 marzo → fino al 28 (o 29) febbraio
    assert bil.stessi_giorni_mese_prima(date(2026, 3, 31))[:2] == (2026, 2)
