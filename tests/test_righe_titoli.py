"""Tappa J: righe dei titoli leggibili e riconoscibili (simbolo colorato, testi più grandi) e classificazione."""

from datetime import date

import pytest

from finanza import mercato, settori
from finanza.operazioni import categoria


@pytest.mark.parametrize("tipo, nome, ticker, attesa", [
    ("Azione", "Netflix", "NFLX", "Azioni"),
    (None, "Netflix Inc", None, "Altro"),               # non più «ETF e fondi» (n-etf-lix)
    ("Azione", "Goldman Sachs", "GS", "Azioni"),
    (None, "Goldman Sachs", None, "Altro"),             # non più «Materie prime»
    (None, "Corona", None, "Altro"),
    (None, "", "BTC-EUR", "Cripto"),                   # prima «Altro»: Pianifica era troppo ottimista
    ("ETF", "iShares Core Euro Govt Bond", "EUNH.DE", "Obbligazioni"),
    ("ETF", "Xtrackers Physical Gold ETC", None, "Materie prime"),
    ("ETF", "21Shares Bitcoin ETP", None, "Cripto"),
    ("ETF", "Vanguard FTSE All-World", "VWCE.DE", "ETF e fondi"),
    ("ETC", "Xetra-Gold", "4GLD.DE", "Materie prime"),
])
def test_categoria_a_parole_intere(tipo, nome, ticker, attesa):
    assert categoria(tipo, nome, ticker) == attesa


def test_pianifica_bitcoin_prudente():
    from finanza import db, pianifica
    db.registra_strumento("BTC-EUR", fonte="csv", valuta="EUR")
    assert pianifica._categoria("BTC-EUR") == "Cripto"
    assert pianifica.RENDIMENTI_PRUDENTI["Cripto"] == 0.0


def test_ogni_titolo_principale_ha_un_gruppo():
    for t in mercato.PRINCIPALI:
        g = settori.gruppo(t.ticker, t.tipo, t.nome)
        assert g is not None, t.ticker
        assert g.quadrato == (t.tipo == "ETF"), t.ticker
    assert settori.etichetta(settori.gruppo("4GLD.DE")) == "Oro (ETC)"


def test_titoli_fuori_lista_mai_indovinati():
    assert settori.gruppo("XYZ.MI", "Azione", "Società Qualsiasi") is None
    assert settori.gruppo("BTC-EUR").nome == "Cripto"
    assert settori.gruppo("ABC.DE", "ETF", "iShares Euro Govt Bond").nome == "ETF obbligazionario"
    assert settori.gruppo("ABC.DE", None, "Fondo bilanciato") is None


def test_colori_lontani_da_guadagno_perdita_e_avvisi():
    def rgb(h):
        return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))

    def distanza(a, b):
        return sum((x - y) ** 2 for x, y in zip(rgb(a), rgb(b))) ** 0.5
    riservati = ["#22C55E", "#EF4444", "#FACC15", "#56B4E9", "#E69F00", "#4ADE80", "#F87171"]
    for g in settori.GRUPPI.values():
        assert min(distanza(g.colore, r) for r in riservati) > 60, g.nome
        # lettere scure leggibili sul fondo (contrasto WCAG ≥ 4,5)
        lum = [((c / 255) / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4) for c in rgb(g.colore)]
        l1 = 0.2126 * lum[0] + 0.7152 * lum[1] + 0.0722 * lum[2]
        assert (l1 + 0.05) / (0.0066 + 0.05) >= 7, g.nome


@pytest.mark.parametrize("ticker, nome, attese", [
    ("ENI.MI", "Eni", "ENI"), ("ENEL.MI", "Enel", "ENEL"), ("ISP.MI", "Intesa Sanpaolo", "ISP"),
    ("STLAM.MI", "Stellantis", "STL"), ("V", "Visa", "V"), ("BTC-EUR", "", "BTC"),
    (None, "Intesa Sanpaolo", "IS"), ("IE00BK5BQT80", "Vanguard FTSE All-World", "VF"),
])
def test_lettere_del_simbolo(ticker, nome, attese):
    assert settori.lettere(ticker, nome) == attese


