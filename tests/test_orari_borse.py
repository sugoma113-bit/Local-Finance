"""Tappa G: orari delle borse, chiusura del giorno e Mercati mai vuota (come le app di trading)."""

from datetime import date, datetime, timedelta, timezone

import pandas as pd

from finanza import dati, mercato
from finanza import orari_borse as o


def utc(*a) -> datetime:
    return datetime(*a, tzinfo=timezone.utc)


# ------------------------------------------------------------------ orari

def test_sera_del_23_dicembre_2026():
    adesso = utc(2026, 12, 23, 18, 30)            # 19:30 a Roma
    mi, de, pa, lo, ny = (o.stato(s, adesso) for s in (".MI", ".DE", ".PA", ".L", ""))
    assert not mi.aperta and mi.riapre == datetime(2026, 12, 28, 9, 0)      # 24, 25 e 26 chiusa
    assert o.frase(mi, adesso) == "Milano chiusa · riapre lun 28/12 alle 9:00"
    assert de.riapre == datetime(2026, 12, 28, 9, 0)
    assert pa.riapre == datetime(2026, 12, 24, 9, 0)                        # Euronext aperta la vigilia
    assert o.orario(o.SEDI[".PA"], date(2026, 12, 24))[1].strftime("%H:%M") == "14:05"
    assert lo.riapre == datetime(2026, 12, 24, 9, 0)                        # 8:00 a Londra
    assert ny.aperta and ny.chiude == datetime(2026, 12, 23, 22, 0)
    assert o.frase(ny, adesso) == "New York aperta · chiude alle 22:00"
    assert mi.ultima_seduta == date(2026, 12, 23) and ny.ultima_seduta == date(2026, 12, 22)


def test_londra_boxing_day_spostato():
    assert not o.e_seduta(o.SEDI[".L"], date(2026, 12, 28))             # Santo Stefano di sabato → lunedì
    assert o.e_seduta(o.SEDI[".MI"], date(2026, 12, 28))


def test_ora_legale_diversa_fra_europa_e_stati_uniti():
    # dall'8 al 29 marzo 2026 New York è già in ora legale e l'Europa no: apre alle 14:30 italiane
    s = o.stato("", utc(2026, 3, 10, 12, 0))
    assert not s.aperta and s.riapre == datetime(2026, 3, 10, 14, 30)
    s = o.stato("", utc(2026, 4, 14, 12, 0))
    assert s.riapre == datetime(2026, 4, 14, 15, 30)
    assert o.locale("europa", utc(2026, 3, 29, 0, 59)).hour == 1
    assert o.locale("europa", utc(2026, 3, 29, 1, 0)).hour == 3


def test_pasqua_e_festivita_usa_2026():
    assert o.pasqua(2026) == date(2026, 4, 5) and o.pasqua(2027) == date(2027, 3, 28)
    for s in (".MI", ".DE", ".PA", ".L", ""):
        assert not o.e_seduta(o.SEDI[s], date(2026, 4, 3))                 # Venerdì Santo
    assert not o.e_seduta(o.SEDI[".MI"], date(2026, 4, 6)) and o.e_seduta(o.SEDI[""], date(2026, 4, 6))
    us = o.SEDI[""]
    assert not o.e_seduta(us, date(2026, 7, 3))                            # 4 luglio di sabato → venerdì
    assert not o.e_seduta(us, date(2026, 6, 19)) and not o.e_seduta(us, date(2026, 11, 26))
    assert o.orario(us, date(2026, 11, 27))[1].hour == 13                  # dopo il Ringraziamento
    assert o.e_seduta(us, date(2027, 12, 31))                              # Capodanno 2028 di sabato: aperta


def test_calendario_stimato_fuori_dagli_anni_noti():
    assert not o.stato(".MI", utc(2026, 6, 10, 10, 0)).stimato
    assert o.stato(".MI", utc(2030, 6, 10, 10, 0)).stimato
    assert o.stato(".SW", utc(2026, 6, 10, 10, 0)).stimato


def test_ultima_seduta_con_il_margine():
    assert o.ultima_seduta_conclusa(".MI", utc(2026, 12, 22, 16, 45)) == date(2026, 12, 21)   # 17:45: non ancora
    assert o.ultima_seduta_conclusa(".MI", utc(2026, 12, 22, 17, 30)) == date(2026, 12, 22)
    assert o.ultima_seduta_conclusa(".MI", utc(2026, 12, 27, 12, 0)) == date(2026, 12, 23)   # domenica


