"""Tappa 2: pagina Impostazioni (con finestre di dialogo finte), copie automatiche, una sola istanza."""

import uuid
from pathlib import Path

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from finanza import db
from localfinance.dialoghi import Dialoghi, DialogoNuovaPassword
from localfinance.finestra import FinestraPrincipale
from localfinance.istanza import Istanza, avvisa_istanza_attiva
from localfinance.servizi import chiavi, copie
from localfinance.temi import SFONDI, contrasto


class DialoghiFinti:
    """Risposte preparate al posto delle finestre di dialogo; registra cosa è stato mostrato."""

    def __init__(self):
        self.risposte = {}
        self.mostrati = []

    def _r(self, nome, *args):
        self.mostrati.append((nome, args))
        valore = self.risposte.get(nome)
        if isinstance(valore, list):
            return valore.pop(0)
        return valore

    def salva_con_nome(self, parent, titolo, nome, filtro):
        cartella = self._r("salva_con_nome", nome)
        return Path(cartella) / nome if cartella else None

    def apri_file(self, parent, titolo, filtro):
        return self._r("apri_file", titolo)

    def scegli_cartella(self, parent, titolo, iniziale=None):
        return self._r("scegli_cartella", titolo)

    def nuova_password(self, parent):
        return self._r("nuova_password") or (True, None)

    def chiedi_password(self, parent, testo):
        return self._r("chiedi_password", testo)

    def conferma(self, parent, titolo, testo, si="Continua"):
        r = self._r("conferma", titolo, testo)
        return True if r is None else r

    def informa(self, parent, titolo, testo):
        self._r("informa", titolo, testo)

    def errore(self, parent, titolo, testo):
        self._r("errore", titolo, testo)

    def scegli_colore(self, parent, iniziale):
        return self._r("scegli_colore", iniziale)

    def chiedi_testo(self, parent, titolo, etichetta, iniziale=""):
        return self._r("chiedi_testo", titolo)

    def titoli(self, nome):
        return [a[0] for n, a in self.mostrati if n == nome]


@pytest.fixture()
def dialoghi():
    return DialoghiFinti()


@pytest.fixture()
def finestra(qtbot, dialoghi):
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    f.vai_a("impostazioni")
    yield f
    f.close()


def stile():
    return QApplication.instance().styleSheet()


# ------------------------------------------------------------------- aspetto

def test_tema_personalizzato_colore_e_sfondo(finestra, qtbot):
    pagina = finestra.pagina_impostazioni
    assert not pagina.pannello_personalizzato.isVisible()
    pagina.scelte_tema["P"].setChecked(True)
    assert finestra.preferenze.tema == "P" and pagina.pannello_personalizzato.isVisible()
    qtbot.mouseClick(pagina.campioni_colore["#A78BFA"], Qt.MouseButton.LeftButton)
    assert finestra.preferenze.colore_personalizzato == "#A78BFA" and "#A78BFA" in stile()
    assert pagina.campioni_colore["#A78BFA"].isChecked()
    pagina.scelte_sfondo["nero"].setChecked(True)
    assert finestra.preferenze.sfondo_personalizzato == "nero" and SFONDI["nero"].sfondo in stile()
    assert "Leggibile" in pagina.nota_leggibilita.text() and not pagina.pulsante_correggi.isVisible()


def test_colore_poco_leggibile_e_correzione(finestra, dialoghi):
    pagina = finestra.pagina_impostazioni
    dialoghi.risposte["scegli_colore"] = "#202837"
    pagina._altro_colore()
    assert finestra.preferenze.tema == "P" and finestra.preferenze.colore_personalizzato == "#202837"
    assert "si legge poco" in pagina.nota_leggibilita.text() and pagina.pulsante_correggi.isVisible()
    assert not any(b.isChecked() for b in pagina.campioni_colore.values())
    pagina.pulsante_correggi.click()
    nuovo = finestra.preferenze.colore_personalizzato
    assert contrasto(nuovo, SFONDI["blu_notte"].superficie) >= 3
    assert not pagina.pulsante_correggi.isVisible() and finestra.avviso.isVisible()


def test_colore_simile_a_un_significato(finestra):
    pagina = finestra.pagina_impostazioni
    pagina.campioni_colore["#EAB308"].click()
    assert "somiglia al giallo" in pagina.nota_leggibilita.text()


