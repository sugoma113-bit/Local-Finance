"""Tappa 9: lettura degli estratti, classificazione, doppioni, trasferimenti, PayPal, regole imparate."""

from datetime import date

import pytest

from finanza import bilancio as b
from finanza import classifica as cl
from finanza import estratti as e
from finanza import importa_estratti as ie

OGGI = date(2026, 11, 27)


@pytest.fixture
def esempi(qapp, tmp_path):
    from localfinance.esempi_estratti import crea_esempi
    file = crea_esempi(tmp_path / "esempi", OGGI)
    return {p.name.split(" - ")[0] + (" PDF" if p.suffix == ".pdf" else ""): p for p in file}


def test_centesimi():
    assert e.centesimi("1.234,56 €") == 123456
    assert e.centesimi("-10,00") == -1000
    assert e.centesimi("1,234.56") == 123456
    assert e.centesimi("-12.5") == -1250
    assert e.centesimi("22,00€") == 2200
    assert e.centesimi("") is None and e.centesimi(None) is None
    assert e.centesimi("1.000", ",") == 100000
    with pytest.raises(e.ErroreEstratto):
        e.centesimi("abc")


def test_lettura_dei_cinque_file(esempi):
    poste = e.leggi(esempi["Poste PDF"])
    assert poste.banca == "poste" and poste.formato == "PDF" and "Totali verificati" in poste.controllo
    assert poste.saldo_iniziale == 41230
    stipendio = next(r for r in poste.righe if r.importo == 145000)
    assert stipendio.controparte == "Acme Srl" and stipendio.giorno == date(2026, 9, 2)
    conad = next(r for r in poste.righe if "CONAD" in r.descrizione)
    assert conad.controparte == "Conad Superstore Messina" and conad.tipo == "Pagamento Pos Esercente"
    assert sum(r.verso == "contanti" for r in poste.righe) == 3
    assert sum(r.verso == "paypal" for r in poste.righe) == 4            # 3 Spotify + 1 eBay

    tr = e.leggi(esempi["Trade Republic"])
    assert tr.banca == "trade_republic" and len(tr.righe) == 14 and tr.avvisi
    assert all(r.id_esterno for r in tr.righe) and sum(r.investimento for r in tr.righe) == 3

    trp = e.leggi(esempi["Trade Republic PDF"])
    assert trp.formato == "PDF" and "Saldi riga per riga verificati" in trp.controllo
    assert not any("null" in r.descrizione for r in trp.righe)

    rev = e.leggi(esempi["Revolut"])
    assert rev.scartate == 1 and "Saldi riga per riga" in rev.controllo and rev.saldo_iniziale == 25000

    pp = e.leggi(esempi["PayPal"])
    assert pp.scartate == 3 and len(pp.righe) == 8
    assert sum(r.verso == "banca" for r in pp.righe) == 4


def test_conti_che_non_tornano(qapp, tmp_path):
    from localfinance.esempi_estratti import movimenti, scrivi_poste_pdf
    righe = movimenti(OGGI)["poste"]
    p = tmp_path / "sbagliato.pdf"
    scrivi_poste_pdf(p, righe, saldo_finale=12345)
    with pytest.raises(e.ErroreEstratto, match="non tornano"):
        e.leggi(p)
    with pytest.raises(e.ErroreEstratto, match="Formato non supportato"):
        e.leggi(tmp_path / "x.doc") if (tmp_path / "x.doc").write_text("x") else None


