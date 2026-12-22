"""Protezione dei dati e chiusura sicura: cartella dei dati, archivio rovinato, lavori in sottofondo, aggiornamenti."""

import threading
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from finanza import db
from localfinance.servizi import cartella, copie, recupero
from tests.test_impostazioni import DialoghiFinti


@pytest.fixture()
def dialoghi():
    return DialoghiFinti()


@pytest.fixture()
def finestra(qtbot, dialoghi):
    from localfinance.finestra import FinestraPrincipale
    f = FinestraPrincipale(controllo_connessione=False, dialoghi=dialoghi, copie_automatiche=False)
    qtbot.addWidget(f)
    f.resize(1280, 800)
    f.show()
    f.vai_a("impostazioni")
    yield f
    f.close()


def _archivio_con_dati(percorso: Path) -> Path:
    percorso.parent.mkdir(parents=True, exist_ok=True)
    db.salva_posizioni(pd.DataFrame([{"ticker": "VWCE.DE", "quantita": 3, "prezzo_carico": 100}]), percorso)
    return percorso


# ------------------------------------------------------------------ cartella dei dati

def test_cambia_cartella_non_tocca_i_file_dell_utente(tmp_path):
    documenti = tmp_path / "Documenti"
    _archivio_con_dati(documenti / "archivio.db")
    (documenti / "copie-automatiche").mkdir()
    (documenti / "copie-automatiche" / "copia-automatica-1.zip").write_bytes(b"z" * 10)
    (documenti / "Tesi").mkdir()
    (documenti / "Tesi" / "capitolo1.docx").write_bytes(b"tesi")
    (documenti / "foto.jpg").write_bytes(b"foto")
    (documenti / "copie-automatiche" / "mia-nota.txt").write_text("mia")
    assert [f.name for f in cartella.file_dell_app(documenti)] == ["archivio.db", "copia-automatica-1.zip"]
    nuova = tmp_path / "Nuovi dati"
    assert cartella.sposta(documenti, nuova) == 2
    # i file dell'utente restano dove erano, la cartella non viene cancellata
    assert (documenti / "Tesi" / "capitolo1.docx").read_bytes() == b"tesi"
    assert (documenti / "foto.jpg").exists() and (documenti / "copie-automatiche" / "mia-nota.txt").exists()
    assert not (documenti / "archivio.db").exists()
    assert sorted(p.name for p in nuova.rglob("*") if p.is_file()) == ["archivio.db", "copia-automatica-1.zip"]
    assert db.carica_posizioni(nuova / "archivio.db")["ticker"].tolist() == ["VWCE.DE"]


def test_cartella_scelta_piena_usa_una_sottocartella(tmp_path):
    vuota = tmp_path / "vuota"
    vuota.mkdir()
    assert cartella.cartella_per_i_dati(vuota) == vuota
    assert cartella.cartella_per_i_dati(tmp_path / "non-esiste") == tmp_path / "non-esiste"
    piena = tmp_path / "Documenti"
    piena.mkdir()
    (piena / "tesi.docx").write_bytes(b"x")
    assert cartella.cartella_per_i_dati(piena) == piena / "Local Finance"
    _archivio_con_dati(piena / "archivio.db")   # con un archivio di Local Finance si usa così com'è
    assert cartella.cartella_per_i_dati(piena) == piena


def test_cambia_cartella_dalle_impostazioni_in_una_cartella_piena(finestra, dialoghi, tmp_path, monkeypatch):
    vecchia = tmp_path / "dati"
    monkeypatch.setenv("FINANZA_DB", str(_archivio_con_dati(vecchia / "archivio.db")))
    db.dimentica_preparazione()
    (vecchia / "lettera.docx").write_bytes(b"mia")
    piena = tmp_path / "Documenti"
    piena.mkdir()
    (piena / "foto.jpg").write_bytes(b"foto")
    dialoghi.risposte["scegli_cartella"] = piena
    finestra.pagina_impostazioni.cambia_cartella()
    testo = [a[1] for n, a in dialoghi.mostrati if n == "conferma"][-1]
    assert "Gli altri file" in testo and "cancello" not in testo
    assert db.percorso_db() == piena / "Local Finance" / "archivio.db"
    assert (vecchia / "lettera.docx").exists() and (piena / "foto.jpg").exists()
    assert db.carica_posizioni()["ticker"].tolist() == ["VWCE.DE"]


