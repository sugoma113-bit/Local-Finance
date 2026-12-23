"""Tappa 3, interfaccia: sezione Dati, aggiunta e importazione, «Aggiorna dati» in sottofondo,
pulsante «Prova» delle chiavi e interruttore di Yahoo."""

import time
from datetime import date

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QDialog

from finanza import aggiornamento, dati, db
from localfinance import pagina_dati
from localfinance.finestra import FinestraPrincipale
from localfinance.pagina_dati import DialogoAggiungi, quando_leggibile
from localfinance.servizi import chiavi as cassaforte
from tests.test_impostazioni import DialoghiFinti


@pytest.fixture()
def dialoghi():
    return DialoghiFinti()


@pytest.fixture()
def finestra(qtbot, dialoghi):
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    f.vai_a("dati")
    yield f
    if f._aggiornamento is not None:
        f._aggiornamento.annulla()
        f._aggiornamento.wait(5000)
    f.close()


def prezzi(fino_a: date, n: int = 60, fattore: float = 1.0) -> pd.Series:
    giorni = pd.bdate_range(end=pd.Timestamp(fino_a), periods=n)
    return pd.Series((100 + np.arange(n)) * fattore, index=giorni)


def strumento(ticker, fonte, fino_a=None, nome=""):
    fino_a = fino_a or dati.giorno_lavorativo_precedente(date.today())
    db.salva_prezzi(ticker, prezzi(fino_a), sostituisci=True, fonte=fonte)
    db.registra_strumento(ticker, nome=nome, fonte=fonte, valuta="EUR")


def righe_tabella(pagina, i):
    return [pagina.tabella.item(i, j).text() for j in range(pagina.tabella.columnCount())]


# --------------------------------------------------------------------- vista

def test_pagina_vuota(finestra):
    p = finestra.pagina_dati
    assert p.vuoto.isVisible() and not p.tabella.isVisible()
    assert p.numero_salvati.text() == "0" and "primo strumento" in p.frase.text()
    assert not p.pulsante_elimina.isEnabled() and not p.pulsante_aggiorna_uno.isEnabled()


def test_elenco_con_stati_e_verifica(finestra):
    strumento("VWCE.DE", "stooq", nome="Vanguard")
    strumento("ENI.MI", "eodhd", fino_a=date(2020, 1, 3))
    strumento("MIO", "csv")
    db.salva_verifica("VWCE.DE", {"giorno": "2025-03-11", "fonte_a": "stooq", "prezzo_a": 100, "fonte_b": "eodhd",
                                  "prezzo_b": 103, "scarto_pct": 2.9, "esito": "divergente"})
    p = finestra.pagina_dati
    p.aggiorna_vista()
    righe = {righe_tabella(p, i)[0]: righe_tabella(p, i) for i in range(p.tabella.rowCount())}
    assert righe["VWCE.DE"][1] == "Vanguard" and righe["VWCE.DE"][2] == "Stooq"
    assert righe["VWCE.DE"][4] == "● Aggiornato" and "DIVERSA con EODHD (2,9%)" == righe["VWCE.DE"][5]
    assert righe["ENI.MI"][4].startswith("● Vecchio") and righe["ENI.MI"][3] == "03/01/2020"
    assert righe["MIO"][4] == "● Importato da file" and righe["MIO"][2] == "File"
    assert p.numero_salvati.text() == "3" and p.numero_aggiornati.text() == "1" and p.numero_problemi.text() == "2"
    p.registra_esiti([{"ticker": "VWCE.DE", "stato": "errore", "errore": "giù"}])
    righe = {righe_tabella(p, i)[0]: righe_tabella(p, i) for i in range(p.tabella.rowCount())}
    assert righe["VWCE.DE"][4] == "● Errore all'ultimo aggiornamento"


def test_dettagli_stato_delle_fonti(finestra):
    p = finestra.pagina_dati
    assert not p.dettagli.isVisible()
    p.pulsante_dettagli.setChecked(True)
    assert p.dettagli.isVisible() and p.pulsante_dettagli.text() == "Nascondi dettagli"
    fonti = [p.tabella_fonti.item(i, 0).text() for i in range(p.tabella_fonti.rowCount())]
    assert fonti[:2] == ["Tiingo", "Stooq"] and "BCE" in fonti and "SEC" in fonti
    cassaforte.salva("stooq", "chiave")
    finestra.pagina_impostazioni.fontiCambiate.emit()
    riga = fonti.index("Stooq")
    assert p.tabella_fonti.item(riga, 1).text() == "● pronta"


