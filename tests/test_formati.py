"""Test della formattazione all'italiana e della lettura dei numeri."""

import math

import pytest

from finanza.formati import (
    analizza_numero,
    art,
    conta,
    data_it,
    euro,
    grande,
    importo,
    numero,
    percentuale,
    quantita,
    stile_italiano,
)


def test_importi_e_numeri_all_italiana():
    assert euro(1234.6) == "1.235 €"
    assert euro(1234.5, 2) == "1.234,50 €"
    assert importo(1234.5, "USD") == "1.234,50 $"
    assert importo(10, "sek", 0) == "10 SEK"  # valuta senza simbolo noto: resta la sigla
    assert numero(0.5) == "0,50"
    assert numero(1234567, 0) == "1.234.567"


@pytest.mark.parametrize("funzione", [euro, importo, numero, quantita, percentuale, grande])
def test_valori_mancanti_diventano_un_trattino(funzione):
    assert funzione(None) == "—"
    assert funzione(float("nan")) == "—"
    assert funzione("testo") == "—"


def test_quantita_senza_zeri_inutili():
    assert quantita(12) == "12"
    assert quantita(0.5) == "0,5"
    assert quantita(3.14159265) == "3,1416"
    assert quantita(1234.25) == "1.234,25"
    assert quantita(1000) == "1.000"


def test_percentuale():
    assert percentuale(0.153) == "15,3%"
    assert percentuale(0.153, 0) == "15%"
    assert percentuale(0.153, segno=True) == "+15,3%"
    assert percentuale(-0.0421, 2, segno=True) == "-4,21%"
    assert percentuale(12.5, 0) == "1.250%"


def test_numeri_grandi():
    assert grande(1.234e9) == "1,23 mld"
    assert grande(456.7e6, "USD") == "456,7 mln $"
    assert grande(3.45e12, "USD") == "3.450 mld $"
    assert grande(1800) == "1,8 mila"
    assert grande(-2.5e9) == "-2,50 mld"
    assert grande(270) == "270,00"


def test_conta_singolare_e_plurale():
    assert conta(1, "giorno", "giorni") == "1 giorno"
    assert conta(0, "giorno", "giorni") == "0 giorni"
    assert conta(3025, "giorno", "giorni") == "3.025 giorni"
    assert conta(1.0, "volta", "volte") == "1 volta"
    assert conta(None, "volta", "volte") == "— volte"


def test_data_italiana():
    from datetime import date

    assert data_it(date(2026, 11, 3)) == "03/11/2026"
    assert data_it(None) == "—"
    assert data_it("2026-11-03") == "2026-11-03"  # testo non riconosciuto: resta com'è


@pytest.mark.parametrize("testo, atteso", [
    ("1.234,56", 1234.56),
    ("1,234.56", 1234.56),
    ("12,5", 12.5),
    ("12.5", 12.5),
    ("€ 1.000,00", 1000.0),
    ("15%", 15.0),
    ("-3,2", -3.2),
    ("1'250.75", 1250.75),
    (7, 7.0),
    (2.5, 2.5),
])
def test_analizza_numero(testo, atteso):
    assert analizza_numero(testo) == pytest.approx(atteso)


@pytest.mark.parametrize("testo", [None, "", "  ", "abc", "n.d.", "—", True, "nan"])
def test_analizza_numero_non_numerico(testo):
    assert math.isnan(analizza_numero(testo))


def test_il_punto_delle_migliaia_si_legge_solo_su_richiesta():
    assert analizza_numero("10.000") == 10.0
    assert analizza_numero("10.000", migliaia_con_punto=True) == 10000.0
    assert analizza_numero("1.250.000", migliaia_con_punto=True) == 1250000.0
    assert analizza_numero("10.5", migliaia_con_punto=True) == 10.5  # non è un gruppo di tre cifre
    assert analizza_numero("-2.000", migliaia_con_punto=True) == -2000.0


def test_stile_italiano():
    assert stile_italiano(["10,5", "3"]) is True
    assert stile_italiano(["1.234,56 €"]) is True
    assert stile_italiano(["10.5", "3", None]) is False
    assert stile_italiano(["1,234"]) is False  # tre cifre dopo la virgola: migliaia all'inglese
    assert stile_italiano([]) is False


@pytest.mark.parametrize("preposizione, testo, atteso", [
    ("del", "8%", "dell'8%"),
    ("del", "5%", "del 5%"),
    ("nel", "11%", "nell'11%"),
    ("nel", "80%", "nell'80%"),
    ("nel", "18%", "nel 18%"),
    ("il", "**85%**", "l'**85%**"),
    ("il", "**50%**", "il **50%**"),
    ("Nel", "1%", "Nell'1%"),
    ("del", "1,5%", "dell'1,5%"),
    ("del", "+8%", "del +8%"),
    ("del", "-8%", "del -8%"),
    ("al", "800", "all'800"),
    ("al", "8.500 €", "all'8.500 €"),
    ("al", "11.200 €", "all'11.200 €"),
    ("al", "1.250 €", "al 1.250 €"),
    ("al", "100", "al 100"),
    ("del", "0,5%", "dello 0,5%"),
    ("nel", "0%", "nello 0%"),
    ("Il", "0%", "Lo 0%"),
    ("del", "testo", "del testo"),
    ("con", "8%", "con 8%"),
])
def test_articolo_ed_elisione(preposizione, testo, atteso):
    assert art(preposizione, testo) == atteso
