"""Tappa B: un solo modo di leggere numeri e date, estratti robusti, doppioni e messaggi in italiano."""

from datetime import date, datetime

import pandas as pd
import pytest

from finanza import bilancio as b
from finanza import estratti as e
from finanza import importa_estratti as ie
from finanza import operazioni as ops
from finanza.numeri import deduci_formato, leggi_data, leggi_numero, stile_colonna


# ------------------------------------------------------------------ numeri

@pytest.mark.parametrize("testo,tipo,valore,ambiguo,alternativa", [
    ("1.500", "importo", 1500, False, None),          # importo in euro: millecinquecento, sempre
    ("1.250", "prezzo", 1250, True, 1.25),            # prezzo: si chiede
    ("1.250", "quantita", 1250, True, 1.25),
    ("12.5", "importo", 12.5, False, None),           # punto del tastierino numerico
    ("3.75", "prezzo", 3.75, False, None),
    ("12,5", "prezzo", 12.5, False, None),
    ("1,374", "quantita", 1.374, False, None),        # virgola decimale anche con tre cifre
    ("1.234,56", "importo", 1234.56, False, None),
    ("1,234.56", "importo", 1234.56, False, None),
    ("1.000.000", "importo", 1_000_000, False, None),
    ("1.000.000", "prezzo", 1_000_000, False, None),  # più gruppi: non può essere un decimale
    ("-1.000", "importo", -1000, False, None),
    ("(12,00)", "importo", -12, False, None),
    ("1 234,50 €", "importo", 1234.5, False, None),
    ("0,0001", "quantita", 0.0001, False, None),
])
def test_leggi_numero(testo, tipo, valore, ambiguo, alternativa):
    n = leggi_numero(testo, tipo)
    assert n.valido and n.valore == pytest.approx(valore) and n.ambiguo == ambiguo
    assert (n.alternativa == pytest.approx(alternativa)) if alternativa is not None else n.alternativa is None


@pytest.mark.parametrize("testo", ["inf", "Infinity", "-inf", "dieci", "1.2.3", "12,5,6x", float("inf")])
def test_numeri_non_validi(testo):
    n = leggi_numero(testo, "importo")
    assert not n.valido and n.errore


def test_vuoto_e_limiti():
    assert leggi_numero("", "importo").valore is None and leggi_numero("", "importo").errore is None
    assert leggi_numero("nan").valore is None
    assert "troppo grande" in leggi_numero("5.000.000", "importo", massimo=1_000_000).errore


def test_stile_delle_colonne():
    assert stile_colonna(["1,374", "1.250"]) == "incerto_virgola"   # davvero ambiguo: letto all'italiana, con avviso
    assert stile_colonna(["1,374", "2,5"]) == "italiano"
    assert stile_colonna(["12.5", "1.250"]) == "inglese"
    assert stile_colonna(["1.250", "2.000"]) == "incerto"
    assert stile_colonna(["1.234,5"]) == "italiano"


def test_formato_delle_date():
    assert deduci_formato(["04/03/2026", "13/03/2026"]) == ("%d/%m/%Y", False)
    assert deduci_formato(["04/03/2026", "05/03/2026"]) == ("%d/%m/%Y", True)   # giorno/mese incerto
    assert deduci_formato(["2026/03/04"]) == ("%Y/%m/%d", False)
    assert deduci_formato(["12/31/2026", "01/15/2026"]) == ("%m/%d/%Y", False)
    assert leggi_data("2026/03/04") == date(2026, 3, 4)               # 4 marzo, non 3 aprile
    with pytest.raises(ValueError, match="non è valida"):
        leggi_data("31/02/2026")
    with pytest.raises(ValueError, match="troppo vecchia"):
        leggi_data("01/01/1900")


# ------------------------------------------------------------------ caselle e dialoghi

def test_casella_importo_legge_come_l_app(qapp):
    from localfinance.pagina_bilancio import _soldi
    c = _soldi()
    for testo, atteso in (("12.5", 12.5), ("1.500", 1500), ("1.250,50", 1250.5), ("12,5", 12.5)):
        c.lineEdit().setText(testo + " €")
        c.interpretText()
        assert c.value() == pytest.approx(atteso), testo
    c.lineEdit().setText("inf €")
    c.interpretText()
    assert c.value() == pytest.approx(12.5)   # «inf» non viene accettato: resta il valore di prima


