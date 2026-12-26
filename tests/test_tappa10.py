"""Tappa 10: primo avvio guidato, Aiuto, aggiornamenti automatici."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from PySide6.QtWidgets import QDialog

from localfinance import __version__
from localfinance.preferenze import Preferenze
from localfinance.servizi import aggiornamenti as agg

# ------------------------------------------------------------ server finto di GitHub

SETUP = b"MZ" + b"setup finto di Local Finance " * 4000


class _Gestore(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.richieste.append({"percorso": self.path, "intestazioni": dict(self.headers.items())})
        voce = self.server.rotte.get(self.path)
        if voce is None:
            self.send_response(404)
            self.end_headers()
            return
        codice, corpo = voce
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo).encode()
        elif isinstance(corpo, str):
            corpo = corpo.encode()
        self.send_response(codice)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


@pytest.fixture()
def github(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _Gestore)
    server.richieste = []
    server.rotte = {}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    server.base = base
    monkeypatch.setenv("LOCALFINANCE_RILASCI_API", base)

    def pubblica(versione="0.99.0", digest=True, file_sha=False, contenuto=SETUP, sha=None):
        nome = f"LocalFinance-Setup-{versione}.exe"
        sha = sha or hashlib.sha256(contenuto).hexdigest()
        asset = {"name": nome, "size": len(contenuto), "browser_download_url": f"{base}/scarica/{nome}"}
        if digest:
            asset["digest"] = f"sha256:{sha}"
        assets = [asset]
        if file_sha:
            assets.append({"name": nome + ".sha256", "size": 80,
                           "browser_download_url": f"{base}/scarica/{nome}.sha256"})
            server.rotte[f"/scarica/{nome}.sha256"] = (200, f"{sha}  {nome}\n")
        server.rotte[f"/repos/{agg.REPOSITORY}/releases/latest"] = (200, {
            "tag_name": f"v{versione}", "body": "## Novità\n- Cosa nuova", "published_at": "2026-12-20T10:00:00Z",
            "html_url": f"{base}/pagina", "assets": assets})
        server.rotte[f"/scarica/{nome}"] = (200, contenuto)

    server.pubblica = pubblica
    yield server
    server.shutdown()
    server.server_close()


# ----------------------------------------------------------------- versioni

def test_numeri_versione_e_confronto():
    assert agg.numeri_versione("v0.10.2") > agg.numeri_versione("0.9.9")
    assert agg.numeri_versione("0.10") == agg.numeri_versione("0.10.0")
    assert agg.numeri_versione("0.10.0-prova") < agg.numeri_versione("0.10.0")
    assert agg.piu_recente("0.10.1", "0.10.0")
    assert not agg.piu_recente("0.10.0", "0.10.0")
    assert not agg.piu_recente("abc", "0.1.0")


def test_ora_di_controllare():
    adesso = datetime(2026, 12, 2, 12, 0)
    assert agg.e_ora_di_controllare(None, adesso)
    assert not agg.e_ora_di_controllare(adesso - timedelta(hours=3), adesso)
    assert agg.e_ora_di_controllare(adesso - timedelta(hours=25), adesso)
    assert agg.e_ora_di_controllare(adesso + timedelta(days=2), adesso)  # orologio spostato indietro


# --------------------------------------------------------- controllo e scaricamento

def test_controllo_trova_la_versione_nuova_senza_inviare_dati(github):
    github.pubblica("0.99.0")
    r = agg.controlla()
    assert r is not None and r.versione == "0.99.0"
    assert r.sha256 and r.pubblicato == "2026-12-20" and "Cosa nuova" in r.note
    richiesta = github.richieste[-1]
    assert richiesta["percorso"] == f"/repos/{agg.REPOSITORY}/releases/latest"  # nessun parametro, nessun dato
    assert richiesta["intestazioni"]["User-Agent"] == f"LocalFinance/{__version__}"


def test_controllo_niente_se_gia_aggiornata(github):
    github.pubblica(__version__)
    assert agg.controlla() is None


def test_controllo_errori_leggibili(github, monkeypatch):
    with pytest.raises(agg.ErroreAggiornamento, match="Non ci sono ancora versioni"):
        agg.controlla()
    monkeypatch.setenv("LOCALFINANCE_RILASCI_API", "http://127.0.0.1:1")
    with pytest.raises(agg.ErroreAggiornamento, match="connessione"):
        agg.controlla(timeout=2)


def test_rilascio_senza_setup(github):
    github.rotte[f"/repos/{agg.REPOSITORY}/releases/latest"] = (200, {"tag_name": "v9.0.0", "assets": []})
    with pytest.raises(agg.ErroreAggiornamento, match="non contiene il Setup"):
        agg.controlla()


@pytest.mark.parametrize("digest,file_sha", [(True, False), (False, True)])
def test_scarica_e_verifica(github, tmp_path, digest, file_sha):
    github.pubblica("0.99.0", digest=digest, file_sha=file_sha)
    passi = []
    file = agg.scarica(agg.controlla(), tmp_path, avanzamento=lambda f, t, _: passi.append((f, t)))
    assert file.read_bytes() == SETUP
    assert passi and passi[-1] == (len(SETUP), len(SETUP))
    assert not list(tmp_path.glob("*.parziale"))


def test_scarica_rifiuta_file_alterato(github, tmp_path):
    github.pubblica("0.99.0", contenuto=SETUP, sha=hashlib.sha256(b"altro").hexdigest())
    with pytest.raises(agg.ErroreAggiornamento, match="impronta"):
        agg.scarica(agg.controlla(), tmp_path)
    assert not list(tmp_path.iterdir())  # niente file mezzo scaricato o sbagliato


def test_scarica_senza_impronta_non_parte(github, tmp_path):
    github.pubblica("0.99.0", digest=False, file_sha=False)
    with pytest.raises(agg.ErroreAggiornamento, match="impronta"):
        agg.scarica(agg.controlla(), tmp_path)
    assert all("/scarica/" not in r["percorso"] for r in github.richieste)  # nemmeno scaricato


def test_scarica_annullato(github, tmp_path):
    github.pubblica("0.99.0")
    with pytest.raises(agg.ErroreAggiornamento, match="annullato"):
        agg.scarica(agg.controlla(), tmp_path, annullato=lambda: True)
    assert not list(tmp_path.iterdir())


# --------------------------------------------------------------- preferenze

def test_preferenze_nuove_e_copie(tmp_path):
    p = Preferenze(str(tmp_path / "p.ini"))
    assert not p.primo_avvio_fatto and not p.controlla_aggiornamenti and not p.aggiornamenti_scelti
    p.controlla_aggiornamenti = False
    assert p.aggiornamenti_scelti
    p.ultimo_controllo_aggiornamenti = datetime(2026, 12, 1, 9, 30)
    p.versione_saltata = "0.99.0"
    p.salva()
    q = Preferenze(str(tmp_path / "p.ini"))
    assert q.ultimo_controllo_aggiornamenti == datetime(2026, 12, 1, 9, 30) and q.versione_saltata == "0.99.0"
    from localfinance.servizi import copie
    assert {"avvio", "aggiornamenti"} <= set(copie.SEZIONI_LOCALI)  # non viaggiano con le copie


# ------------------------------------------------------------------- aiuto

def test_testi_aiuto_coerenti():
    from finanza import glossario
    from localfinance import aiuto
    from localfinance.sezioni import PER_CHIAVE

    assert set(aiuto.GUIDA) == set(PER_CHIAVE)  # una guida per ogni sezione
    assert aiuto.NOVITA[0][0] == __version__  # le novità della versione attuale ci sono
    versioni = [agg.numeri_versione(v) for v, _ in aiuto.NOVITA]
    assert versioni == sorted(versioni, reverse=True)
    assert aiuto.cerca_guida("estratto") and "bilancio" in aiuto.cerca_guida("estratto conto")
    assert aiuto.cerca_guida("parola che non esiste") == []
    assert [v for v, _ in aiuto.novita_dopo("0.9.0", "0.10.0")] == ["0.10.0"]
    assert aiuto.novita_dopo("0.10.0", "0.10.0") == []
    assert len(glossario.TERMINI) >= 55


def test_note_versione_script(tmp_path):
    import subprocess
    import sys
    radice = Path(__file__).resolve().parent.parent
    uscita = tmp_path / "note.md"
    subprocess.run([sys.executable, str(radice / "strumenti" / "note_versione.py"), __version__, str(uscita)],
                   check=True)
    testo = uscita.read_text(encoding="utf-8")
    assert f"versione {__version__}" in testo and "Esegui comunque" in testo
    r = subprocess.run([sys.executable, str(radice / "strumenti" / "note_versione.py"), "99.0.0"])
    assert r.returncode != 0


# ------------------------------------------------------------ interfaccia

@pytest.fixture()
def finestra(qtbot, tmp_path):
    from localfinance.finestra import FinestraPrincipale

    p = Preferenze(str(tmp_path / "prefs.ini"))
    f = FinestraPrincipale(p, controllo_connessione=False, copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    return f


def test_pagina_aiuto(finestra):
    pa = finestra.pagina_aiuto
    assert pa.scheda == "guida" and pa.sezione_guida == "panoramica"
    pa.cerca_guida.setText("estratto")
    assert pa.voci_guida["bilancio"].isVisibleTo(pa) and not pa.voci_guida["mercati"].isVisibleTo(pa)
    assert pa.sezione_guida == "bilancio"
    pa.cerca_guida.setText("zzzz")
    assert pa.nessun_risultato.isVisibleTo(pa)
    pa.cerca_nel_glossario("stop")
    assert pa.scheda == "glossario" and "Stop-loss" in pa.termini_mostrati
    for k in ("scorciatoie", "novita", "info"):
        pa.scegli_scheda(k)
        assert pa.scheda == k


def test_f1_e_pulsante_aiuto_aprono_la_guida_della_sezione(finestra, qtbot):
    from PySide6.QtCore import Qt

    import warnings

    from PySide6.QtWidgets import QApplication

    finestra.show()
    qtbot.waitExposed(finestra)
    finestra.activateWindow()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        QApplication.setActiveWindow(finestra)  # senza schermo la finestra non diventa attiva da sola
    finestra.vai_a("portafoglio")
    qtbot.keyClick(finestra, Qt.Key.Key_F1)
    assert finestra.sezione_corrente == "aiuto" and finestra.pagina_aiuto.sezione_guida == "portafoglio"
    finestra.vai_a("bilancio")
    finestra.barra.aiuto.click()
    assert finestra.sezione_corrente == "aiuto" and finestra.pagina_aiuto.sezione_guida == "bilancio"
    qtbot.keyClick(finestra, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    from localfinance.sezioni import SEZIONI
    assert finestra.sezione_corrente == SEZIONI[2].chiave


def _primo_avvio(qtbot, tmp_path, **kw):
    from localfinance.primo_avvio import PrimoAvvio

    d = PrimoAvvio(cartella=tmp_path / "dati", scegli_cartella=lambda: tmp_path / "altra", **kw)
    qtbot.addWidget(d)
    return d


def test_primo_avvio_tutti_i_passi(qtbot, tmp_path):
    d = _primo_avvio(qtbot, tmp_path)
    assert d.chiavi_passi == ["benvenuto", "cartella", "tema", "partenza", "aggiornamenti"]
    assert d.passo_testo.text() == "Passo 1 di 5"
    d.avanti.click()
    assert d.passo == "cartella" and "creerò" in d.stato_cartella.text()
    d.cambia_cartella()
    assert d.scelte.cartella == tmp_path / "altra"
    d.avanti.click()
    d.scelte_tema["A"].setChecked(True)
    assert d.scelte.tema == "A" and d.tema_cambiato
    d.avanti.click()
    d.scelte_partenza["demo"].setChecked(True)
    d.avanti.click()
    assert d.passo == "aggiornamenti" and d.avanti.text() == "Inizia" and not d.salta.isVisible()
    d.casella_aggiornamenti.setChecked(False)
    d.avanti.click()
    assert d.result() == QDialog.DialogCode.Accepted
    s = d.scelte
    assert (s.cartella, s.tema, s.partenza, s.aggiornamenti) == (tmp_path / "altra", "A", "demo", False)
    assert (tmp_path / "altra").is_dir()


def test_primo_avvio_salta_e_chiudi_usano_i_predefiniti(qtbot, tmp_path):
    d = _primo_avvio(qtbot, tmp_path)
    d.salta.click()
    assert d.result() == QDialog.DialogCode.Accepted
    assert (d.scelte.tema, d.scelte.partenza, d.scelte.aggiornamenti) == ("B", "vuoto", True)
    d2 = _primo_avvio(qtbot, tmp_path)
    d2.reject()  # la «X» della finestra
    assert d2.result() == QDialog.DialogCode.Accepted


def test_primo_avvio_archivio_esistente_e_cartella_non_scrivibile(qtbot, tmp_path, monkeypatch):
    from localfinance.servizi import cartella as srv_cartella

    (tmp_path / "dati").mkdir()
    (tmp_path / "dati" / "archivio.db").write_bytes(b"")
    d = _primo_avvio(qtbot, tmp_path)
    d.avanti.click()
    assert "già un archivio" in d.stato_cartella.text()
    monkeypatch.setattr(srv_cartella, "stato", lambda c: "non_scrivibile")
    d.avanti.click()
    assert d.passo == "cartella" and "non posso salvare" in d.stato_cartella.text()


def test_primo_avvio_riaperto_salta_la_cartella_e_non_tocca_il_tema(qtbot, tmp_path):
    d = _primo_avvio(qtbot, tmp_path, riaperto=True, tema_attuale="P")
    assert "cartella" not in d.chiavi_passi and d.scelte.tema == "P"
    assert not any(rb.isChecked() for rb in d.scelte_tema.values())
    d.salta.click()
    assert d.scelte.tema == "P" and not d.tema_cambiato


def test_prepara_avvio(tmp_path, monkeypatch):
    from localfinance import app as app_mod
    from localfinance.primo_avvio import Scelte

    # utente nuovo: procedura guidata, scelte salvate
    p = Preferenze(str(tmp_path / "nuovo.ini"))
    eseguito = []

    def esegui(d):
        eseguito.append(d)
        d.scelte = Scelte(cartella=tmp_path / "miei-dati", tema="A", partenza="demo", aggiornamenti=False)

    s = app_mod.prepara_avvio(p, esegui)
    assert eseguito and s.partenza == "demo"
    assert p.cartella_dati == tmp_path / "miei-dati" and p.tema == "A" and p.primo_avvio_fatto
    assert p.aggiornamenti_scelti and not p.controlla_aggiornamenti and p.ultima_versione_vista == __version__
    assert app_mod.prepara_avvio(p, esegui) is None and len(eseguito) == 1  # una volta sola

    # chi usava già la 0.9: niente procedura, vedrà le novità
    q = Preferenze(str(tmp_path / "vecchio.ini"))
    q.cartella_dati = tmp_path / "vecchi-dati"
    assert app_mod.prepara_avvio(q, esegui) is None and len(eseguito) == 1
    assert q.primo_avvio_fatto and q.ultima_versione_vista == "0.9.0"


def test_novita_dopo_aggiornamento(finestra):
    p = finestra.preferenze
    p.ultima_versione_vista = "0.9.0"
    visti = []

    def esegui(d):
        visti.append(d)
        assert d.casella_aggiornamenti.isVisibleTo(d)  # mai scelto: lo chiede
        d.casella_aggiornamenti.setChecked(True)

    assert finestra.mostra_novita_se_serve(esegui)
    assert visti and p.ultima_versione_vista == __version__ and p.controlla_aggiornamenti
    assert not finestra.mostra_novita_se_serve(esegui) and len(visti) == 1  # una volta per versione


def test_partenze(finestra, monkeypatch):
    from finanza import bilancio, operazioni

    finestra.avvia_partenza("demo")
    assert finestra.sezione_corrente == "panoramica" and len(bilancio.conti()) > 0
    operazioni.elimina_demo()
    chiamate = []
    monkeypatch.setattr(finestra.pagina_impostazioni, "importa_versione2", lambda: chiamate.append("v2"))
    monkeypatch.setattr(finestra.pagina_bilancio, "importa_estratto", lambda: chiamate.append("estratto"))
    finestra.avvia_partenza("v2")
    assert finestra.sezione_corrente == "impostazioni" and chiamate == ["v2"]
    finestra.avvia_partenza("estratto")
    assert finestra.sezione_corrente == "bilancio"
    assert chiamate == ["v2"] if len(bilancio.conti()) == 0 else chiamate == ["v2", "estratto"]
    finestra.avvia_partenza("vuoto")
    assert finestra.sezione_corrente == "panoramica"


def test_riapri_primo_avvio(finestra):
    p = finestra.preferenze
    p.tema = "B"

    def esegui(d):
        assert d.riaperto and "cartella" not in d.chiavi_passi
        d.scelte_tema["A"].setChecked(True)
        d.casella_aggiornamenti.setChecked(True)
        d.accept()

    finestra.riapri_primo_avvio(esegui)
    assert p.tema == "A" and p.controlla_aggiornamenti
    assert finestra.pagina_impostazioni.casella_aggiornamenti.isChecked()


def test_impostazioni_aggiornamenti(finestra):
    pi = finestra.pagina_impostazioni
    pi.casella_aggiornamenti.setChecked(True)
    assert finestra.preferenze.controlla_aggiornamenti
    pi.casella_aggiornamenti.setChecked(False)
    assert not finestra.preferenze.controlla_aggiornamenti and finestra.preferenze.aggiornamenti_scelti
    assert "Nessun controllo" in pi.ultimo_controllo.text()


def test_esito_controllo(finestra, github):
    p = finestra.preferenze
    finestra._esito_controllo(None, manuale=True)
    assert p.ultimo_controllo_aggiornamenti is not None
    assert "Ultimo controllo" in finestra.pagina_impostazioni.ultimo_controllo.text()

    github.pubblica("0.99.0")
    r = agg.controlla()
    mostrati = []
    finestra._esito_controllo(r, manuale=False, esegui=lambda d: mostrati.append(d))
    assert len(mostrati) == 1
    p.versione_saltata = "0.99.0"
    finestra._esito_controllo(r, manuale=False, esegui=lambda d: mostrati.append(d))
    assert len(mostrati) == 1  # saltata: in automatico non si ripropone
    finestra._esito_controllo(r, manuale=True, esegui=lambda d: mostrati.append(d))
    assert len(mostrati) == 2  # a mano sì


def test_controllo_in_sottofondo(finestra, github, qtbot):
    github.pubblica(__version__)
    lavoro = finestra.controlla_aggiornamenti(manuale=True)
    qtbot.waitUntil(lavoro.isFinished, timeout=10000)
    qtbot.waitUntil(lambda: finestra._controllo is None, timeout=5000)
    assert finestra.preferenze.ultimo_controllo_aggiornamenti is not None


def test_dialogo_aggiornamento_installa_dopo_copia(qtbot, github, tmp_path, db_temporaneo):
    from finanza import db
    from localfinance.aggiornamenti_ui import DialogoAggiornamento

    with db.connessione():
        pass  # crea l'archivio
    github.pubblica("0.99.0")
    r = agg.controlla()
    installati = []
    d = DialogoAggiornamento(r, Preferenze(str(tmp_path / "p.ini")), installa=installati.append,
                             scarica=lambda r_, **kw: agg.scarica(r_, tmp_path, **kw))
    qtbot.addWidget(d)
    d.avvia()
    qtbot.waitUntil(lambda: d.esito == "installato", timeout=15000)
    assert installati and installati[0].read_bytes() == SETUP
    copie = list((db_temporaneo.parent / "copie-automatiche").glob("prima-di-aggiornare-a-0.99.0-*.zip"))
    assert len(copie) == 1


def test_dialogo_aggiornamento_errore_e_salta(qtbot, github, tmp_path):
    from localfinance.aggiornamenti_ui import DialogoAggiornamento

    github.pubblica("0.99.0", sha=hashlib.sha256(b"altro").hexdigest())
    r = agg.controlla()
    installati = []
    p = Preferenze(str(tmp_path / "p.ini"))
    d = DialogoAggiornamento(r, p, installa=installati.append,
                             scarica=lambda r_, **kw: agg.scarica(r_, tmp_path, **kw))
    qtbot.addWidget(d)
    d.avvia()
    qtbot.waitUntil(lambda: d.aggiorna.isEnabled(), timeout=15000)
    assert not installati and "impronta" in d.messaggio.text() and d.aggiorna.text() == "Riprova"
    d.salta.click()
    assert d.esito == "saltata" and p.versione_saltata == "0.99.0"


@pytest.mark.parametrize("oggi,fine", [("2026-12-02", "2026-11-30"), ("2026-12-27", "2026-11-30"),
                                       ("2026-12-28", "2026-12-28"), ("2027-01-01", "2026-12-31")])
def test_estratti_di_prova_sempre_mesi_interi(oggi, fine, tmp_path):
    from datetime import date

    from localfinance import esempi_estratti as es

    assert es.fine_periodo(date.fromisoformat(oggi)) == date.fromisoformat(fine)
    m = es.movimenti(es.fine_periodo(date.fromisoformat(oggi)))
    assert sum("SAPORI DI MARE" in x.testo for x in m["poste"]) == 3  # un pranzo al mese, tre mesi interi


# ------------------------------------------------------------------ aggiornamenti

def test_aggiornamenti_dalla_pagina_dei_rilasci(github):
    assert agg.REPOSITORY == "sugoma113-bit/Local-Finance"
    github.pubblica("0.99.0")
    assert agg.ultimo_rilascio(timeout=5).versione == "0.99.0"


def test_se_il_repository_e_privato_usa_quello_dei_rilasci(github):
    github.pubblica("0.99.0")
    voce = github.rotte.pop(f"/repos/{agg.REPOSITORY}/releases/latest")
    github.rotte[f"/repos/{agg.RISERVA}/releases/latest"] = voce
    assert agg.ultimo_rilascio(timeout=5).versione == "0.99.0"
    github.rotte.pop(f"/repos/{agg.RISERVA}/releases/latest")
    try:
        agg.ultimo_rilascio(timeout=5)
        raise AssertionError("doveva dire che non ci sono versioni")
    except agg.ErroreAggiornamento as e:
        assert "Non ci sono ancora" in str(e)


def test_versioni_di_prova_e_risposte_rotte_non_proposte(github):
    github.pubblica("0.99.0")
    voce = github.rotte[f"/repos/{agg.REPOSITORY}/releases/latest"][1]
    for cambio in ({"tag_name": "v0.99.0-prova"}, {"prerelease": True}, {"draft": True}):
        github.rotte[f"/repos/{agg.REPOSITORY}/releases/latest"] = (200, {**voce, **cambio})
        try:
            assert agg.controlla(timeout=5) is None
        except agg.ErroreAggiornamento as e:
            assert "Non ci sono ancora" in str(e) or "definitiva" in str(e)
    for rotta in ([1, 2], {**voce, "assets": [{"name": voce["assets"][0]["name"]}]},
                  {**voce, "assets": [{**voce["assets"][0], "size": "tanti"}]}):
        github.rotte[f"/repos/{agg.REPOSITORY}/releases/latest"] = (200, rotta)
        try:
            agg.ultimo_rilascio(timeout=5)
            raise AssertionError("doveva rifiutare la risposta")
        except agg.ErroreAggiornamento as e:
            assert "GitHub" in str(e) or "Setup" in str(e)