def test_daltonici_testo_grande_e_ripristino(finestra):
    pagina = finestra.pagina_impostazioni
    pagina.casella_daltonici.setChecked(True)
    assert finestra.preferenze.daltonici and "#E69F00" in stile() and finestra.tema_attivo().verde == "#56B4E9"
    pagina.scelta_testo.setCurrentIndex(pagina.scelta_testo.findData("grande"))
    assert finestra.preferenze.dimensione_testo == "grande"
    assert QApplication.instance().font().pointSizeF() == pytest.approx(12)
    assert "16.8pt" in stile()  # titolo di sezione 14pt × 1,2
    pagina.scelte_tema["A"].setChecked(True)
    pagina.pulsante_ripristina_aspetto.click()
    p = finestra.preferenze
    assert (p.tema, p.daltonici, p.dimensione_testo) == ("B", False, "normale")
    assert pagina.scelte_tema["B"].isChecked() and not pagina.casella_daltonici.isChecked()
    assert QApplication.instance().font().pointSizeF() == pytest.approx(10)


def test_aspetto_ricordato_al_riavvio(finestra, qtbot, dialoghi):
    pagina = finestra.pagina_impostazioni
    pagina.campioni_colore["#F472B6"].click()
    pagina.scelte_sfondo["grigio_caldo"].setChecked(True)
    finestra.close()
    seconda = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(seconda)
    assert seconda.tema_corrente == "P" and seconda.tema_attivo().principale == "#F472B6"
    assert seconda.pagina_impostazioni.scelte_sfondo["grigio_caldo"].isChecked()
    seconda.close()


# ------------------------------------------------------------- dati e file

def test_esporta_in_excel_e_csv(finestra, dialoghi, tmp_path):
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    dialoghi.risposte["salva_con_nome"] = [str(tmp_path), str(tmp_path), None]
    xlsx = finestra.pagina_impostazioni.esporta("excel")
    zipcsv = finestra.pagina_impostazioni.esporta("csv")
    assert xlsx.exists() and xlsx.suffix == ".xlsx" and zipcsv.exists() and zipcsv.suffix == ".zip"
    assert finestra.pagina_impostazioni.esporta("excel") is None  # annullato


def test_cartella_fissa_per_le_esportazioni(tmp_path):
    from localfinance.preferenze import Preferenze
    p = Preferenze(str(tmp_path / "p.ini"))
    p.cartella_esportazioni = tmp_path
    assert Dialoghi(p).salva_con_nome(None, "t", "file.xlsx", "*.xlsx") == tmp_path / "file.xlsx"


def test_copia_con_password_e_ripristino_dalla_pagina(finestra, dialoghi, tmp_path):
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    pagina = finestra.pagina_impostazioni
    dialoghi.risposte["nuova_password"] = (True, "segreta123")
    dialoghi.risposte["salva_con_nome"] = str(tmp_path)
    file = pagina.crea_copia()
    assert file.exists() and copie.leggi_scheda(file, "segreta123").protetta
    db.salva_posizioni(pd.DataFrame([{"ticker": "AAPL", "quantita": 1}]))
    finestra.preferenze.tema = "A"
    dialoghi.risposte["apri_file"] = file
    dialoghi.risposte["chiedi_password"] = ["sbagliata", "segreta123"]
    assert pagina.ripristina_copia()
    assert db.carica_posizioni()["ticker"].tolist() == ["ENI.MI"]
    riepilogo = [a for n, a in dialoghi.mostrati if n == "conferma"][-1][1]
    assert "1 posizioni" in riepilogo
    assert "Ripristino completato" in dialoghi.titoli("informa")
    assert finestra.preferenze.tema == "B" and finestra.tema_corrente == "B"  # preferenze della copia


def test_ripristino_annullato_o_con_password_sempre_errata(finestra, dialoghi, tmp_path):
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    file = tmp_path / "c.zip"
    copie.crea(file, db.percorso_db(), password="segreta123")
    db.salva_posizioni(pd.DataFrame([{"ticker": "AAPL", "quantita": 1}]))
    pagina = finestra.pagina_impostazioni
    dialoghi.risposte["apri_file"] = file
    dialoghi.risposte["chiedi_password"] = ["a", "b", "c"]
    assert not pagina.ripristina_copia()
    assert "Ripristino annullato" in dialoghi.titoli("errore")
    dialoghi.risposte["chiedi_password"] = ["segreta123"]
    dialoghi.risposte["conferma"] = False
    assert not pagina.ripristina_copia()
    assert db.carica_posizioni()["ticker"].tolist() == ["AAPL"]


