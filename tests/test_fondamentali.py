import pytest

from finanza import fondamentali as fond

ANNI = [2021, 2022, 2023, 2024]


def _flusso(valori, modulo="10-K", depositato=None):
    """Voci annuali (anno -> valore) come le riporta un bilancio depositato."""
    return [
        {"start": f"{a}-01-01", "end": f"{a}-12-31", "val": v, "form": modulo, "fp": "FY", "fy": a,
         "filed": depositato or f"{a + 1}-02-15", "accn": f"acc-{a}"}
        for a, v in valori.items()
    ]


def _istante(valori, modulo="10-K"):
    return [
        {"end": f"{a}-12-31", "val": v, "form": modulo, "fp": "FY", "fy": a, "filed": f"{a + 1}-02-15"}
        for a, v in valori.items()
    ]


def fatti_finti():
    usd = lambda voci: {"units": {"USD": voci}}  # noqa: E731
    ricavi_nuovi = (
        _flusso({2022: 1200, 2023: 1500})  # nel bilancio 2023
        + _flusso({2023: 1510, 2024: 1800}, depositato="2025-02-15")  # il bilancio 2024 rettifica il 2023
        + [  # trimestri e cumulato da inizio anno, depositati con il 10-Q
            {"start": "2025-07-01", "end": "2025-09-30", "val": 520, "form": "10-Q", "filed": "2025-11-01"},
            {"start": "2024-07-01", "end": "2024-09-30", "val": 450, "form": "10-Q", "filed": "2024-11-01"},
            {"start": "2025-01-01", "end": "2025-09-30", "val": 1500, "form": "10-Q", "filed": "2025-11-01"},
        ]
    )
    utile = _flusso({2021: 100, 2022: 150, 2023: 200, 2024: 270}) + [
        {"start": "2025-07-01", "end": "2025-09-30", "val": 80, "form": "10-Q", "filed": "2025-11-01"},
        {"start": "2024-07-01", "end": "2024-09-30", "val": 65, "form": "10-Q", "filed": "2024-11-01"},
    ]
    return {
        "cik": 1234,
        "entityName": "Società di Prova Inc.",
        "facts": {
            "us-gaap": {
                "SalesRevenueNet": usd(_flusso({2021: 1000})),
                "RevenueFromContractWithCustomerExcludingAssessedTax": usd(ricavi_nuovi),
                "GrossProfit": usd(_flusso({2021: 400, 2022: 480, 2023: 620, 2024: 760})),
                "OperatingIncomeLoss": usd(_flusso({2021: 150, 2022: 200, 2023: 280, 2024: 360})),
                "NetIncomeLoss": usd(utile),
                "EarningsPerShareDiluted": {"units": {"USD/shares": _flusso({2021: 1.0, 2022: 1.5, 2023: 2.0, 2024: 2.7})}},
                "WeightedAverageNumberOfDilutedSharesOutstanding": {
                    "units": {"shares": _flusso({2021: 100, 2022: 100, 2023: 100, 2024: 98})}},
                "NetCashProvidedByUsedInOperatingActivities": usd(_flusso({2021: 150, 2022: 200, 2023: 260, 2024: 350})),
                "PaymentsToAcquirePropertyPlantAndEquipment": usd(_flusso({2021: 50, 2022: 60, 2023: 70, 2024: 80})),
                "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": _flusso({2024: 0.54})}},
                "Assets": usd(_istante({2021: 2000, 2022: 2200, 2023: 2500, 2024: 2800})
                              + [{"end": "2025-09-30", "val": 2900, "form": "10-Q", "filed": "2025-11-01"}]),
                "AssetsCurrent": usd(_istante({2021: 800, 2022: 900, 2023: 1000, 2024: 1200})),
                "Liabilities": usd(_istante({2021: 1000, 2022: 1100, 2023: 1200, 2024: 1300})),
                "LiabilitiesCurrent": usd(_istante({2021: 400, 2022: 450, 2023: 520, 2024: 560})),
                "StockholdersEquity": usd(_istante({2021: 1000, 2022: 1100, 2023: 1300, 2024: 1500})),
                "LongTermDebtNoncurrent": usd(_istante({2021: 500, 2022: 500, 2023: 480, 2024: 450})),
            }
        },
    }