def test_classificazione_e_regole():
    c = cl.Classificatore()
    def cat(testo, importo=-1000, **kw):
        codice, _ = c.categoria(e.Riga(OGGI, importo, testo, **kw))
        return c.tipo and next((n for n, (u, _) in c.per_nome.items() if u == codice), None)
    assert cat("PAGAMENTO POS ESERCENTE LIDL ITALIA") == "Alimentari"
    assert cat("ENI PLENITUDE CID") == "Bollette"
    assert cat("PAYPAL *SPOTIFY") == "Abbonamenti"
    assert cat("AMAZON PRIME") == "Abbonamenti" and cat("AMAZON MARKETPLACE") == "Shopping"
    assert cat("BARILLA") is None and cat("BAR DEL CORSO") == "Ristoranti e bar"
    assert cat("Ristorante X", 2000) == "Ristoranti e bar"                  # rimborso
    assert cat("STIPENDIO", -5000) is None                                  # entrata mai su un'uscita
    assert cat("NEGOZIO SCONOSCIUTO", mcc="5411") == "Alimentari"
    assert cat("NEGOZIO SCONOSCIUTO") is None
    assert cl.chiave("PAGAMENTO POS 03/01/2024 MC DONALD'S ROMA ITA 606256").startswith("PAGAMENTO POS MC DONALD'S")
    svago = b.categoria_per_nome("Svago")
    assert cl.impara("SAPORI DI MARE 3236141", svago) == "SAPORI DI MARE"
    c2 = cl.Classificatore()
    assert c2.categoria(e.Riga(OGGI, -2000, "Pagamento", controparte="Sapori Di Mare"))[0] == svago


def _importa(percorso, conto_nome=None):
    lettura = e.leggi(percorso)
    conto = ie.conto_suggerito(lettura) if conto_nome is None else b.conti().set_index("nome").loc[conto_nome, "uuid"]
    proposte = ie.prepara(lettura, conto)
    return lettura, conto, proposte, ie.importa(lettura, conto, proposte)


def test_importazione_completa_trasferimenti_e_paypal(esempi):
    b.crea_conti_suggeriti([n for n, *_ in b.CONTI_SUGGERITI])
    nomi = b.conti().set_index("nome")["uuid"]
    # 1) Poste: prelievi → Contanti, bonifici verso i propri conti → giroconti in attesa
    lettura, conto, proposte, esito = _importa(esempi["Poste PDF"])
    assert conto == nomi["Poste Italiane"]
    assert esito.trasferimenti == 3 and esito.saldo_impostato and esito.differenza_saldo == 0
    assert b.saldo(nomi["Contanti"]) == 300
    giro = [p for p in proposte if p.motivo == "giroconto"]
    assert len(giro) == 6                                      # 3 verso Trade Republic + 3 verso Revolut
    sconosciuti = [p for p in proposte if p.categoria is None and p.stato == "nuova"]
    assert {p.riga.controparte for p in sconosciuti} == {"Sapori Di Mare"}
    # reimportare lo stesso file: tutto già presente
    _, _, proposte2, esito2 = _importa(esempi["Poste PDF"])
    assert all(p.stato == "doppione" for p in proposte2) and esito2.importati == 0
    # 2) Trade Republic CSV: i bonifici in entrata si abbinano a quelli di Poste
    _, _, proposte, esito = _importa(esempi["Trade Republic"])
    assert esito.collegati == 3 and esito.serve_saldo
    m = b.movimenti()
    assert (m[(m["conto"] == nomi["Poste Italiane"]) & m["nota"].str.contains("TRADE REPUBLIC")]["tipo"]
            == "trasferimento").all()
    # 3) Revolut: ricariche abbinate, prelievo nei Contanti
    _, _, _, esito = _importa(esempi["Revolut"])
    assert esito.collegati == 3 and esito.trasferimenti == 6 and b.saldo(nomi["Contanti"]) == 450
    # 4) PayPal: le ricariche si abbinano ai pagamenti «PAYPAL *» di Poste, la spesa resta una sola
    _, _, proposte, esito = _importa(esempi["PayPal"])
    assert esito.collegati == 4
    m = b.movimenti()
    spotify = m[(m["tipo"] == "normale") & m["descrizione"].str.contains("Spotify", case=False)]
    assert len(spotify) == 3 and set(spotify["nome_conto"]) == {"PayPal"}
    assert b.saldo(nomi["PayPal"]) == 0
    r = b.riepilogo(2026, 10)
    abbonamenti = r.spese.set_index("nome").loc["Abbonamenti", "importo"]
    netflix = -m[(m["descrizione"] == "Netflix") & (m["data"] >= date(2026, 10, 1))
                 & (m["data"] <= date(2026, 10, 31))]["importo"].sum()
    assert abbonamenti == pytest.approx(10.99 + netflix)
    assert r.investito == pytest.approx(150)                  # i giroconti non contano come investiti
    # 5) PDF di Trade Republic dell'ultimo mese: righe già arrivate dal CSV → «forse già presente»
    _, _, proposte, esito = _importa(esempi["Trade Republic PDF"])
    assert proposte and all(p.stato == "forse" and not p.includi for p in proposte), [(p.riga.giorno, p.riga.importo, p.stato) for p in proposte if p.stato != "forse"]
    assert esito.importati == 0
    assert ie.ultimo_import() == date.today()