def test_operazione_con_prezzo_ambiguo_chiede(qtbot):
    from localfinance.pagina_portafoglio import DialogoOperazione
    d = DialogoOperazione(ticker="VWCE.DE")
    qtbot.addWidget(d)
    domande = []
    d._scegli_lettura = lambda parent, campo, testo, a, b_: (domande.append((campo, a, b_)), b_)[1]
    d.campo_quantita.setText("10")
    d.campo_prezzo.setText("1.250")
    d.conferma()
    assert domande == [("Prezzo", 1250, 1.25)]
    salvata = ops.elenco().iloc[0]
    assert salvata["prezzo"] == pytest.approx(1.25) and salvata["quantita"] == 10


def test_operazione_con_quantita_non_valida(qtbot):
    from localfinance.pagina_portafoglio import DialogoOperazione
    d = DialogoOperazione(ticker="VWCE.DE")
    qtbot.addWidget(d)
    for testo in ("inf", "dieci"):
        d.campo_quantita.setText(testo)
        d.campo_prezzo.setText("100")
        d.conferma()
        assert "non è un numero valido" in d.errore.text() and ops.elenco().empty


def test_operazione_assurda_rifiutata():
    with pytest.raises(ops.ErroreOperazione, match="troppo grande"):
        ops.salva({"tipo": "acquisto", "data": date(2026, 1, 5), "ticker": "X", "quantita": 1e14, "prezzo": 10})
    with pytest.raises(ops.ErroreOperazione, match="troppo vecchia"):
        ops.salva({"tipo": "acquisto", "data": date(1900, 1, 1), "ticker": "X", "quantita": 1, "prezzo": 10})
    with pytest.raises(ops.ErroreOperazione, match="non è un numero valido"):
        ops.salva({"tipo": "acquisto", "data": date(2026, 1, 5), "ticker": "X", "quantita": float("inf"),
                   "prezzo": 10})


def test_correggi_saldo_all_italiana(qtbot):
    from localfinance.pagina_bilancio import PaginaBilancio
    from tests.test_impostazioni import DialoghiFinti
    conto = b.salva_conto({"nome": "Poste", "tipo": "corrente", "saldo_iniziale": 3000,
                           "data_saldo_iniziale": date(2026, 1, 1)})
    dialoghi = DialoghiFinti()
    from localfinance.preferenze import Preferenze
    p = PaginaBilancio(Preferenze(), dialoghi)
    qtbot.addWidget(p)
    p.aggiorna()
    p.conto_selezionato = lambda: {"uuid": conto, "nome": "Poste", "saldo": 3000.0}
    dialoghi.risposte["chiedi_testo"] = "1.500"
    p.correggi_saldo()
    testo = [a[1] for n, a in dialoghi.mostrati if n == "conferma"][-1]
    assert "1.500,00 €" in testo and "−1.500,00" in testo.replace("-", "−")
    assert b.saldo(conto) == pytest.approx(1500)
    dialoghi.risposte["chiedi_testo"] = "inf"
    p.correggi_saldo()
    assert "Saldo non valido" in dialoghi.titoli("errore") and b.saldo(conto) == pytest.approx(1500)


# ------------------------------------------------------------------ file di operazioni

def _csv(tmp_path, testo, nome="op.csv"):
    p = tmp_path / nome
    p.write_text(testo, encoding="utf-8")
    return p


def test_csv_colonna_italiana_con_tre_decimali(tmp_path):
    f = _csv(tmp_path, "data;simbolo;quantita;prezzo\n04/03/2026;VWCE.DE;1,374;110,5\n05/03/2026;VWCE.DE;2;1.250,00\n")
    l = ops.leggi_file(f)
    assert [r["quantita"] for r in l.righe] == pytest.approx([1.374, 2])
    assert [r["prezzo"] for r in l.righe] == pytest.approx([110.5, 1250])
    assert not l.errori


def test_csv_colonna_incerta_avvisa(tmp_path):
    f = _csv(tmp_path, "data,simbolo,quantita,prezzo\n2026-03-04,VWCE.DE,10,1.250\n")
    l = ops.leggi_file(f)
    assert l.righe[0]["prezzo"] == pytest.approx(1.25)
    assert any("migliaia o decimali" in a for a in l.avvisi)


def test_csv_date_e_valori_non_validi(tmp_path):
    f = _csv(tmp_path, "data;simbolo;quantita;prezzo\n2026/03/04;AAA;1;10\n31/02/2026;BBB;1;10\n"
                       "05/03/2026;CCC;inf;10\n01/01/1900;DDD;1;10\n")
    l = ops.leggi_file(f)
    assert [r["data"] for r in l.righe] == [date(2026, 3, 4)]
    testo = " ".join(l.errori)
    assert "31/02/2026" in testo and "«inf» non è un numero" in testo and "troppo vecchia" in testo


