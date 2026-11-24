import io

import pytest

from finanza import importazione as imp


def test_modello_csv_si_legge():
    df = imp.leggi_csv_posizioni(io.StringIO(imp.MODELLO_CSV))
    assert list(df["ticker"]) == ["ESEMPIO1", "ESEMPIO2"]
    assert df["prezzo_carico"].tolist() == [100.0, 50.0]
    assert df["prezzo_attuale"].tolist() == [105.5, 48.2]
    assert df["tipo"].tolist() == ["Azione", "PAC"]
    assert df["stop_pct"].iloc[0] == 15 and df["stop_pct"].isna().iloc[1]


def test_formati_diversi_e_alias():
    testo = "Simbolo,Quantità,Carico,Prezzo,Stop\nAAA,\"1.234,5\",\"1.000,25 €\",12.5,10%\n"
    df = imp.leggi_csv_posizioni(io.StringIO(testo))
    assert df["ticker"].iloc[0] == "AAA"
    assert df["quantita"].iloc[0] == pytest.approx(1234.5)
    assert df["prezzo_carico"].iloc[0] == pytest.approx(1000.25)
    assert df["prezzo_attuale"].iloc[0] == pytest.approx(12.5)
    assert df["stop_pct"].iloc[0] == pytest.approx(10.0)
    assert df["tipo"].iloc[0] == "Azione"


def test_errori():
    with pytest.raises(imp.ErroreImportazione, match="ticker"):
        imp.leggi_csv_posizioni(io.StringIO("a;b\n1;2\n"))
    with pytest.raises(imp.ErroreImportazione):
        imp.leggi_csv_posizioni(io.StringIO("ticker;nome\n"))