def test_regola_imparata_in_anteprima_e_applicata_agli_altri(esempi):
    b.crea_conti_suggeriti(["Poste Italiane", "Contanti"])
    lettura = e.leggi(esempi["Poste PDF"])
    conto = ie.conto_suggerito(lettura)
    proposte = ie.prepara(lettura, conto)
    ristoranti = b.categoria_per_nome("Ristoranti e bar")
    sapori = [p for p in proposte if p.riga.controparte == "Sapori Di Mare"]
    sapori[0].categoria, sapori[0].categoria_scelta = ristoranti, True
    esito = ie.importa(lettura, conto, proposte)
    assert esito.regole == ["SAPORI DI MARE"] and esito.da_controllare == 5      # 2 Sapori + 3 ricariche Revolut
    assert ie.applica_regola_agli_altri("Sapori Di Mare", ristoranti) == 2
    m = b.movimenti()
    assert (m[m["controparte"] == "Sapori Di Mare"]["categoria"] == ristoranti).all()


def _importa_tutto(esempi):
    b.crea_conti_suggeriti([n for n, *_ in b.CONTI_SUGGERITI])
    for nome in ("Poste PDF", "Trade Republic", "Revolut", "PayPal"):
        _importa(esempi[nome])


def test_ricorrenti_abbonamenti_promemoria_e_piano(esempi):
    from finanza import operazioni as o
    from finanza import panoramica as pano
    from finanza import ricorrenti as ri
    _importa_tutto(esempi)
    trovati = {p["chiave"]: p for p in ri.trova(oggi=OGGI)}
    assert "SPOTIFY AB" in trovati
    sp = trovati["SPOTIFY AB"]
    assert sp["frequenza"] == "mensile" and sp["volte"] == 3 and sp["importo"] == 10.99 and not sp["variabile"]
    assert sp["prossimo_rinnovo"] == date(2026, 12, 8)
    assert set(trovati) == {"SPOTIFY AB", "NETFLIX", "ENI PLENITUDE CID"}   # niente supermercati né bar
    assert trovati["ENI PLENITUDE CID"]["variabile"] and not trovati["NETFLIX"]["variabile"]
    assert "SPOTIFY AB" not in {p["chiave"] for p in ri.trova(oggi=OGGI, ignorati={"Spotify AB"})}
    codice = ri.aggiungi(sp)
    m = b.movimenti()
    assert (m["abbonamento"] == codice).sum() == 3
    assert "SPOTIFY AB" not in {p["chiave"] for p in ri.trova(oggi=OGGI)}
    # un abbonamento inserito a mano si aggancia ai pagamenti importati e il rinnovo va avanti
    revolut = b.conti().set_index("nome").loc["Revolut", "uuid"]
    uber = -m[m["descrizione"] == "Uber"].sort_values("data")["importo"].iloc[0]
    ub = b.salva_abbonamento({"nome": "Uber", "importo": uber, "frequenza": "mensile",
                              "prossimo_rinnovo": date(2026, 9, 19), "conto": revolut})
    assert ri.abbina_abbonamenti(oggi=OGGI) >= 1
    assert b.abbonamenti().set_index("uuid").loc[ub, "prossimo_rinnovo"] > date(2026, 9, 19)
    # promemoria
    grandi = ri.spese_grandi(20, giorni=10, oggi=OGGI)
    assert grandi and all(s["importo"] >= 20 for s in grandi)
    assert not ri.spese_grandi(0, oggi=OGGI)
    assert ri.da_controllare() >= 1
    assert ri.giorni_da_ultimo_import(oggi=date.today()) == 0
    v = o.valuta()
    tipi = {a["tipo"] for a in pano.avvisi(v, oggi=OGGI, segnali={}, personali=[], scadenze=[],
                                           promemoria={"soglia": 20, "giorni_import": 40})}
    assert {"spesa", "controllare", "estratti"} <= tipi
    tipi = {a["tipo"] for a in pano.avvisi(v, oggi=OGGI, segnali={}, personali=[], scadenze=[],
                                           promemoria={"soglia": 0, "giorni_import": None, "da_controllare": 0})}
    assert not {"spesa", "controllare", "estratti"} & tipi
    # piano del mese: media dei mesi precedenti
    p = ri.piano_del_mese(OGGI)
    assert p["mesi_usati"] == 2 and p["entrate"] > 1400 and p["fisse"] > 0
    assert p["disponibile"] == pytest.approx(p["entrate"] - p["fisse"] - p["variabili"])
    assert p["semaforo"] is None                           # nessun piano di accumulo nel Portafoglio


