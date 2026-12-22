"""Tappa 2: archivio (versioni, codici unici), cartella dei dati, esportazione, copie, chiavi, versione 2, temi."""

import configparser
import sqlite3
import zipfile
from datetime import datetime, timedelta

import pandas as pd
import pytest

from finanza import db
from localfinance.servizi import cartella, chiavi, copie, esporta, versione2
from localfinance import temi

SEGRETO = "chiave-segretissima-1234567890"


# ----------------------------------------------------------------- aiuti

def _archivio_v1(p):
    c = sqlite3.connect(p)
    c.executescript("""
        CREATE TABLE posizioni (id INTEGER PRIMARY KEY AUTOINCREMENT, ticker TEXT NOT NULL, nome TEXT,
            tipo TEXT NOT NULL DEFAULT 'Azione', quantita REAL, prezzo_carico REAL, prezzo_attuale REAL,
            stop_pct REAL, massimo REAL);
        CREATE TABLE prezzi (ticker TEXT NOT NULL, data TEXT NOT NULL, chiusura REAL NOT NULL, PRIMARY KEY (ticker, data));
        CREATE TABLE impostazioni (chiave TEXT PRIMARY KEY, valore TEXT);
        INSERT INTO posizioni (ticker, nome, tipo, quantita, prezzo_carico) VALUES ('ENI.MI', 'Eni', 'Azione', 10, 12.5);
        INSERT INTO prezzi VALUES ('ENI.MI', '2024-01-02', 13.1);
    """)
    c.commit()
    c.close()


def _archivio_v2(p, token=SEGRETO):
    c = sqlite3.connect(p)
    c.executescript(db._SCHEMA)
    c.executescript(f"""
        INSERT INTO posizioni (ticker, nome, tipo, valuta, quantita, prezzo_carico) VALUES
            ('VWCE.DE', 'Vanguard All-World', 'PAC', 'EUR', 3, 100),
            ('AAPL', 'Apple', 'Azione', 'USD', 2, 150);
        INSERT INTO strumenti (ticker, nome, valuta, fonte) VALUES ('AAPL', 'Apple', 'USD', 'tiingo');
        INSERT INTO prezzi VALUES ('AAPL', '2024-01-02', 185.6), ('AAPL', '2024-01-03', 184.2);
        INSERT INTO serie_macro VALUES ('DFF', '2024-01-01', 5.33);
        INSERT INTO impostazioni VALUES ('tiingo_token', '{token}'), ('fred_key', 'fred-abc'),
                                        ('tasso_privo_rischio_pct', '3.5');
        PRAGMA user_version = 2;
    """)
    c.commit()
    c.close()


def _conto_e_movimento(percorso=None, importo_cent=-1250):
    ora = db.adesso()
    with db.connessione(percorso) as c:
        conto = db.nuovo_uuid()
        c.execute("INSERT INTO conti (uuid, nome, istituto, saldo_iniziale_cent, creato, modificato) "
                  "VALUES (?,?,?,?,?,?)", (conto, "Revolut", "Revolut", 100000, ora, ora))
        cat = c.execute("SELECT uuid FROM categorie WHERE nome = 'Alimentari'").fetchone()[0]
        c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, descrizione, categoria, creato, modificato) "
                  "VALUES (?,?,?,?,?,?,?,?)", (db.nuovo_uuid(), conto, "2026-11-20", importo_cent, "CONAD", cat, ora, ora))
        c.execute("INSERT INTO abbonamenti (uuid, nome, importo_cent, conto, creato, modificato) VALUES (?,?,?,?,?,?)",
                  (db.nuovo_uuid(), "Spotify", 1099, conto, ora, ora))
    return conto


# ------------------------------------------------------------- archivio

def test_archivio_nuovo_all_ultima_versione_con_categorie(tmp_path):
    p = tmp_path / "nuovo.db"
    with db.connessione(p) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == db.VERSIONE_SCHEMA >= 5
        assert c.execute("SELECT COUNT(*) FROM categorie").fetchone()[0] == len(db.CATEGORIE_PREDEFINITE)
        assert c.execute("SELECT COUNT(*) FROM registro_versioni").fetchone()[0] == db.VERSIONE_SCHEMA
    assert not list(tmp_path.glob("*prima-della*"))  # archivio nuovo: nessuna copia preventiva