def test_elimina_con_conferma(finestra, dialoghi):
    strumento("VWCE.DE", "stooq")
    p = finestra.pagina_dati
    p.aggiorna_vista()
    p.seleziona("VWCE.DE")
    assert p.selezionato() == "VWCE.DE" and p.pulsante_elimina.isEnabled()
    dialoghi.risposte["conferma"] = False
    assert not p.elimina_selezionato() and db.strumento("VWCE.DE")
    dialoghi.risposte["conferma"] = True
    assert p.elimina_selezionato() and db.strumento("VWCE.DE") is None and p.numero_salvati.text() == "0"


def test_importa_file_con_anteprima(finestra, dialoghi, tmp_path, monkeypatch):
    file = tmp_path / "storico vwce.csv"
    file.write_text("Data;Chiusura\n10/03/2025;120,5\n11/03/2025;121,25\n", encoding="utf-8")
    dialoghi.risposte["apri_file"] = file
    viste = []

    def accetta(self):
        viste.append(self.findChildren(type(self.errore))[0].text())
        self.campo_simbolo.setText("vwce mio")
        self.campo_nome.setText("Il mio ETF")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(pagina_dati.DialogoImporta, "exec", accetta)
    assert finestra.pagina_dati.importa()
    assert "2 prezzi dal 10/03/2025 al 11/03/2025" in viste[0] and "121,25" in viste[0]
    assert db.strumento("VWCE MIO")["nome"] == "Il mio ETF" and finestra.pagina_dati.selezionato() == "VWCE MIO"
    dialoghi.risposte["apri_file"] = tmp_path / "rotto.csv"
    (tmp_path / "rotto.csv").write_text("a;b\n1;2\n", encoding="utf-8")
    assert not finestra.pagina_dati.importa() and "File non leggibile" in dialoghi.titoli("errore")


def test_dialogo_aggiungi_per_isin(qtbot, monkeypatch):
    monkeypatch.setattr(aggiornamento, "cerca", lambda testo: [
        {"simbolo": "VWCE.DE", "nome": "Vanguard All-World", "borsa": "Xetra (Germania)", "valuta": "EUR",
         "tipo": "ETF", "isin": testo}])
    monkeypatch.setitem(dati.SCARICATORI, "stooq", lambda t, i, p=None: prezzi(date(2025, 3, 11)))
    monkeypatch.setattr(dati, "PRONTE_PER_PROVA", {"stooq"})
    d = DialogoAggiungi()
    qtbot.addWidget(d)
    d.campo_ricerca.setText("IE00BK5BQT80")
    d.cerca()
    qtbot.waitUntil(lambda: d.risultati.count() == 1, timeout=5000)
    assert d.campo_nome.text() == "Vanguard All-World" and d.campo_valuta.currentText() == "EUR"
    assert "Stooq" in d.messaggio.text() and d.pulsante_ok.isEnabled()
    d.aggiungi()
    qtbot.waitUntil(lambda: d.result() == QDialog.DialogCode.Accepted, timeout=5000)
    assert d.risultato["ticker"] == "VWCE.DE" and d.risultato["nuovi"] == 60
    assert db.strumento("VWCE.DE")["nome"] == "Vanguard All-World"


def test_dialogo_aggiungi_senza_fonti_ed_errori(qtbot, monkeypatch):
    d = DialogoAggiungi()
    qtbot.addWidget(d)
    d.campo_ricerca.setText("ENI.MI")
    d.cerca()
    qtbot.waitUntil(lambda: d.risultati.count() == 1, timeout=5000)
    assert not d.pulsante_ok.isEnabled() and "Nessuna fonte disponibile" in d.messaggio.text()
    d.campo_ricerca.setText("ABC.ZZZ")
    d.cerca()
    qtbot.waitUntil(lambda: "Borsa non riconosciuta" in d.messaggio.text(), timeout=5000)
    assert d.risultati.count() == 0


# ------------------------------------------------------------- aggiorna dati

def test_aggiorna_dati_in_sottofondo(finestra, qtbot, monkeypatch):
    strumento("VWCE.DE", "stooq")

    def finto(avanzamento=None, annullato=None):
        avanzamento(0, 2, "Prezzi di VWCE.DE")
        time.sleep(0.2)
        db.scrivi_impostazione(aggiornamento.IMPOSTAZIONE_ULTIMO, db.adesso())
        return {"strumenti": [{"ticker": "VWCE.DE", "stato": "aggiornato", "nuovi": 1, "riserva": True}],
                "macro": [], "quando": db.adesso(), "interrotto": False, "riepilogo": "1 strumenti su 1 aggiornati."}

    monkeypatch.setattr(aggiornamento, "aggiorna_tutto", finto)
    finestra.barra.imposta_online(True)
    lavoro = finestra.aggiorna_dati()
    assert finestra.aggiornamento_in_corso and finestra.barra.aggiorna.text() == "Annulla"
    qtbot.waitUntil(lavoro.isFinished, timeout=8000)
    qtbot.waitUntil(lambda: not finestra.aggiornamento_in_corso, timeout=3000)
    assert finestra.barra.aggiorna.text() == "Aggiorna dati"
    assert finestra.barra.data.text().startswith("Dati aggiornati oggi alle")
    assert "1 strumenti su 1" in finestra.avviso.text()
    righe = [righe_tabella(finestra.pagina_dati, i) for i in range(finestra.pagina_dati.tabella.rowCount())]
    assert righe[0][4] == "● Aggiornato con la riserva"