def depositi_finti():
    return {
        "cik": "0000001234",
        "name": "Società di Prova Inc.",
        "sicDescription": "Electronic Computers",
        "tickers": ["PROVA"],
        "exchanges": ["Nasdaq"],
        "fiscalYearEnd": "1231",
        "category": "Large accelerated filer",
        "filings": {"recent": {
            "accessionNumber": ["0001234-25-000010", "0001234-25-000009", "0001234-25-000008", "0001234-25-000007"],
            "filingDate": ["2025-11-01", "2025-10-28", "2025-09-01", "2025-02-15"],
            "form": ["10-Q", "8-K", "4", "10-K"],
            "primaryDocument": ["q3.htm", "ev.htm", "f4.xml", "k.htm"],
            "items": ["", "2.02,9.01", "", ""],
        }},
    }


def test_estrai_valori_annuali_e_indici():
    f = fond.estrai(fatti_finti(), depositi_finti())
    es = f["esercizi"]
    assert [e["anno"] for e in es] == ANNI
    assert [e["ricavi"] for e in es] == [1000, 1200, 1510, 1800]  # etichette unite; 2023 rettificato
    u = es[-1]
    assert u["utile_netto"] == 270 and u["eps_diluito"] == 2.7
    assert u["flusso_libero"] == 270
    assert u["margine_netto"] == pytest.approx(0.15)
    assert u["margine_operativo"] == pytest.approx(0.2)
    assert u["roe"] == pytest.approx(0.18)
    assert u["passivo_su_attivo"] == pytest.approx(1300 / 2800)
    assert u["attivo"] == 2800  # il valore del 10-Q di settembre non entra nei dati annuali
    assert u["crescita_ricavi"] == pytest.approx(1800 / 1510 - 1)
    assert es[0]["crescita_ricavi"] is None
    assert f["crescita_ricavi_3a"] == pytest.approx(1.8 ** (1 / 3) - 1)
    assert f["valuta"] == "USD" and f["nome"] == "Società di Prova Inc." and not f["societa_estera"]


def test_ultimo_trimestre_ignora_il_cumulato():
    t = fond.estrai(fatti_finti())["ultimo_trimestre"]
    assert t["fine"] == "2025-09-30" and t["ricavi"] == 520 and t["ricavi_anno_prima"] == 450
    assert t["crescita_ricavi"] == pytest.approx(520 / 450 - 1)
    assert t["crescita_utile"] == pytest.approx(80 / 65 - 1)


def test_piotroski_pieno_e_parziale():
    p = fond.estrai(fatti_finti())["piotroski"]
    assert p["punteggio"] == 9 and p["su"] == 9
    scarni = fatti_finti()
    for etichetta in ("GrossProfit", "AssetsCurrent", "LongTermDebtNoncurrent"):
        del scarni["facts"]["us-gaap"][etichetta]
    p = fond.estrai(scarni)["piotroski"]
    assert p["su"] == 6 and p["punteggio"] == 6
    assert sum(1 for d in p["dettaglio"] if d["esito"] is None) == 3
    for etichetta in ("NetCashProvidedByUsedInOperatingActivities", "Assets"):
        del scarni["facts"]["us-gaap"][etichetta]
    assert fond.estrai(scarni)["piotroski"] is None  # troppo pochi criteri calcolabili