def test_primo_avvio_cartella_piena(qtbot, tmp_path):
    from localfinance.primo_avvio import PrimoAvvio
    piena = tmp_path / "Documenti"
    piena.mkdir()
    (piena / "tesi.docx").write_bytes(b"x")
    d = PrimoAvvio(cartella=tmp_path / "dati", scegli_cartella=lambda: piena)
    qtbot.addWidget(d)
    d.cambia_cartella()
    assert d.scelte.cartella == piena / "Local Finance" and "sottocartella" in d.stato_cartella.text()


@pytest.mark.parametrize("nome", ["Spese 100%41", "Dati #2", "che?", "con spazi"])
def test_percorsi_con_caratteri_speciali(tmp_path, nome):
    archivio = _archivio_con_dati(tmp_path / nome / "archivio.db")
    assert db.verifica_integrita(archivio) == "ok"
    zip_ = tmp_path / "copia.zip"
    copie.crea(zip_, archivio)
    copie.ripristina(zip_, archivio)
    assert db.carica_posizioni(archivio)["ticker"].tolist() == ["VWCE.DE"]


def test_uri_cartella_di_rete():
    from pathlib import PureWindowsPath
    from unittest import mock
    with mock.patch.object(db, "Path", PureWindowsPath):
        uri = db.uri_sola_lettura(PureWindowsPath(r"\\nas\condivisa\Spese 100%\archivio.db"))
    assert uri == "file:////nas/condivisa/Spese%20100%25/archivio.db?mode=ro"


# ------------------------------------------------------------------ archivio rovinato all'avvio

def _con_copia(archivio: Path) -> Path:
    _archivio_con_dati(archivio)
    return copie.copia_automatica_se_serve(archivio, None)


def test_archivio_rovinato_ripristino_dalla_copia(qapp, tmp_path):
    from localfinance.app import controlla_archivio
    archivio = db.percorso_db()
    _con_copia(archivio)
    dati = archivio.read_bytes()
    archivio.write_bytes(b"X" * 100 + dati[100:])   # intestazione rovinata
    db.dimentica_preparazione()
    viste = []

    def chiedi(stato, dettaglio, elenco):
        viste.append((stato, len(elenco)))
        return "ripristina", elenco[0]

    assert controlla_archivio(chiedi=chiedi)
    assert viste == [(recupero.DANNEGGIATO, 1)]
    assert db.carica_posizioni()["ticker"].tolist() == ["VWCE.DE"]
    messi_da_parte = list(archivio.parent.glob("*-danneggiato-*.db"))
    assert len(messi_da_parte) == 1 and messi_da_parte[0].read_bytes()[:100] == b"X" * 100   # non cancellato


def test_archivio_rovinato_senza_scelta_l_app_non_parte(qapp):
    from localfinance.app import controlla_archivio
    archivio = db.percorso_db()
    archivio.parent.mkdir(parents=True, exist_ok=True)
    archivio.write_bytes(b"questo non e un archivio" * 100)
    assert not controlla_archivio(chiedi=lambda *a: ("esci", None))
    assert archivio.read_bytes().startswith(b"questo")   # nulla toccato


def test_copia_non_valida_non_tocca_nulla(qapp, tmp_path):
    from localfinance.app import controlla_archivio
    archivio = db.percorso_db()
    _con_copia(archivio)
    archivio.write_bytes(b"rotto" * 50)
    db.dimentica_preparazione()
    falsa = tmp_path / "falsa.zip"
    falsa.write_bytes(b"non zip")
    risposte = iter([("ripristina", falsa), ("esci", None)])
    from unittest import mock
    with mock.patch("localfinance.app.QMessageBox.warning") as avviso:
        assert not controlla_archivio(chiedi=lambda *a: next(risposte))
    assert avviso.called and archivio.read_bytes() == b"rotto" * 50
    assert not list(archivio.parent.glob("*-danneggiato-*.db"))


def test_archivio_vuoto_o_mancante_con_copie(qapp):
    from localfinance.app import controlla_archivio
    archivio = db.percorso_db()
    _con_copia(archivio)
    archivio.write_bytes(b"")
    db.dimentica_preparazione()
    assert recupero.diagnosi(archivio)[0] == recupero.VUOTO
    assert controlla_archivio(chiedi=lambda st, det, el: ("ripristina", el[0]))
    assert db.carica_posizioni()["ticker"].tolist() == ["VWCE.DE"]
    archivio.unlink()
    db.dimentica_preparazione()
    assert recupero.diagnosi(archivio)[0] == recupero.MANCANTE
    assert controlla_archivio(chiedi=lambda *a: ("continua", None))   # «Inizia senza dati»
    assert archivio.stat().st_size > 0 and db.carica_posizioni().empty