def test_csv_due_ordini_uguali_restano_due(tmp_path):
    f = _csv(tmp_path, "data;simbolo;quantita;prezzo\n04/03/2026;VWCE.DE;1;100\n04/03/2026;VWCE.DE;1;100\n")
    l = ops.leggi_file(f)
    assert any("righe" in a or "riga" in a for a in l.avvisi)
    assert ops.importa(l.righe) == {"aggiunte": 2, "gia_presenti": 0, "eliminate": 0}
    assert ops.importa(ops.leggi_file(f).righe) == {"aggiunte": 0, "gia_presenti": 2, "eliminate": 0}
    ops.elimina(ops.elenco()["uuid"].iloc[0])                 # una la elimini: reimportando non torna
    assert ops.importa(ops.leggi_file(f).righe) == {"aggiunte": 0, "gia_presenti": 1, "eliminate": 1}


@pytest.mark.parametrize("contenuto,parola", [(b"", "vuoto"), (b"\xdb\xff\x00\xfe" * 20, "testo leggibile")])
def test_csv_rotti_messaggi_in_italiano(tmp_path, contenuto, parola):
    p = tmp_path / "rotto.csv"
    p.write_bytes(contenuto)
    with pytest.raises(ops.ErroreOperazione) as err:
        ops.leggi_file(p)
    assert parola in str(err.value) or "Il file è vuoto" in str(err.value)
    assert "codec" not in str(err.value) and "delimiter" not in str(err.value)


# ------------------------------------------------------------------ estratti

def test_estratti_valori_non_finiti_e_date_vuote(tmp_path):
    intest = "Tipo,Prodotto,Data di inizio,Data di completamento,Descrizione,Importo,Costo,Valuta,State,Saldo\n"
    for nome, riga in (("inf", "CARD_PAYMENT,Attuale,2026-10-01 10:00:00,2026-10-01 10:00:00,Bar,Infinity,0,EUR,"
                               "COMPLETATO,\n"),
                       ("nan", "CARD_PAYMENT,Attuale,2026-10-01 10:00:00,2026-10-01 10:00:00,Bar,NaN,0,EUR,"
                               "COMPLETATO,\n"),
                       ("data", "CARD_PAYMENT,Attuale,,,Bar,-5.00,0,EUR,COMPLETATO,\n")):
        p = tmp_path / f"revolut_{nome}.csv"
        p.write_text(intest + riga, encoding="utf-8")
        with pytest.raises(e.ErroreEstratto) as err:
            e.leggi(p)
        assert "Infinity" in str(err.value) or "NaN" in str(err.value) or "data" in str(err.value).lower()


@pytest.mark.parametrize("nome,contenuto,parola", [
    ("rotto.xlsx", b"non sono un excel", "Excel"),
    ("rotto.pdf", b"%PDF-1.4 rotto", "PDF"),
    ("vuoto.csv", b"", "vuoto"),
])
def test_estratti_rotti_messaggi_in_italiano(tmp_path, nome, contenuto, parola):
    p = tmp_path / nome
    p.write_bytes(contenuto)
    with pytest.raises(e.ErroreEstratto) as err:
        e.leggi(p)
    testo = str(err.value)
    assert parola in testo and "Root object" not in testo and "engine manually" not in testo


def test_poste_excel_con_importi_numerici(tmp_path):
    p = tmp_path / "ListaMovimenti.xlsx"
    df = pd.DataFrame([
        ["Data contabile", "Data valuta", "Addebiti", "Accrediti", "Descrizione operazioni"],
        [datetime(2026, 11, 3), datetime(2026, 11, 3), 1234.5, None, "PAGAMENTO POS SUPERMERCATO"],
        [datetime(2026, 11, 4), datetime(2026, 11, 4), 12.3, None, "PAGAMENTO POS CAFFE"],
        [datetime(2026, 11, 5), datetime(2026, 11, 5), None, 1500, "BONIFICO STIPENDIO"],
    ])
    df.to_excel(p, header=False, index=False)
    lettura = e.leggi(p)
    assert sorted(r.importo for r in lettura.righe) == [-123450, -1230, 150000]
    assert lettura.righe[0].giorno == date(2026, 11, 3)