def test_profilo_e_depositi():
    f = fond.estrai(fatti_finti(), depositi_finti())
    assert f["profilo"]["settore"] == "Electronic Computers" and f["profilo"]["simboli"] == ["PROVA"]
    d = f["depositi"]
    assert [x["tipo"] for x in d] == ["10-Q", "8-K", "10-K"]  # il modulo 4 non interessa
    assert d[1]["descrizione"] == "Comunicazione di evento: risultati di periodo"
    assert d[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1234/000123425000010/q3.htm"


def test_osservazioni():
    testo = " ".join(fond.estrai(fatti_finti())["osservazioni"])
    assert "cresciuti del 19,2%" in testo and "21,6%" in testo
    assert "margine netto è del 15,0%" in testo and "in aumento" in testo
    assert "sceso del 2,0%" in testo and "Piotroski: 9 su 9" in testo
    perdita = fatti_finti()
    perdita["facts"]["us-gaap"]["NetIncomeLoss"] = {"units": {"USD": _flusso({2023: 50, 2024: -30})}}
    perdita["facts"]["us-gaap"]["StockholdersEquity"] = {"units": {"USD": _istante({2023: 10, 2024: -5})}}
    testo = " ".join(fond.estrai(perdita)["osservazioni"])
    assert "chiuso in perdita" in testo and "patrimonio netto è negativo" in testo
    assert fond.estrai(perdita)["esercizi"][-1]["roe"] is None


def test_valutazione():
    f = fond.estrai(fatti_finti())
    v = fond.valutazione(f, 54.0, "USD")
    assert v["disponibile"] and v["prezzo_utili"] == pytest.approx(20.0)
    assert v["capitalizzazione"] == pytest.approx(5292)
    assert v["prezzo_ricavi"] == pytest.approx(5292 / 1800)
    assert v["rendimento_flusso_libero"] == pytest.approx(270 / 5292)
    assert v["rendimento_dividendo"] == pytest.approx(0.01)
    assert not fond.valutazione(f, None, "USD")["disponibile"]
    eur = fond.valutazione(f, 54.0, "EUR")
    assert not eur["disponibile"] and "EUR" in eur["motivo"]
    f["societa_estera"] = True
    assert "estera" in fond.valutazione(f, 54.0, "USD")["motivo"]


def test_senza_dati_utili():
    with pytest.raises(fond.ErroreFondamentali, match="Non trovo dati annuali"):
        fond.estrai({"facts": {"us-gaap": {"Assets": {"units": {"USD": _istante({2024: 1})}}}}})
    with pytest.raises(fond.ErroreFondamentali):
        fond.estrai({})


def test_tassonomia_ifrs_e_societa_estera():
    fatti = {"entityName": "Estera SA", "facts": {"ifrs-full": {
        "Revenue": {"units": {"EUR": _flusso({2023: 900, 2024: 1000}, modulo="20-F")}},
        "ProfitLoss": {"units": {"EUR": _flusso({2023: 90, 2024: 110}, modulo="20-F")}},
        "Equity": {"units": {"EUR": _istante({2023: 500, 2024: 550}, modulo="20-F")}},
    }}}
    depositi = {"cik": "77", "filings": {"recent": {"form": ["6-K", "20-F"], "filingDate": ["2025-05-01", "2025-03-01"],
                                                    "accessionNumber": ["1-2-3", "1-2-4"], "primaryDocument": ["a.htm", "b.htm"]}}}
    f = fond.estrai(fatti, depositi)
    assert f["valuta"] == "EUR" and f["societa_estera"]
    assert f["esercizi"][-1]["ricavi"] == 1000 and f["esercizi"][-1]["roe"] == pytest.approx(0.2)
    assert f["piotroski"] is None
    assert any("società estera" in o for o in f["osservazioni"])


def test_scarica_e_cache(server_dati):
    server_dati.rotte = {
        "/sec-www/files/company_tickers.json": (200, "application/json",
                                                {"0": {"cik_str": 1234, "ticker": "PROVA", "title": "Società di Prova Inc."},
                                                 "1": {"cik_str": 99, "ticker": "BRK-B", "title": "Berk"}}),
        "/sec-dati/api/xbrl/companyfacts/CIK0000001234.json": (200, "application/json", fatti_finti()),
        "/sec-dati/submissions/CIK0000001234.json": (200, "application/json", depositi_finti()),
    }
    with pytest.raises(fond.ErroreFondamentali, match="contatto e-mail"):
        fond.scarica("PROVA")
    from localfinance.servizi import chiavi as cassaforte
    cassaforte.salva("sec_contatto", "io@esempio.it")
    f = fond.scarica(" prova ")
    assert f["ticker"] == "PROVA" and len(f["esercizi"]) == 4 and len(f["depositi"]) == 3
    salvato, quando = fond.carica("prova")
    assert salvato["esercizi"][-1]["ricavi"] == 1800 and quando
    assert fond.societa_salvate() == ["PROVA"]
    # l'elenco delle società è in cache: la seconda volta non viene riscaricato
    n = len([r for r in server_dati.richieste if "company_tickers" in r["percorso"]])
    fond.scarica("PROVA")
    assert len([r for r in server_dati.richieste if "company_tickers" in r["percorso"]]) == n
    with pytest.raises(fond.ErroreFondamentali, match="non è nell'elenco della SEC"):
        fond.scarica("VWCE")
    with pytest.raises(fond.ErroreFondamentali, match="non ha trovato"):
        fond.scarica("BRK.B")  # il punto diventa trattino, ma i dati di questa società mancano sul server
    with pytest.raises(fond.ErroreFondamentali, match="Inserisci il simbolo"):
        fond.scarica("  ")
    assert fond.carica("NONC") == (None, None)