def test_primo_avvio_senza_copie_nessuna_domanda(qapp):
    from localfinance.app import controlla_archivio

    def chiedi(*a):
        raise AssertionError("non doveva chiedere")

    assert controlla_archivio(chiedi=chiedi)
    assert recupero.diagnosi(db.percorso_db()) == (None, "")


def test_copie_automatiche_non_salvano_un_archivio_vuoto_e_orologio_sbagliato(tmp_path):
    archivio = _archivio_con_dati(db.percorso_db())
    futuro = datetime.now() + timedelta(days=200)   # orologio sbagliato una volta
    assert copie.copia_automatica_se_serve(archivio, futuro) is not None
    vuoto = tmp_path / "vuoto" / "archivio.db"
    vuoto.parent.mkdir()
    vuoto.write_bytes(b"")
    assert copie.copia_automatica_se_serve(vuoto, None) is None


# ------------------------------------------------------------------ lavori in sottofondo

def test_ferma_tutti_ferma_i_lavori_e_trattiene_quelli_bloccati(qapp):
    from localfinance.lavori import Lavoro
    sblocca = threading.Event()

    def annullabile(avanzamento=None, annullato=None):
        while not annullato():
            sblocca.wait(0.01)

    def bloccato():
        sblocca.wait(10)

    buono = Lavoro(annullabile, con_avanzamento=True)
    cattivo = Lavoro(bloccato)
    buono.start()
    cattivo.start()
    assert set(Lavoro.attivi()) >= {buono, cattivo}
    assert not Lavoro.ferma_tutti(300)
    assert buono.isFinished() and cattivo in Lavoro._trattenuti and not Lavoro.attivi()
    sblocca.set()
    cattivo.wait(5000)
    Lavoro._trattenuti.remove(cattivo)


def test_chiusura_della_finestra_con_un_lavoro_in_corso(qapp, finestra):
    from localfinance.lavori import Lavoro

    def lungo(avanzamento=None, annullato=None):
        while not annullato():
            threading.Event().wait(0.01)

    lavoro = Lavoro(lungo, con_avanzamento=True, parent=finestra)
    lavoro.start()
    finestra.close()
    assert lavoro.isFinished() and not Lavoro.attivi()


def test_ripristino_e_cambio_cartella_aspettano_i_lavori(finestra, dialoghi):
    from localfinance.lavori import Lavoro
    fermo = threading.Event()
    lavoro = Lavoro(lambda: fermo.wait(10))
    lavoro.start()
    try:
        pagina = finestra.pagina_impostazioni
        assert not pagina.ripristina_copia()
        pagina.cambia_cartella()
        assert dialoghi.titoli("informa").count("Attendi un momento") == 2
        assert "apri_file" not in [n for n, _ in dialoghi.mostrati]   # nessuna scelta di file proposta
    finally:
        fermo.set()
        lavoro.wait(5000)
    assert not Lavoro.attivi()


# ------------------------------------------------------------------ aggiornamento dell'app

def test_esc_durante_lo_scaricamento_non_installa(qtbot, tmp_path):
    from localfinance.aggiornamenti_ui import DialogoAggiornamento
    from localfinance.preferenze import Preferenze
    from localfinance.servizi import aggiornamenti as agg
    r = agg.Rilascio(versione="99.0.0", note="", pubblicato="2026-12-22T10:00:00Z", url_setup="https://x",
                     nome_setup="setup.exe", dimensione=1)
    pronto = threading.Event()
    installati = []
    setup = tmp_path / "setup.exe"

    def scarica(rilascio, avanzamento=None, annullato=None):
        pronto.wait(5)
        setup.write_bytes(b"setup")
        return setup

    d = DialogoAggiornamento(r, Preferenze(str(tmp_path / "p.ini")), installa=installati.append, scarica=scarica)
    qtbot.addWidget(d)
    d.avvia()
    pronto.set()          # lo scaricamento finisce proprio mentre l'utente preme Esc
    d.reject()
    qtbot.wait(200)
    d._scaricato(setup)   # anche se il risultato arriva dopo, il Setup non parte
    assert installati == [] and d.esito == "dopo" and not setup.exists()


def test_sqlite_temporanei_messi_da_parte(tmp_path):
    archivio = tmp_path / "archivio.db"
    archivio.write_bytes(b"rotto")
    (tmp_path / "archivio.db-journal").write_bytes(b"j")
    da_parte = recupero.metti_da_parte(archivio)
    assert not archivio.exists() and not (tmp_path / "archivio.db-journal").exists()
    assert da_parte.exists() and Path(str(da_parte) + "-journal").exists()


