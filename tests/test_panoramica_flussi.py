"""Panoramica: entrate e spese del mese con il grafico dei flussi e il confronto col mese prima."""

from __future__ import annotations

from datetime import date

from finanza import bilancio as bil
from localfinance.sezioni import SEZIONI


def test_ordine_del_menu():
    assert [s.chiave for s in SEZIONI][:7] == ["panoramica", "portafoglio", "bilancio", "analisi", "pianifica",
                                               "mercati", "assistente"]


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


def test_pagine_non_ridisegnate_due_volte(qtbot, tmp_path, monkeypatch):
    from localfinance import pagina_bilancio, pagina_panoramica, pagina_portafoglio
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze
    from localfinance.temi import TEMI

    conti = {"bil": 0, "pan": 0, "por": 0}
    for chiave, classe in (("bil", pagina_bilancio.PaginaBilancio), ("pan", pagina_panoramica.PaginaPanoramica),
                           ("por", pagina_portafoglio.PaginaPortafoglio)):
        originale = classe.aggiorna

        def contato(self, *a, _o=originale, _k=chiave, **k):
            conti[_k] += 1
            return _o(self, *a, **k)
        monkeypatch.setattr(classe, "aggiorna", contato)
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    assert conti == {"bil": 1, "pan": 1, "por": 1}          # una volta sola all'apertura
    altro = next(t for k, t in TEMI.items() if t != f._tema)
    for p in (f.pagina_bilancio, f.pagina_panoramica, f.pagina_portafoglio):
        p.applica_tema(altro)                                # tema diverso: si ridisegnano
    assert conti == {"bil": 2, "pan": 2, "por": 2}
    f.pagina_bilancio.applica_tema(altro)                    # stesso tema: niente da rifare
    assert conti["bil"] == 2


def test_andamento_mensile_uguale_al_riepilogo():
    from finanza import operazioni

    operazioni.crea_demo()
    if bil.conti().empty:
        bil.crea_demo()
    oggi = date.today()
    a = bil.andamento_mensile(oggi.year, oggi.month, 6)
    for (mese, riga) in a.iterrows():
        r = bil.riepilogo(mese.year, mese.month)
        assert abs(riga["entrate"] - r.entrate) < 1e-9 and abs(riga["uscite"] - r.uscite) < 1e-9
        assert abs(riga["investito"] - r.investito) < 1e-9 and abs(riga["risparmio"] - r.risparmio) < 1e-9