def test_reimportare_dopo_un_eliminazione(qapp, tmp_path):
    from localfinance.esempi_estratti import crea_esempi
    file = {p.name.split(" - ")[0]: p for p in crea_esempi(tmp_path / "esempi", date(2026, 11, 27))
            if p.suffix == ".csv"}
    conto = b.salva_conto({"nome": "Revolut", "tipo": "corrente", "istituto": "Revolut"})
    lettura = e.leggi(file["Revolut"])
    ie.importa(lettura, conto, ie.prepara(lettura, conto))
    movimenti = b.movimenti()
    tolto = movimenti.iloc[0]
    b.elimina_movimento(tolto["uuid"])
    lettura = e.leggi(file["Revolut"])
    proposte = ie.prepara(lettura, conto)
    eliminate = [p for p in proposte if p.stato == "eliminata"]
    assert len(eliminate) == 1 and not eliminate[0].includi and "eliminata" in eliminate[0].spiegazione
    esito = ie.importa(lettura, conto, proposte)          # nessun errore, l'eliminata resta fuori
    assert esito.importati == 0 and esito.eliminate == 1 and esito.gia_presenti == len(movimenti) - 1
    assert len(b.movimenti()) == len(movimenti) - 1
    eliminate[0].includi = True                            # la rimetti spuntandola
    proposte = ie.prepara(lettura, conto)
    for p in proposte:
        if p.stato == "eliminata":
            p.includi = True
    esito = ie.importa(lettura, conto, proposte)
    assert esito.importati == 1 and len(b.movimenti()) == len(movimenti)


# ------------------------------------------------------------------ casi trovati dal revisore

@pytest.mark.parametrize("valori,attesi", [
    (["12,5", "3.75"], [12.5, 3.75]),                 # colonna mista: cella per cella
    (["1,250.50", "1,300"], [1250.5, 1300]),          # broker inglese
    (["0.500", "1.250"], [0.5, 1.25]),                # lo zero davanti dice che il punto è decimale
    (["1.000.000"], [1_000_000]),                     # più gruppi: migliaia
    (["25,00-", "n.d."], [-25, None]),                # meno finale e «non disponibile»
])
def test_colonne_dei_file(tmp_path, valori, attesi):
    righe = "".join(f"04/03/2026;T{i};1;10;{v}\n" for i, v in enumerate(valori))
    f = _csv(tmp_path, "data;simbolo;quantita;prezzo;costi\n" + righe)
    l = ops.leggi_file(f)
    assert not l.errori
    assert [r["costi"] for r in l.righe] == pytest.approx([abs(a) if a else 0 for a in attesi])


def test_segno_piu_e_zero_davanti():
    assert leggi_numero("+1.500", "importo").valore == 1500
    assert leggi_numero("0.500", "importo").valore == 0.5 and not leggi_numero("0.125", "quantita").ambiguo
    assert leggi_numero("–5", "importo").valore == -5
    assert not leggi_numero("1e3", "quantita").valido and not leggi_numero("nan", "importo").valido


def test_importi_euro_incerti_nei_file(tmp_path):
    f = _csv(tmp_path, "data;simbolo;tipo;importo\n04/03/2026;ENI.MI;dividendo;1.500\n05/03/2026;ENI.MI;dividendo;250\n")
    assert [r["importo"] for r in ops.leggi_file(f).righe] == [1500, 250]


def test_csv_salvato_da_excel_italiano(tmp_path):
    p = tmp_path / "op.csv"
    p.write_bytes("data;simbolo;quantita;prezzo;nota\n04/03/2026;ENI.MI;1;12,5;caffè €\n".encode("cp1252"))
    l = ops.leggi_file(p)
    assert l.righe[0]["nota"] == "caffè €"


def test_excel_numeri_e_testo(tmp_path):
    p = tmp_path / "op.xlsx"
    pd.DataFrame({"data": ["04/03/2026", "05/03/2026"], "simbolo": ["A.MI", "B.MI"], "quantita": [1, 2],
                  "prezzo": [3.75, "1.250,50"]}).to_excel(p, index=False)
    assert [r["prezzo"] for r in ops.leggi_file(p).righe] == pytest.approx([3.75, 1250.5])


def test_excel_revolut_con_descrizione_numerica(tmp_path):
    p = tmp_path / "revolut.xlsx"
    pd.DataFrame({"Tipo": ["CARD_PAYMENT"], "Prodotto": ["Attuale"], "Data di inizio": ["2026-10-01 10:00:00"],
                  "Data di completamento": ["2026-10-01 10:00:00"], "Descrizione": [12345], "Importo": [-2.5],
                  "Costo": [0], "Valuta": ["EUR"], "State": ["COMPLETATO"], "Saldo": [97.5]}).to_excel(p, index=False)
    lettura = e.leggi(p)
    assert lettura.righe[0].importo == -250 and "12345" in lettura.righe[0].descrizione