def _riga(ticker, nome, tipo="Azione", data=date(2026, 12, 22)):
    return {"ticker": ticker, "nome": nome, "tipo": tipo, "valuta": "EUR", "prezzo": 10.0, "data": data,
            "oggi": 0.01, "settimana": 0.02, "etichetta": f"Chiusura del {data:%d/%m}", "motivo_vuoto": ""}


def test_data_una_volta_in_testa_e_riga_piu_grande(qtbot):
    from PySide6.QtWidgets import QApplication

    from localfinance.lista_titoli import ListaTitoli
    l = ListaTitoli()
    qtbot.addWidget(l)
    righe = [_riga("ENI.MI", "Eni"), _riga("ENEL.MI", "Enel"), _riga("ISP.MI", "Intesa", data=date(2026, 12, 21))]
    l.mostra(righe)
    assert l.intestazione is not None and "Chiusure del 22/12" in l.intestazione.text()
    assert "Chiusura" not in l.righe[0].sotto.testo_pieno()
    assert "Chiusura del 21/12" in l.righe[2].sotto.testo_pieno()
    assert "Energia" in l.righe[0].sotto.testo_pieno()
    l.resize(700, 400)
    l.show()
    QApplication.processEvents()
    assert l.righe[0].height() >= 54
    assert l.righe[0].nome.font().pointSizeF() > QApplication.font().pointSizeF() * 1.2
    assert l.righe[0].simbolo.lettere == "ENI" and not l.righe[0].simbolo.quadrato


def test_nome_lunghissimo_accorciato_senza_allargare(qtbot):
    from PySide6.QtWidgets import QApplication

    from localfinance.lista_titoli import ListaTitoli
    l = ListaTitoli()
    qtbot.addWidget(l)
    lungo = "Società per Azioni dal Nome Lunghissimo e Davvero Impossibile da Leggere Tutto in una Riga Sola"
    l.mostra([_riga("ZZZ.MI", lungo)])
    l.resize(420, 120)
    l.show()
    QApplication.processEvents()
    riga = l.righe[0]
    assert riga.nome.text().endswith("…") and riga.nome.testo_pieno() == lungo
    assert riga.width() <= 420
    assert riga.prezzo.geometry().right() <= riga.width()


def test_preferiti_oltre_dieci_con_mostra_tutti(qtbot):
    from localfinance.lista_titoli import ListaTitoli
    l = ListaTitoli(limite=10)
    qtbot.addWidget(l)
    l.mostra([_riga(f"T{i}.MI", f"Titolo {i}") for i in range(14)])
    assert len(l.righe) == 10 and l.pulsante_tutti.text() == "Mostra tutti (14)"
    l.pulsante_tutti.click()
    assert len(l.righe) == 14 and l.pulsante_tutti.text() == "Mostra meno"


def test_testo_grande_ingrandisce_le_righe(qtbot):
    from PySide6.QtWidgets import QApplication

    from localfinance.lista_titoli import RigaTitolo
    app = QApplication.instance()
    originale = app.font()
    try:
        piccola = RigaTitolo(_riga("ENI.MI", "Eni"))
        qtbot.addWidget(piccola)
        lato_normale = piccola.simbolo.width()
        f = app.font()
        f.setPointSizeF(f.pointSizeF() * 1.3)
        app.setFont(f)
        grande = RigaTitolo(_riga("ENI.MI", "Eni"))
        qtbot.addWidget(grande)
        assert grande.simbolo.width() > lato_normale
    finally:
        app.setFont(originale)


def test_portafoglio_simbolo_e_nome_protetto(qtbot, tmp_path):
    from PySide6.QtWidgets import QApplication

    from finanza import operazioni as o
    from localfinance.finestra import FinestraPrincipale
    from localfinance.preferenze import Preferenze
    o.salva({"data": date(2025, 1, 2), "ticker": "ENI.MI", "tipo": "acquisto", "quantita": 10, "prezzo": 14,
             "nome": "Eni"})
    f = FinestraPrincipale(Preferenze(str(tmp_path / "p.ini")), controllo_connessione=False,
                           copie_automatiche=False, controllo_aggiornamenti=False)
    qtbot.addWidget(f)
    pp = f.pagina_portafoglio
    pp.aggiorna()
    cella = pp.tabella.item(0, 0)
    assert cella.text().startswith("ENI.MI") and not cella.icon().isNull()
    assert cella.font().weight() >= 600
    f.resize(1000, 800)
    f.show()
    f.vai_a("portafoglio")
    pp.tabella.resize(600, 300)
    QApplication.processEvents()
    pp.tabella._protezione_colonna.sistema()
    assert pp.tabella.columnWidth(0) >= 200 or pp.tabella.isColumnHidden(8)
    f.close()