def test_aggiornamento_dalla_versione_1_con_copia_preventiva(tmp_path):
    p = tmp_path / "vecchio.db"
    _archivio_v1(p)
    df = db.carica_posizioni(p, con_codice=True)
    assert df.loc[0, "ticker"] == "ENI.MI" and df.loc[0, "valuta"] == "EUR" and len(df.loc[0, "uuid"]) == 36
    copie_prima = list(tmp_path.glob(f"vecchio-prima-della-v{db.VERSIONE_SCHEMA}-*.db"))
    assert len(copie_prima) == 1
    assert db.versione_archivio(copie_prima[0]) == 0  # la copia è l'archivio originale
    assert db.versione_archivio(p) == db.VERSIONE_SCHEMA
    assert db.carica_prezzi("ENI.MI", p).iloc[0] == pytest.approx(13.1)


def test_aggiornamento_dalla_versione_2(tmp_path):
    p = tmp_path / "v2.db"
    _archivio_v2(p)
    df = db.carica_posizioni(p, con_codice=True)
    assert len(df) == 2 and df["uuid"].str.len().eq(36).all() and df["uuid"].nunique() == 2
    with db.connessione(p) as c:
        assert c.execute("SELECT COUNT(*) FROM movimenti").fetchone()[0] == 0


def test_archivio_piu_recente_rifiutato(tmp_path):
    p = tmp_path / "futuro.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE posizioni (id INTEGER)")
    c.execute("PRAGMA user_version = 99")
    c.commit()
    c.close()
    with pytest.raises(db.ArchivioPiuRecente):
        with db.connessione(p):
            pass


def test_codici_unici_e_date_di_modifica_stabili(tmp_path, monkeypatch):
    p = tmp_path / "a.db"
    df = pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10, "prezzo_carico": 12},
                       {"ticker": "AAPL", "quantita": 2, "prezzo_carico": 150, "valuta": "USD"}])
    monkeypatch.setattr(db, "adesso", lambda: "2026-11-01T10:00:00")
    db.salva_posizioni(df, p)
    prima = db.carica_posizioni(p, con_codice=True)
    monkeypatch.setattr(db, "adesso", lambda: "2026-11-02T10:00:00")
    modificato = prima.copy()
    modificato.loc[modificato["ticker"] == "AAPL", "quantita"] = 3
    nuovo = pd.concat([modificato, pd.DataFrame([{"ticker": "VWCE.DE", "quantita": 1}])], ignore_index=True)
    db.salva_posizioni(nuovo, p)
    with db.connessione(p) as c:
        righe = {r[0]: r[1:] for r in c.execute("SELECT ticker, uuid, creato, modificato FROM posizioni")}
    codici_prima = dict(zip(prima["ticker"], prima["uuid"]))
    assert righe["ENI.MI"] == (codici_prima["ENI.MI"], "2026-11-01T10:00:00", "2026-11-01T10:00:00")
    assert righe["AAPL"] == (codici_prima["AAPL"], "2026-11-01T10:00:00", "2026-11-02T10:00:00")
    assert righe["VWCE.DE"][1] == "2026-11-02T10:00:00" and righe["VWCE.DE"][0] not in codici_prima.values()
    # anche senza la colonna uuid il codice resta legato al simbolo
    db.salva_posizioni(db.carica_posizioni(p), p)
    assert db.carica_posizioni(p, con_codice=True).set_index("ticker")["uuid"]["ENI.MI"] == codici_prima["ENI.MI"]


def test_bilancio_importi_in_centesimi_e_collegamenti_controllati():
    _conto_e_movimento()
    with db.connessione() as c:
        assert c.execute("SELECT importo_cent FROM movimenti").fetchone()[0] == -1250
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("INSERT INTO movimenti (uuid, conto, data, importo_cent, creato, modificato) "
                      "VALUES ('x', 'conto-inesistente', '2026-01-01', 1, 'a', 'a')")