# ------------------------------------------------------------------ casi trovati dal revisore indipendente

def test_archivio_occupato_non_viene_mai_messo_da_parte(qapp):
    import sqlite3
    from localfinance.app import controlla_archivio
    archivio = db.percorso_db()
    _con_copia(archivio)
    db.dimentica_preparazione()
    blocco = sqlite3.connect(archivio, timeout=0)
    blocco.execute("BEGIN EXCLUSIVE")   # un altro programma tiene l'archivio
    try:
        assert recupero.diagnosi(archivio)[0] == recupero.NON_RAGGIUNGIBILE
        viste = []
        assert not controlla_archivio(chiedi=lambda st, det, el: (viste.append(st), ("esci", None))[1])
        assert viste == [recupero.NON_RAGGIUNGIBILE]
    finally:
        blocco.rollback()
        blocco.close()
    assert not list(archivio.parent.glob("*-danneggiato-*"))
    # sbloccato: «Riprova» e si parte con i propri dati
    db.dimentica_preparazione()
    assert controlla_archivio(chiedi=lambda *a: ("di_nuovo", None))
    assert db.carica_posizioni()["ticker"].tolist() == ["VWCE.DE"]


def test_ripristino_che_fallisce_all_ultimo_passo_rimette_tutto(tmp_path, monkeypatch):
    archivio = tmp_path / "dati" / "archivio.db"
    copia = _con_copia(archivio)
    archivio.write_bytes(b"rotto" * 50)
    originale = recupero.os.replace

    def replace(a, b):
        if Path(a).parent != archivio.parent and Path(b) == archivio:   # dal provvisorio all'archivio
            raise PermissionError("bloccato dall'antivirus")
        return originale(a, b)

    monkeypatch.setattr(recupero.os, "replace", replace)
    monkeypatch.setattr(recupero.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        recupero.ripristina_da(copia, archivio)
    assert archivio.read_bytes() == b"rotto" * 50 and not list(archivio.parent.glob("*-danneggiato-*"))


def test_copia_con_password_tre_tentativi(qapp, tmp_path):
    from unittest import mock
    from localfinance.app import controlla_archivio
    archivio = db.percorso_db()
    _archivio_con_dati(archivio)
    cartella_copie = archivio.parent / "copie-automatiche"
    cartella_copie.mkdir()
    protetta = cartella_copie / "copia.zip"
    copie.crea(protetta, archivio, password="giusta123")
    archivio.write_bytes(b"rotto" * 50)
    db.dimentica_preparazione()
    domande = []
    risposte = iter(["no1", "no2", "giusta123"])

    def chiedi_password(domanda):
        domande.append(domanda)
        return next(risposte)

    with mock.patch("localfinance.app.QMessageBox.warning"):
        assert controlla_archivio(chiedi=lambda st, det, el: ("ripristina", el[0]), chiedi_password=chiedi_password)
    assert len(domande) == 3 and "errata" in domande[1] and "errata" in domande[2]
    assert db.carica_posizioni()["ticker"].tolist() == ["VWCE.DE"]


def test_annulla_durante_la_copia_di_sicurezza_non_installa(qtbot, tmp_path, monkeypatch):
    from localfinance import aggiornamenti_ui
    from localfinance.aggiornamenti_ui import DialogoAggiornamento
    from localfinance.preferenze import Preferenze
    from localfinance.servizi import aggiornamenti as agg
    r = agg.Rilascio(versione="99.0.0", note="", pubblicato="2026-12-22T10:00:00Z", url_setup="https://x",
                     nome_setup="setup.exe", dimensione=1)
    installati = []
    d = DialogoAggiornamento(r, Preferenze(str(tmp_path / "p.ini")), installa=installati.append,
                             scarica=lambda *a, **k: tmp_path / "setup.exe")
    qtbot.addWidget(d)

    def copia_lenta(*a, **k):
        d.reject()   # l'utente preme Esc mentre si fa la copia di sicurezza
        return None

    monkeypatch.setattr(aggiornamenti_ui, "copia_prima_di_aggiornare", copia_lenta)
    d._scaricato(tmp_path / "setup.exe")
    assert installati == [] and d.esito == "dopo"


def test_cartella_con_le_sole_copie_non_usa_la_sottocartella(tmp_path):
    vecchia = tmp_path / "Dati"
    (vecchia / "copie-automatiche").mkdir(parents=True)
    (vecchia / "copie-automatiche" / "copia-automatica-1.zip").write_bytes(b"z")
    assert cartella.cartella_per_i_dati(vecchia) == vecchia   # reinstallazione: si propongono le copie
