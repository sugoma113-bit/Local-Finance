import numpy as np
import pytest

from finanza import dati
from finanza.simulazione import Parametri, simula, statistiche_storiche


@pytest.fixture(scope="module")
def rend():
    return dati.rendimenti_log(dati.serie_demo("DEMO · Crescita"))


def test_casualita_zero_percorsi_identici(rend):
    ris = simula(rend, Parametri(anni=5, n_percorsi=200, casualita=0.0))
    assert np.allclose(ris.B, ris.B[0])
    assert np.allclose(ris.max_dd, 0.0)  # tendenza positiva: nessun calo


def test_rendimento_manuale_senza_casualita_e_esatto(rend):
    ris = simula(rend, Parametri(anni=10, n_percorsi=100, casualita=0.0, rendimento_annuo=0.07))
    fin = ris.finale(10_000, 0)
    assert np.allclose(fin, 10_000 * 1.07**10, rtol=1e-9)


def test_versamenti_formula_chiusa(rend):
    # Con casualità 0 e rendimento fisso, confronto con il calcolo mese per mese.
    anni, g, W0, c = 3, 0.06, 5_000.0, 200.0
    ris = simula(rend, Parametri(anni=anni, n_percorsi=100, casualita=0.0, rendimento_annuo=g))
    r_mese = (1 + g) ** (21 / 252) - 1
    w = W0
    for _ in range(anni * 12):
        w = (w + c) * (1 + r_mese)
    assert np.allclose(ris.finale(W0, c), w, rtol=1e-9)


def test_valori_coerenti_con_finale(rend):
    ris = simula(rend, Parametri(anni=4, n_percorsi=300, seed=1))
    V = ris.valori(1000, 150)
    assert V.shape == (300, 4 * 12 + 1)
    assert np.allclose(V[:, -1], ris.finale(1000, 150))
    assert np.allclose(V[:, 0], 1000)


def test_riproducibile_con_seed(rend):
    a = simula(rend, Parametri(anni=3, n_percorsi=500, seed=7))
    b = simula(rend, Parametri(anni=3, n_percorsi=500, seed=7))
    c = simula(rend, Parametri(anni=3, n_percorsi=500, seed=8))
    assert np.array_equal(a.B, b.B)
    assert not np.array_equal(a.B, c.B)


def test_piu_casualita_piu_dispersione(rend):
    basso = simula(rend, Parametri(anni=5, n_percorsi=2000, casualita=0.5, seed=3))
    alto = simula(rend, Parametri(anni=5, n_percorsi=2000, casualita=1.5, seed=3))
    s1, s2 = basso.statistiche(10_000, 0), alto.statistiche(10_000, 0)
    assert (s2["p90"] - s2["p10"]) > (s1["p90"] - s1["p10"])
    assert s2["dd_mediano"] > s1["dd_mediano"]


def test_percentili_ordinati(rend):
    ris = simula(rend, Parametri(anni=5, n_percorsi=1000))
    s = ris.statistiche(10_000, 100, obiettivo=50_000)
    assert s["p05"] <= s["p10"] <= s["p25"] <= s["mediana"] <= s["p75"] <= s["p90"] <= s["p95"]
    assert 0 <= s["prob_perdita"] <= 1 and 0 <= s["prob_obiettivo"] <= 1
    assert s["versato"] == 10_000 + 100 * 60


@pytest.mark.parametrize("metodo", ["blocchi", "gaussiano"])
def test_metodi_e_mediana_vicina_al_rendimento_storico(rend, metodo):
    st = statistiche_storiche(rend)
    ris = simula(rend, Parametri(anni=10, n_percorsi=4000, metodo=metodo, seed=5))
    s = ris.statistiche(10_000, 0)
    atteso = 10_000 * (1 + st["rendimento_annuo"]) ** 10
    # la mediana dei percorsi stia nello stesso ordine di grandezza della tendenza storica
    assert 0.5 * atteso < s["mediana"] < 1.8 * atteso


def test_versamento_necessario_raggiunge_probabilita(rend):
    ris = simula(rend, Parametri(anni=8, n_percorsi=3000, seed=11))
    W0, T = 2_000.0, 40_000.0
    for p in (0.5, 0.7, 0.9):
        c = ris.versamento_necessario(W0, T, p)
        frazione = np.mean(ris.finale(W0, c) >= T - 1e-6)
        assert frazione >= p - 1e-9
        # e non è sprecato: con un versamento un po' più basso la probabilità scende
        if c > 1:
            assert np.mean(ris.finale(W0, c * 0.9) >= T) < frazione + 1e-12
    # più certezza richiede più versamento
    assert ris.versamento_necessario(W0, T, 0.9) >= ris.versamento_necessario(W0, T, 0.5)


def test_versamento_necessario_zero_se_gia_raggiunto(rend):
    ris = simula(rend, Parametri(anni=5, n_percorsi=500, casualita=0.0, rendimento_annuo=0.05))
    assert ris.versamento_necessario(100_000, 50_000, 0.9) == 0.0


def test_ventaglio_forma(rend):
    ris = simula(rend, Parametri(anni=2, n_percorsi=300))
    f = ris.ventaglio(1000, 50)
    assert list(f.columns) == ["p10", "p25", "p50", "p75", "p90", "versato"]
    assert len(f) == 2 * 12 + 1
    assert f["versato"].iloc[-1] == 1000 + 50 * 24
    assert (f["p10"] <= f["p90"] + 1e-9).all()


def test_grandi_dimensioni_memoria_e_tempo(rend):
    import time

    t0 = time.time()
    ris = simula(rend, Parametri(anni=30, n_percorsi=10_000))
    assert ris.B.shape == (10_000, 361)
    assert time.time() - t0 < 60


@pytest.mark.parametrize(
    "kw",
    [
        {"anni": 0},
        {"anni": 51},
        {"n_percorsi": 10},
        {"casualita": -1},
        {"casualita": 6},
        {"metodo": "magia"},
        {"rendimento_annuo": -1.0},
        {"lunghezza_blocco": 0},
    ],
)
def test_parametri_non_validi(rend, kw):
    with pytest.raises(ValueError):
        simula(rend, Parametri(**kw))


def test_storico_troppo_corto():
    with pytest.raises(ValueError):
        simula(np.zeros(10), Parametri())