def test_verifica_integrita(tmp_path):
    with db.connessione():
        pass
    assert db.verifica_integrita() == "ok"
    rotto = tmp_path / "rotto.db"
    rotto.write_bytes(b"questo non e' un archivio" * 100)
    assert db.verifica_integrita(rotto) != "ok"


# ------------------------------------------------------- cartella dei dati

def _cartella_piena(base):
    base.mkdir(parents=True)
    with db.connessione(base / "archivio.db"):
        pass
    (base / "copie-automatiche").mkdir()
    (base / "copie-automatiche" / "copia-automatica-1.zip").write_bytes(b"x" * 1000)
    return base


def test_sposta_cartella_verificata(tmp_path):
    vecchia = _cartella_piena(tmp_path / "vecchia")
    versione = db.versione_archivio(vecchia / "archivio.db")
    nuova = tmp_path / "altrove" / "Dati"
    passi = []
    assert cartella.sposta(vecchia, nuova, lambda i, n: passi.append((i, n))) == 2
    # l'archivio è copiato con l'API di copia di SQLite: stesso contenuto, verificato
    assert db.verifica_integrita(nuova / "archivio.db") == "ok"
    assert db.versione_archivio(nuova / "archivio.db") == versione
    assert (nuova / "copie-automatiche" / "copia-automatica-1.zip").exists()
    assert not vecchia.exists() and passi[-1] == (2, 2)


def test_sposta_cartella_errore_a_meta_non_perde_nulla(tmp_path, monkeypatch):
    vecchia = _cartella_piena(tmp_path / "vecchia")
    nuova = tmp_path / "nuova"
    originale = cartella.shutil.copy2
    chiamate = []

    def copia_che_si_rompe(a, b):
        chiamate.append(a)
        if len(chiamate) == 1:   # la copia automatica, dopo l'archivio già copiato
            raise OSError("disco pieno")
        return originale(a, b)

    monkeypatch.setattr(cartella.shutil, "copy2", copia_che_si_rompe)
    with pytest.raises(cartella.ErroreCartella, match="rimasti dove erano"):
        cartella.sposta(vecchia, nuova)
    assert (vecchia / "archivio.db").exists() and (vecchia / "copie-automatiche" / "copia-automatica-1.zip").exists()
    assert not nuova.exists() or not any(nuova.rglob("*.*"))


def test_sposta_cartella_rifiuti(tmp_path):
    vecchia = _cartella_piena(tmp_path / "vecchia")
    with pytest.raises(cartella.ErroreCartella, match="uguale"):
        cartella.sposta(vecchia, vecchia)
    with pytest.raises(cartella.ErroreCartella, match="dentro"):
        cartella.sposta(vecchia, vecchia / "sotto")
    occupata = _cartella_piena(tmp_path / "occupata")
    with pytest.raises(cartella.ErroreCartella, match="contiene già"):
        cartella.sposta(vecchia, occupata)


def test_stato_e_predefinita(tmp_path):
    assert cartella.stato(None) == "mancante"
    assert cartella.stato(tmp_path / "non-esiste") == "mancante"
    assert cartella.stato(tmp_path) == "ok"
    assert str(tmp_path) in str(cartella.cartella_predefinita())  # LOCALAPPDATA/XDG dei test
    assert cartella.cartella_predefinita().parts[-2:] == ("Local Finance", "Dati")


# ------------------------------------------------------------ esportazione

def test_esporta_excel_leggibile_e_senza_chiavi(tmp_path):
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10, "prezzo_carico": 12.5}]))
    db.scrivi_impostazione("tiingo_token", SEGRETO)
    db.scrivi_impostazione("stop_predefinito", "15")
    _conto_e_movimento()
    dest = tmp_path / "export.xlsx"
    conteggi = esporta.esporta_excel(dest)
    assert conteggi["Posizioni"] == 1 and conteggi["Movimenti"] == 1
    fogli = pd.read_excel(dest, sheet_name=None)
    assert list(fogli)[:4] == ["Leggimi", "Posizioni", "Operazioni", "Strumenti"]
    assert {"Conti", "Movimenti", "Abbonamenti", "Categorie", "Simulazioni"} <= set(fogli)
    mov = fogli["Movimenti"]
    assert mov.loc[0, "Importo"] == pytest.approx(-12.5) and mov.loc[0, "Conto"] == "Revolut"
    assert mov.loc[0, "Categoria"] == "Alimentari"
    assert fogli["Abbonamenti"].loc[0, "Importo"] == pytest.approx(10.99)
    assert "uuid" not in " ".join(c for df in fogli.values() for c in map(str, df.columns))
    tutto = " ".join(df.astype(str).to_string() for df in fogli.values())
    assert SEGRETO not in tutto and "tiingo_token" not in tutto and "stop_predefinito" in tutto
    assert not (tmp_path / "export.xlsx.parziale").exists()