def test_revisione_analista_j2():
    from finanza.operazioni import categoria
    from finanza import settori
    assert categoria("ETC", "WisdomTree Physical Bitcoin") == "Cripto"
    assert categoria("ETC", "Invesco Physical Ethereum") == "Cripto"
    assert categoria("ETF", "VanEck Gold Miners") == "ETF e fondi"
    assert categoria("ETF", "iShares Gold Producers") == "ETF e fondi"
    assert categoria("ETC", "Xetra-Gold") == "Materie prime"
    assert categoria("ETF", "WisdomTree Physical Silver") == "Materie prime"
    assert settori.gruppo("STLAM.MI", "Azione", "Stellantis").nome == "Consumi"
    assert settori.gruppo("VNGA80.MI", "ETF", "Vanguard LifeStrategy 80% Equity") is None


def test_bitcoin_rendimento_prudente_zero(tmp_path, monkeypatch):
    from finanza import pianifica, db
    monkeypatch.setattr(db, "strumento", lambda *a, **k: {"tipo": None, "nome": None})
    r, _ = pianifica.rendimento_prudente("BTC-EUR", tmp_path / "x.db")
    assert r == pianifica.RENDIMENTI_PRUDENTI["Cripto"]


def test_revisione_developer_tester_j2(qtbot):
    from finanza.operazioni import categoria
    from finanza import settori
    from localfinance.lista_titoli import ListaTitoli
    assert categoria("ETF", "Xtrackers II Eurozone Government Obbligazionari") == "Obbligazioni"
    assert categoria(None, "ETF obbligazionaria breve termine") == "Obbligazioni"
    assert settori.gruppo("NVDA", "Azione", "Nvidia").colore == "#A494FA"
    l = ListaTitoli("vuoto", intestazione=False)
    qtbot.addWidget(l)
    righe = [{"ticker": f"T{i}.MI", "nome": f"Titolo {i}", "prezzo": 10.0, "valuta": "EUR", "oggi": -0.001,
              "etichetta": "Chiusura del 22/12"} for i in range(4)]
    l.mostra(righe)
    assert l.intestazione is None


def test_categoria_con_nan_e_meno_zero():
    from finanza.operazioni import categoria
    from localfinance.widget_comuni import pct
    assert categoria(float("nan"), float("nan"), float("nan")) == "Altro"
    assert categoria("ETF", "Amundi Euro Govies") == "Obbligazioni"
    assert pct(-0.000001, decimali=2) == "+0,00%"


def test_j2_periodo_va_a_capo_e_suggerimento(qtbot):
    from PySide6.QtWidgets import QApplication
    from localfinance.widget_comuni import SelettorePeriodo
    from finanza import settori
    s = SelettorePeriodo("1A")
    qtbot.addWidget(s)
    s.resize(1400, 80); s.show(); QApplication.processEvents()
    qtbot.waitUntil(lambda: not s.righe.in_colonna())
    s.resize(s.righe.prima.sizeHint().width() + 20, 200); QApplication.processEvents()
    qtbot.waitUntil(lambda: s.righe.in_colonna())
    # mai schiacciati sotto il loro testo
    qtbot.waitUntil(lambda: all(b.width() >= b.sizeHint().width() for b in s.pulsanti.values()))
    assert "auto" in settori.spiegazione(settori.gruppo("RACE.MI", "Azione", "Ferrari"))
    assert "non noto" in settori.spiegazione(None)
    assert settori.gruppo("MONC.MI", "Azione", "Moncler").nome == "Consumi"


def test_berkshire_col_punto_e_col_trattino():
    from finanza import settori
    from finanza.operazioni import valuta_quotazione
    assert settori.gruppo("BRK.B", "Azione", "Berkshire").nome == "Finanza"
    assert settori.gruppo("BRK-B", "Azione", "Berkshire").nome == "Finanza"
    for t in ("BRK.B", "BRK-B"):
        assert valuta_quotazione(t, {"fonte": "tiingo"}, "EUR") == "USD"