def test_aggiorna_dati_annullabile(finestra, qtbot, monkeypatch):
    avvisi = []

    def lento(avanzamento=None, annullato=None):
        for i in range(200):
            if annullato():
                return {"strumenti": [], "macro": [], "quando": "", "interrotto": True,
                        "riepilogo": "Aggiornamento interrotto."}
            avanzamento(i, 200, f"passo {i}")
            time.sleep(0.02)
        avvisi.append("finito senza annullare")
        return {"strumenti": [], "macro": [], "quando": "", "interrotto": False, "riepilogo": "fine"}

    monkeypatch.setattr(aggiornamento, "aggiorna_tutto", lento)
    finestra.barra.imposta_online(True)
    lavoro = finestra.aggiorna_dati()
    qtbot.waitUntil(lambda: "di 200" in finestra.barra.data.text(), timeout=3000)
    assert finestra.aggiorna_dati() is None  # secondo clic = annulla
    qtbot.waitUntil(lavoro.isFinished, timeout=8000)  # (un waitSignal arriverebbe tardi se il lavoro è già finito)
    qtbot.waitUntil(lambda: "interrotto" in finestra.avviso.text(), timeout=3000)
    # l'avviso arriva con «finito», la fine del lavoro con «finished»: un attimo dopo
    qtbot.waitUntil(lambda: not finestra.aggiornamento_in_corso, timeout=3000)
    assert not avvisi


def test_errore_dell_aggiornamento_mostrato(finestra, qtbot, monkeypatch):
    def rotto(avanzamento=None, annullato=None):
        raise RuntimeError("archivio occupato")

    monkeypatch.setattr(aggiornamento, "aggiorna_tutto", rotto)
    finestra.barra.imposta_online(True)
    assert finestra.aggiorna_dati() is not None
    qtbot.waitUntil(lambda: "non riuscito" in finestra.avviso.text(), timeout=5000)
    assert "archivio occupato" in finestra.avviso.text()


def test_quando_leggibile():
    assert quando_leggibile("2026-11-25T14:32:00", date(2026, 11, 25)) == "oggi alle 14:32"
    assert quando_leggibile("2026-11-24T09:05:00", date(2026, 11, 25)) == "ieri alle 09:05"
    assert quando_leggibile("2026-11-01T09:05:00", date(2026, 11, 25)) == "il 01/11/2026 alle 09:05"
    assert quando_leggibile(None) == ""


# ------------------------------------------------------- impostazioni: prova

def test_prova_chiave_riuscita_e_non_riuscita(finestra, qtbot, monkeypatch):
    pagina = finestra.pagina_impostazioni
    pagina.prova_chiave("tiingo")
    assert "Prima scrivi" in finestra.avviso.text()
    monkeypatch.setattr(aggiornamento, "prova_fonte", lambda nome: f"{nome} risponde.")
    pagina.campi_chiave["tiingo"].setText("abc123")
    lavoro = pagina.prova_chiave("tiingo")
    assert lavoro is not None and cassaforte.leggi("tiingo") == "abc123"  # salvata prima della prova
    qtbot.waitUntil(lambda: pagina.stati_chiave["tiingo"].text() == "Funziona", timeout=3000)
    assert pagina.stati_chiave["tiingo"].toolTip() == "tiingo risponde."

    def rotta(nome):
        from finanza.fonti.http import ErroreFonte
        raise ErroreFonte("Tiingo ha negato l'accesso")

    monkeypatch.setattr(aggiornamento, "prova_fonte", rotta)
    qtbot.waitUntil(lambda: "tiingo" not in pagina._prove, timeout=3000)
    assert pagina.prova_chiave("tiingo") is not None
    qtbot.waitUntil(lambda: pagina.stati_chiave["tiingo"].text() == "Non funziona", timeout=3000)
    assert "negato" in finestra.avviso.text()


def test_interruttore_yahoo(finestra):
    pagina = finestra.pagina_impostazioni
    assert not pagina.casella_yahoo.isChecked() and not dati.yahoo_attivo()
    pagina.casella_yahoo.setChecked(True)
    assert dati.yahoo_attivo() and dati.catena("ENI.MI") == ["yahoo"]
    pagina.casella_yahoo.setChecked(False)
    assert not dati.yahoo_attivo()