def test_cambia_cartella_dei_dati(finestra, dialoghi, tmp_path, monkeypatch):
    vecchia = tmp_path / "dati-vecchi"
    vecchia.mkdir()
    monkeypatch.setenv("FINANZA_DB", str(vecchia / "archivio.db"))
    db.dimentica_preparazione()
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    nuova = tmp_path / "Nuova cartella"
    dialoghi.risposte["scegli_cartella"] = nuova
    pagina = finestra.pagina_impostazioni
    pagina.cambia_cartella()
    assert db.percorso_db() == nuova / "archivio.db" and not vecchia.exists()
    assert finestra.preferenze.cartella_dati == nuova and str(nuova) in pagina.etichetta_cartella.text()
    assert db.carica_posizioni()["ticker"].tolist() == ["ENI.MI"]
    # destinazione non valida: messaggio, nulla cambia
    occupata = tmp_path / "occupata"
    occupata.mkdir()
    (occupata / "archivio.db").write_bytes(b"x")
    dialoghi.risposte["scegli_cartella"] = occupata
    pagina.cambia_cartella()
    assert "Cartella non cambiata" in dialoghi.titoli("errore") and db.percorso_db() == nuova / "archivio.db"


def test_chiavi_dalla_pagina(finestra, cassaforte):
    pagina = finestra.pagina_impostazioni
    campo = pagina.campi_chiave["tiingo"]
    assert pagina.stati_chiave["tiingo"].text() == "Non impostata" and not pagina.pulsanti_elimina["tiingo"].isEnabled()
    campo.setText("abcdef123456")
    pagina.salva_chiave("tiingo")
    assert chiavi.leggi("tiingo") == "abcdef123456"
    assert campo.text() == "" and "3456" in campo.placeholderText() and "abcdef" not in campo.placeholderText()
    assert pagina.stati_chiave["tiingo"].text() == "Salvata" and pagina.pulsanti_elimina["tiingo"].isEnabled()
    pagina.pulsanti_elimina["tiingo"].click()
    assert chiavi.leggi("tiingo") is None and pagina.stati_chiave["tiingo"].text() == "Non impostata"
    pagina.salva_chiave("fred")  # campo vuoto: solo un avviso
    assert chiavi.leggi("fred") is None and "Scrivi" in finestra.avviso.text()


def test_investimenti_salvati_nell_archivio(finestra):
    pagina = finestra.pagina_impostazioni
    assert pagina.campo_stop.value() == 15 and pagina.campo_rischio.value() == 1
    pagina.campo_stop.setValue(20)
    pagina.campo_rischio.setValue(0.5)
    pagina.campo_valuta.setCurrentText("USD")
    assert db.leggi_numero("stop_predefinito", 0) == 20 and db.leggi_numero("rischio_operazione_pct", 0) == 0.5
    assert db.leggi_impostazione("valuta_base") == "USD"


def test_importa_versione_2_dalla_pagina(finestra, dialoghi, tmp_path):
    from tests.test_archivio_servizi import _archivio_v2
    v2 = tmp_path / "finanza.db"
    _archivio_v2(v2)
    dialoghi.risposte["apri_file"] = v2
    esito = finestra.pagina_impostazioni.importa_versione2()
    assert esito["posizioni"] == 2 and "Importazione completata" in dialoghi.titoli("informa")
    assert finestra.pagina_impostazioni.stati_chiave["tiingo"].text() == "Salvata"


def test_dialogo_nuova_password(qtbot):
    d = DialogoNuovaPassword()
    qtbot.addWidget(d)
    assert not d.campo1.isEnabled()
    d.proteggi.setChecked(True)
    d.campo1.setText("abc")
    d._conferma()
    assert "almeno" in d.errore.text() and d.result() == 0
    d.campo1.setText("abcdef1")
    d.campo2.setText("abcdef2")
    d._conferma()
    assert "non coincidono" in d.errore.text()
    d.campo2.setText("abcdef1")
    d._conferma()
    assert d.result() == 1 and d.password() == "abcdef1"


# ----------------------------------------------------- chiusura e istanza

def test_copia_automatica_alla_chiusura(qtbot, dialoghi):
    with db.connessione():
        pass
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi)
    qtbot.addWidget(f)
    f.close()
    assert len(copie.copie_automatiche(db.percorso_db())) == 1 and f.preferenze.ultima_copia_automatica
    g = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi)
    qtbot.addWidget(g)
    g.close()  # meno di una settimana dopo: nessuna nuova copia
    assert len(copie.copie_automatiche(db.percorso_db())) == 1


def test_una_sola_istanza(qtbot):
    nome = f"LocalFinance-test-{uuid.uuid4().hex[:8]}"
    assert not avvisa_istanza_attiva(nome, 200)
    prima = Istanza(nome, parent=QApplication.instance())
    assert prima.avvia()
    with qtbot.waitSignal(prima.richiestaMostra, timeout=3000):
        assert avvisa_istanza_attiva(nome, 1000)
    qtbot.wait(100)
    prima.chiudi()