# ------------------------------------------------------------------ chiusura del giorno e controllo orario

def _chiusure(fine: str, n: int = 8, valore: float = 100.0) -> pd.DataFrame:
    idx = pd.bdate_range(end=fine, periods=n)
    return pd.DataFrame({"chiusura": [valore + i for i in range(n)]}, index=idx)


def test_chiusura_di_oggi_solo_a_seduta_conclusa(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"])
    monkeypatch.setattr(dati, "SCARICATORI", {**dati.SCARICATORI,
                                              "stooq": lambda t, inizio, percorso: _chiusure("2026-12-22")})
    # 22/12 alle 15:00 italiane: la riga di oggi è provvisoria e resta fuori
    mercato.aggiorna(adesso=utc(2026, 12, 22, 14, 0), oggi=date(2026, 12, 22))
    assert mercato.riga("ENI.MI")["data"] == date(2026, 12, 21)
    # alle 19:00 Milano ha chiuso: la chiusura del 22 arriva
    mercato.aggiorna(adesso=utc(2026, 12, 22, 18, 0), oggi=date(2026, 12, 22))
    assert mercato.riga("ENI.MI")["data"] == date(2026, 12, 22)
    assert mercato.riga("ENI.MI")["etichetta"] in ("Chiusura del 22/12", "Chiusura di oggi")
    # New York non ha ancora chiuso: AAPL resta al 21
    assert mercato.riga("AAPL")["data"] == date(2026, 12, 21)


def test_controllo_al_massimo_una_volta_all_ora(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"])
    fatti = []
    monkeypatch.setattr(mercato, "scarica_quotazioni",
                        lambda t, oggi=None, percorso=None, includi_oggi=False:
                        fatti.append(t) or {"ticker": t, "stato": "errore", "errore": "rete"})
    ora = utc(2026, 12, 22, 18, 0)
    assert mercato.serve_aggiornare(adesso=ora)
    mercato.aggiorna(adesso=ora)
    assert not mercato.serve_aggiornare(adesso=ora + timedelta(minutes=30))     # niente prima di un'ora
    assert mercato.serve_aggiornare(adesso=ora + timedelta(minutes=61))
    assert mercato.serve_aggiornare(adesso=ora + timedelta(minutes=5), forza=True)
    assert mercato.ultimo_esito()["errori"] == len(fatti)


def test_niente_scaricamenti_se_le_chiusure_ci_sono_gia(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"])
    for t in mercato.da_seguire():
        mercato.salva_quotazioni(t, _chiusure("2026-12-24")["chiusura"])   # New York ha seduta il 24
    # sabato 26/12: l'ultima seduta di tutte le borse è già salvata
    assert not mercato.serve_aggiornare(adesso=utc(2026, 12, 26, 12, 0), forza=True)


def test_dopo_troppi_tentativi_si_aspetta_la_seduta_dopo(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["stooq"])
    monkeypatch.setattr(mercato, "scarica_quotazioni",
                        lambda t, oggi=None, percorso=None, includi_oggi=False: {"ticker": t, "stato": "ok"})
    ora = utc(2026, 12, 22, 18, 0)
    for i in range(mercato.TENTATIVI_PER_SEDUTA):
        mercato.aggiorna(adesso=ora + timedelta(hours=i))
    assert "ENI.MI" not in [t for t, _ in mercato._da_scaricare(adesso=ora + timedelta(hours=7))]


def test_fonti_mancanti_per_borsa(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None:
                        [] if t.endswith((".MI", ".PA", ".AS")) else ["stooq"])
    mancano = mercato.fonti_mancanti()
    assert set(mancano) == {"Milano", "Parigi", "Amsterdam"} and sum(mancano.values()) == 14
    r = mercato.riga("ENI.MI")
    assert r["prezzo"] is None and "Nessuna fonte di prezzi" in r["motivo_vuoto"]


# ------------------------------------------------------------------ pagina

def _finestra(qtbot, tmp_path):
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    return f


def test_pagina_mai_vuota_e_attiva_yahoo(qtbot, tmp_path, monkeypatch):
    f = _finestra(qtbot, tmp_path)
    pm = f.pagina_mercati
    pm.scegli_scheda("home")
    assert not pm.riquadro_fonti.isHidden()
    assert "Nessuna fonte" in pm.lista_principali.righe[0].sotto.testo_pieno()
    forzati = []
    monkeypatch.setattr(type(f), "aggiorna_quotazioni_se_serve", lambda self, forza=False: forzati.append(forza))
    pm.pulsante_yahoo.click()
    assert dati.yahoo_attivo() and forzati == [True]
    assert pm.riquadro_fonti.isHidden()
    assert f.pagina_impostazioni.casella_yahoo.isChecked()
    f.close()


def test_banner_delle_borse(qtbot, tmp_path):
    f = _finestra(qtbot, tmp_path)
    pm = f.pagina_mercati
    pm.aggiorna_borse()
    testo = pm.borse.text()
    assert "Milano" in testo and "New York" in testo and ("riapre" in testo or "chiude" in testo)
    assert pm._orologio.interval() == 1000
    f.close()


def test_righe_con_la_data_della_chiusura(qtbot, tmp_path):
    mercato.salva_quotazioni("ENI.MI", _chiusure("2026-12-22")["chiusura"])
    f = _finestra(qtbot, tmp_path)
    pm = f.pagina_mercati
    pm.aggiorna_home()
    riga = next(r for r in pm.lista_principali.righe if r.r["ticker"] == "ENI.MI")
    assert "Chiusura del 22/12" in riga.sotto.testo_pieno()
    f.close()


def test_fonti_cambiate_riempie_mercati(qtbot, tmp_path, monkeypatch):
    f = _finestra(qtbot, tmp_path)
    forzati = []
    monkeypatch.setattr(type(f), "aggiorna_quotazioni_se_serve", lambda self, forza=False: forzati.append(forza))
    f.pagina_impostazioni.fontiCambiate.emit()
    assert forzati == [True]
    f.close()


def test_connessione_tornata_riprova(qtbot, tmp_path, monkeypatch):
    f = _finestra(qtbot, tmp_path)
    f.show()
    forzati = []
    monkeypatch.setattr(type(f), "aggiorna_quotazioni_se_serve", lambda self, forza=False: forzati.append(forza))
    f._connessione_cambiata(False)
    f._connessione_cambiata(True)
    assert forzati == [True]
    f.close()


def test_milano_vigilia_2027_aperta_e_xetra_2027_stimato():
    assert not o.e_seduta(o.SEDI[".MI"], date(2026, 12, 24))
    assert o.e_seduta(o.SEDI[".MI"], date(2027, 12, 24)) and o.e_seduta(o.SEDI[".MI"], date(2027, 12, 31))
    assert o.stato(".DE", utc(2027, 6, 9, 10, 0)).stimato
    assert not o.stato(".MI", utc(2027, 6, 9, 10, 0)).stimato


def test_mercati_usa_al_massimo_meta_della_quota(monkeypatch):
    monkeypatch.setattr(dati, "catena", lambda t, percorso=None, preferita=None: ["yahoo"])
    chiamate = []

    def finto(fonte, ticker, inizio, oggi, percorso, includi_oggi=False):
        chiamate.append(ticker)
        return _chiusure("2026-12-21")
    monkeypatch.setattr(dati, "_scarica", finto)
    from finanza import db
    db.conta_richiesta(mercato.PREFISSO_QUOTA + "yahoo", quante=149)
    e1 = mercato.scarica_quotazioni("AAPL")
    e2 = mercato.scarica_quotazioni("MSFT")
    assert e1["stato"] == "ok" and e2["stato"] == "errore" and "quota" in e2["errore"]
    assert chiamate == ["AAPL"]


def test_tentativi_forzati_automatici_ogni_15_minuti(qtbot, tmp_path, monkeypatch):
    f = _finestra(qtbot, tmp_path)
    f.show()
    forzati = []
    monkeypatch.setattr(type(f), "aggiorna_quotazioni_se_serve", lambda self, forza=False: forzati.append(forza))
    for _ in range(3):
        f._connessione_cambiata(False)
        f._connessione_cambiata(True)
    f.pagina_impostazioni.fontiCambiate.emit()
    assert forzati == [True]
    f.close()