def test_esporta_csv_per_excel_italiano(tmp_path):
    _conto_e_movimento()
    dest = tmp_path / "export.zip"
    esporta.esporta_csv(dest)
    with zipfile.ZipFile(dest) as z:
        nomi = set(z.namelist())
        assert {"leggimi.csv", "posizioni.csv", "movimenti.csv", "serie-macro.csv"} <= nomi
        testo = z.read("movimenti.csv").decode("utf-8")
    assert testo.startswith("\ufeff") and "Data;Conto;Importo" in testo and "-12,5" in testo


# --------------------------------------------------------- copie di sicurezza

def _preferenze(p, cartella_dati="C:/Dati"):
    p.write_text(f"[aspetto]\ntema=A\ncolore=#A78BFA\n\n[dati]\ncartella={cartella_dati}\n\n"
                 "[finestra]\nsezione=analisi\n", encoding="utf-8")
    return p


def test_copia_e_ripristino_senza_password(tmp_path, cassaforte):
    chiavi.salva("tiingo", SEGRETO)
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    _conto_e_movimento()
    archivio = db.percorso_db()
    pref = _preferenze(tmp_path / "pref.ini")
    file = tmp_path / "copia.zip"
    scheda = copie.crea(file, archivio, pref)
    assert scheda.conteggi["posizioni"] == 1 and scheda.conteggi["movimenti"] == 1 and not scheda.protetta
    with zipfile.ZipFile(file) as z:
        assert set(z.namelist()) == {"archivio.db", "preferenze.ini", "contenuto.json"}
        pref_copiate = z.read("preferenze.ini").decode()
        assert "[dati]" not in pref_copiate and "tema = A" in pref_copiate
        assert all(SEGRETO.encode() not in z.read(n) for n in z.namelist())
    # i dati cambiano, poi si ripristina
    db.salva_posizioni(pd.DataFrame([{"ticker": "AAPL", "quantita": 1}]))
    pref.write_text("[aspetto]\ntema=B\n\n[dati]\ncartella=D:/Nuova\n", encoding="utf-8")
    letta = copie.leggi_scheda(file)
    assert letta.conteggi == scheda.conteggi and "alle" in letta.creata_leggibile
    _, salvataggio = copie.ripristina(file, archivio, file_preferenze=pref)
    assert db.carica_posizioni()["ticker"].tolist() == ["ENI.MI"]
    assert salvataggio.exists() and "prima-del-ripristino" in salvataggio.name
    assert db.carica_posizioni(salvataggio)["ticker"].tolist() == ["AAPL"]  # i dati di prima sono salvi
    cp = configparser.ConfigParser()
    cp.read(pref, encoding="utf-8")
    assert cp["aspetto"]["tema"] == "A" and cp["dati"]["cartella"] == "D:/Nuova"  # la cartella resta quella locale


def test_copia_con_password(tmp_path):
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    file = tmp_path / "protetta.zip"
    copie.crea(file, db.percorso_db(), password="segreta123")
    with pytest.raises(copie.PasswordRichiesta):
        copie.leggi_scheda(file)
    with pytest.raises(copie.PasswordErrata):
        copie.leggi_scheda(file, "sbagliata")
    assert copie.leggi_scheda(file, "segreta123").protetta
    with zipfile.ZipFile(file) as z:  # senza password il contenuto non si legge
        with pytest.raises(RuntimeError):
            z.read("archivio.db")
    db.salva_posizioni(pd.DataFrame([{"ticker": "AAPL", "quantita": 1}]))
    with pytest.raises(copie.PasswordErrata):
        copie.ripristina(file, db.percorso_db(), "sbagliata")
    assert db.carica_posizioni()["ticker"].tolist() == ["AAPL"]
    copie.ripristina(file, db.percorso_db(), "segreta123")
    assert db.carica_posizioni()["ticker"].tolist() == ["ENI.MI"]