def test_semaforo_del_piano_di_accumulo():
    from finanza import operazioni as o
    from finanza import ricorrenti as ri
    o.crea_demo()                                           # DEMO.MONDO ha il piano di accumulo
    assert ri.importo_pac_mensile() == pytest.approx(150, abs=1)
    p = ri.piano_del_mese()
    assert p["mesi_usati"] >= 1 and p["semaforo"] in {"verde", "giallo", "rosso"} and p["testo_pac"]


def test_conto_suggerito_preferisce_i_conti_veri(esempi):
    b.crea_demo()
    lettura = e.leggi(esempi["Revolut"])
    assert b.conti().set_index("uuid").loc[ie.conto_suggerito(lettura), "demo"]   # c'è solo quello DEMO
    b.crea_conti_suggeriti(["Revolut"])
    assert b.conti().set_index("uuid").loc[ie.conto_suggerito(lettura), "nome"] == "Revolut"
    ie.importa(lettura, ie.conto_suggerito(lettura), ie.prepara(lettura, ie.conto_suggerito(lettura)))
    netflix = b.movimenti().query("descrizione == 'Netflix'")
    assert len(netflix) == 3 and set(netflix["nome_conto"]) == {"Revolut"} and (netflix["nota"] == "").all()


def test_csv_con_saldi_sbagliati_avvisa_senza_bloccare(tmp_path):
    p = tmp_path / "revolut.csv"
    p.write_text("Tipo,Prodotto,Data di inizio,Data di completamento,Descrizione,Importo,Costo,Valuta,State,Saldo\n"
                 "CARD_PAYMENT,Attuale,2026-10-01 10:00:00,2026-10-01 10:00:00,Bar,-2.50,0.00,EUR,COMPLETATO,97.50\n"
                 "TRANSFER,Attuale,2026-10-02 10:00:00,2026-10-02 10:00:00,To EUR Vault,-50.00,0.00,EUR,COMPLETATO,40.00\n",
                 encoding="utf-8")
    lettura = e.leggi(p)
    assert lettura.banca == "revolut" and len(lettura.righe) == 2
    assert lettura.controllo == "" and "Saldi non verificati" in lettura.avvisi[0]
    assert lettura.righe[1].verso == "banca"                 # salvadanaio: soldi spostati, non spesi
    pp = tmp_path / "paypal.csv"
    pp.write_text('"Data","Orario","Fuso orario","Nome","Tipo","Stato","Valuta","Lordo","Tariffa","Netto",'
                  '"Codice transazione","Saldo"\n'
                  '"03/10/2026","10:00:00","CET","","Trasferimento avviato dall\'utente","Completata","EUR","-20,00",'
                  '"0,00","-20,00","X1","0,00"\n', encoding="utf-8-sig")
    l2 = e.leggi(pp)
    assert l2.righe[0].verso == "banca" and l2.righe[0].importo == -2000