def test_copia_danneggiata_non_tocca_i_dati(tmp_path):
    db.salva_posizioni(pd.DataFrame([{"ticker": "ENI.MI", "quantita": 10}]))
    buona = tmp_path / "buona.zip"
    copie.crea(buona, db.percorso_db())
    rotta = tmp_path / "rotta.zip"
    with zipfile.ZipFile(buona) as zin, zipfile.ZipFile(rotta, "w") as zout:
        for n in zin.namelist():
            dati = zin.read(n)
            zout.writestr(n, dati[:2000] + b"\xff" * 50 + dati[2050:] if n == "archivio.db" else dati)
    db.salva_posizioni(pd.DataFrame([{"ticker": "AAPL", "quantita": 1}]))
    with pytest.raises(copie.ErroreCopia, match="danneggiata"):
        copie.ripristina(rotta, db.percorso_db())
    assert db.carica_posizioni()["ticker"].tolist() == ["AAPL"]
    falso = tmp_path / "falso.zip"
    falso.write_bytes(b"non sono uno zip")
    with pytest.raises(copie.ErroreCopia, match="non è"):
        copie.leggi_scheda(falso)


def test_copia_di_versione_futura_rifiutata(tmp_path, monkeypatch):
    file = tmp_path / "futura.zip"
    copie.crea(file, db.percorso_db())
    monkeypatch.setattr(db, "VERSIONE_SCHEMA", db.VERSIONE_SCHEMA - 1)
    with pytest.raises(copie.ErroreCopia, match="più recente"):
        copie.ripristina(file, db.percorso_db())


def test_copie_automatiche_settimanali_ne_tiene_cinque(tmp_path):
    archivio = db.percorso_db()
    with db.connessione():
        pass
    inizio = datetime(2026, 1, 1, 12, 0)
    prima = copie.copia_automatica_se_serve(archivio, None, adesso=inizio)
    assert prima and prima.parent.name == "copie-automatiche"
    assert copie.copia_automatica_se_serve(archivio, inizio, adesso=inizio + timedelta(days=3)) is None
    ultima = inizio
    for settimana in range(1, 8):
        quando = inizio + timedelta(days=7 * settimana)
        assert copie.copia_automatica_se_serve(archivio, ultima, adesso=quando)
        ultima = quando
    elenco = copie.copie_automatiche(archivio)
    assert len(elenco) == 5 and elenco[-1].name.startswith("copia-automatica-2026-02-19")
    assert copie.copia_automatica_se_serve(tmp_path / "non-esiste.db", None) is None


# ------------------------------------------------------------------- chiavi

def test_chiavi_nella_cassaforte(cassaforte):
    assert chiavi.disponibile()
    assert chiavi.leggi("tiingo") is None
    chiavi.salva("tiingo", "  " + SEGRETO + " ")
    assert chiavi.leggi("tiingo") == SEGRETO
    assert cassaforte.dati[("Local Finance", "tiingo")] == SEGRETO
    assert chiavi.presenti()["tiingo"] and not chiavi.presenti()["fred"]
    assert chiavi.mascherata(SEGRETO).endswith("7890") and SEGRETO[:6] not in chiavi.mascherata(SEGRETO)
    chiavi.salva("tiingo", "")  # vuota = elimina
    assert chiavi.leggi("tiingo") is None
    chiavi.elimina("fred")  # eliminare una chiave assente non è un errore
    assert {f.chiave for f in chiavi.FONTI} == {"tiingo", "stooq", "fred", "alpha_vantage", "eodhd", "sec_contatto"}


# --------------------------------------------------------------- versione 2

def test_importa_dalla_versione_2(tmp_path):
    v2 = tmp_path / "finanza.db"
    _archivio_v2(v2)
    db.salva_posizioni(pd.DataFrame([{"ticker": "AAPL", "tipo": "Azione", "quantita": 99}]))
    esito = versione2.importa(v2)
    assert esito["posizioni"] == 1 and esito["prezzi"] == 2 and esito["strumenti"] == 1
    assert esito["chiavi"] == 2 and esito["serie_macro"] == 1
    pos = db.carica_posizioni().set_index("ticker")
    assert pos.loc["AAPL", "quantita"] == 99  # la posizione esistente non viene toccata
    assert pos.loc["VWCE.DE", "tipo"] == "PAC"
    assert chiavi.leggi("tiingo") == SEGRETO and chiavi.leggi("fred") == "fred-abc"
    assert db.leggi_impostazione("tiingo_token") is None and db.leggi_impostazione("fred_key") is None
    assert db.leggi_impostazione("tasso_privo_rischio_pct") == "3.5"
    # una seconda importazione non duplica nulla
    assert versione2.importa(v2)["posizioni"] == 0
    assert len(db.carica_posizioni()) == 2
    assert db.versione_archivio(v2) == 2  # l'originale resta com'era


def test_importa_versione_2_file_non_valido(tmp_path):
    f = tmp_path / "x.db"
    f.write_bytes(b"niente")
    with pytest.raises(versione2.ErroreVersione2):
        versione2.importa(f)
    with pytest.raises(versione2.ErroreVersione2):
        versione2.importa(tmp_path / "assente.db")


# -------------------------------------------------------------------- temi

def test_contrasto_e_leggibilita():
    assert temi.contrasto("#000000", "#FFFFFF") == pytest.approx(21, rel=1e-3)
    assert temi.testo_sopra("#60A5FA") == "#0B0F14" and temi.testo_sopra("#1E3A8A") == "#F8FAFC"
    scuro = "#1F2937"
    ok, rapporto = temi.valuta_leggibilita(scuro, "blu_notte")
    assert not ok and rapporto < 3
    corretto = temi.correggi_leggibilita(scuro, temi.SFONDI["blu_notte"].superficie)
    assert temi.valuta_leggibilita(corretto, "blu_notte")[0]
    for _, colore in temi.COLORI_PRINCIPALI:  # i colori proposti sono tutti leggibili su tutti gli sfondi
        for sfondo in temi.SFONDI:
            assert temi.valuta_leggibilita(colore, sfondo)[0], (colore, sfondo)


def test_tema_personalizzato_e_daltonici():
    t = temi.tema_personalizzato("#a78bfa", "nero")
    assert t.chiave == "P" and t.principale == "#A78BFA" and t.sfondo == temi.SFONDI["nero"].sfondo
    assert temi.tema_personalizzato("rosso", "inesistente").principale == temi.COLORE_PREDEFINITO
    d = temi.con_daltonici(t)
    assert (d.verde, d.rosso, d.giallo) == ("#56B4E9", "#E69F00", "#F0E442")
    assert temi.simile_a_significato("#EAB308") == "giallo"
    assert temi.simile_a_significato("#A78BFA") is None
    qss = temi.foglio_di_stile(t, 1.2, "a/su.svg", "a/giu.svg")
    assert "12.6pt" in qss and 'url("a/giu.svg")' in qss


def test_preferenze_nuove(tmp_path):
    from localfinance.preferenze import Preferenze
    p = Preferenze(str(tmp_path / "p.ini"))
    assert p.colore_personalizzato == temi.COLORE_PREDEFINITO and p.sfondo_personalizzato == "blu_notte"
    assert not p.daltonici and p.dimensione_testo == "normale" and p.copie_automatiche
    assert p.cartella_dati is None and p.ultima_copia_automatica is None
    p.tema = "P"
    p.colore_personalizzato = "non valido"
    p.dimensione_testo = "enorme"
    p.cartella_dati = tmp_path
    p.ultima_copia_automatica = datetime(2026, 11, 25, 9, 30)
    assert p.tema == "P" and p.colore_personalizzato == temi.COLORE_PREDEFINITO
    assert p.dimensione_testo == "normale" and p.cartella_dati == tmp_path
    assert p.ultima_copia_automatica == datetime(2026, 11, 25, 9, 30)
    p.ripristina_aspetto()
    assert p.tema == "B"
