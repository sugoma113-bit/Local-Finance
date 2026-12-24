"""Tappa I: assistente con tre ruoli (analista, verificatore, critico) e controllo dei numeri del programma."""

from __future__ import annotations

import json

import pytest

from finanza import assistente

DATI = {"strumento": "DEMO · Crescita", "valore_tipico": 12345.67, "rendimento_annuo": 0.052,
        "probabilita_obiettivo": 0.64, "dati_fittizi": True}


def _chiamata(nome, argomenti):
    return {"message": {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": nome, "arguments": argomenti}}]}}


def _risposta(contenuto):
    return {"message": {"role": "assistant", "content": contenuto}}


@pytest.fixture()
def skill_fissa(monkeypatch):
    monkeypatch.setattr(assistente.skill, "esegui", lambda nome, args, percorso=None: dict(DATI))


# ---------------------------------------------------------------------------------- controllo dei numeri

def test_numeri_italiani_date_anni_e_percentuali():
    t = ("Il 23/12/2026 alle 15:42 il valore è 12.345,67 € (+5,2% l'anno). In 10 anni, dal 2016, la "
         "probabilità è del 64%. 1. primo punto")
    n = assistente.numeri_nel_testo(t)
    assert [x["testo"] for x in n] == ["12.345,67", "+5,2%", "64%"]
    c = assistente.controlla_numeri(t, [{"strumento": "x", "argomenti": {}, "risultato": DATI}])
    assert c == {"totale": 3, "trovati": 3, "non_trovati": []}
    c = assistente.controlla_numeri("Varrà 20.000 € con il 7,5%.", [{"risultato": DATI, "argomenti": {}}])
    assert c["non_trovati"] == ["20.000", "7,5%"]


def test_arrotondamenti_accettati():
    traccia = [{"risultato": {"rendimento": 0.12345, "w": 1234.5678}, "argomenti": {}}]
    assert assistente.controlla_numeri("Rende il 12,3% e vale 1.234,57 €, circa 1.235 €.", traccia)["non_trovati"] \
        == []
    assert assistente.controlla_numeri("Rende il 12,9%.", traccia)["non_trovati"] == ["12,9%"]


def test_fonti_dalle_skill_usate():
    traccia = [{"strumento": "simula_scenari", "argomenti": {"strumento": "DEMO · Crescita"}, "risultato": {}},
               {"strumento": "simula_scenari", "argomenti": {"strumento": "DEMO · Crescita"}, "risultato": {}},
               {"strumento": "stato_portafoglio", "argomenti": {}, "risultato": {"errore": "vuoto"}}]
    f = assistente.fonti(traccia)
    assert len(f) == 2 and "DEMO · Crescita" in f[0] and "non riuscito" in f[1]


# ---------------------------------------------------------------------------------- i tre ruoli

def test_risposta_giusta_basta_il_verificatore(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 12.345,67 € (rendimento 5,2% l'anno, dati DEMO)."),
        _risposta(json.dumps({"esito": "ok", "problemi": []})),
    ]
    passi = []
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "simula"}], "qwen3:8b", su_passo=passi.append)
    assert r.testo.startswith("Il valore tipico è 12.345,67")
    c = r.controlli
    assert c["ruoli"] == ["analista", "verificatore"] and c["esito"] == "ok" and not c["corretta"]
    assert c["numeri"] == {"totale": 2, "trovati": 2, "non_trovati": []} and c["fonti"]
    assert any(p.startswith("Verificatore") for p in passi)
    verifica = ollama_finto.richieste[2]
    assert verifica["format"] == "json" and "BOZZA" in verifica["messages"][1]["content"]
    assert "12345.67" in verifica["messages"][1]["content"]          # il verificatore vede i dati
    assert len(ollama_finto.richieste) == 3                            # il critico non serve


def test_numero_inventato_corretto_dal_critico(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 15.000 € e la probabilità è del 64%."),
        _risposta(json.dumps({"esito": "da_correggere", "problemi": ["15.000 non è nei dati"]})),
        _risposta("Il valore tipico è 12.345,67 € e la probabilità è del 64%. Sono dati DEMO e scenari, "
                  "non previsioni."),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "simula"}], "qwen3:8b")
    c = r.controlli
    assert c["ruoli"] == ["analista", "verificatore", "critico"] and c["corretta"] and c["esito"] == "ok"
    assert "12.345,67" in r.testo and "15.000" not in r.testo
    assert any("15.000" in p for p in c["problemi"])
    assert r.messaggi[-1]["content"] == r.testo                     # la conversazione ricorda la versione corretta
    critico = ollama_finto.richieste[3]["messages"][1]["content"]
    assert "PROBLEMI" in critico and "15.000" in critico


def test_se_il_critico_peggiora_resta_la_bozza(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 15.000 €."),
        _risposta("non è json"),
        _risposta("Il valore tipico è 18.000 € o forse 21.000 €."),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "simula"}], "qwen3:8b")
    assert r.testo == "Il valore tipico è 15.000 €." and r.controlli["esito"] == "da_controllare"


def test_saluto_senza_numeri_niente_verifica(ollama_finto):
    ollama_finto.copione = [_risposta("Ciao! Su quale strumento vuoi lavorare?")]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "ciao"}], "qwen3:8b")
    assert r.controlli["ruoli"] == ["analista"] and len(ollama_finto.richieste) == 1


def test_numeri_senza_strumenti_vanno_controllati(ollama_finto):
    ollama_finto.copione = [
        _risposta("L'S&P 500 rende il 10% l'anno."),
        _risposta(json.dumps({"esito": "da_correggere", "problemi": ["nessun dato"]})),
        _risposta("Non ho dati nell'app per dirlo: posso calcolarlo se aggiungi lo strumento."),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "quanto rende?"}], "qwen3:8b")
    assert "Non ho dati" in r.testo and r.controlli["corretta"] and r.controlli["fonti"] == []


def test_un_secondo_modello_per_verificare(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Valore tipico 12.345,67 €."),
        _risposta(json.dumps({"esito": "ok", "problemi": []})),
    ]
    assistente.chiedi_con_verifica([{"role": "user", "content": "x"}], "qwen3:8b", modello_verifica="llama3.1:8b")
    assert ollama_finto.richieste[2]["model"] == "llama3.1:8b"


# ---------------------------------------------------------------------------------- pagina

def test_pagina_assistente(qtbot, ollama_finto, skill_fissa):
    from localfinance.pagina_assistente import PaginaAssistente
    from localfinance.preferenze import Preferenze
    p = PaginaAssistente(Preferenze())
    qtbot.addWidget(p)
    p.resize(1000, 800)
    p.show()
    qtbot.waitUntil(lambda: p.scelta_modello.count() == 2, timeout=5000)   # niente modelli «embed»
    assert p.scelta_modello.currentText() == "qwen3:8b" and p.pulsante_invia.isEnabled()
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 12.345,67 €."),
        _risposta(json.dumps({"esito": "ok", "problemi": []})),
    ]
    p.domanda.setPlainText("Simula la crescita")
    assert p.invia() is not None
    assert not p.pulsante_invia.isEnabled()
    qtbot.waitUntil(lambda: p._lavoro is None, timeout=10000)
    testo = p.chat.toPlainText()
    assert "Simula la crescita" in testo and "12.345,67" in testo and "presenti nei dati dell'app: 1 su 1" in testo
    assert "Verificata" in testo
    assert "Fonti:" in testo and p.pulsante_invia.isEnabled()
    # Ollama spento: messaggio chiaro, la domanda si può rifare
    ollama_finto.copione = [(500, {"error": "guasto"})]
    p.invia("di nuovo")
    qtbot.waitUntil(lambda: p._lavoro is None, timeout=10000)
    assert "Non riuscito" in p.chat.toPlainText() and p.messaggi[-1]["role"] != "user" or \
        p.messaggi[-1]["content"] != "di nuovo"
    p.nuova()
    assert p.voci == [] and p.messaggi == []


def test_pagina_senza_ollama(qtbot, monkeypatch):
    from localfinance.pagina_assistente import PaginaAssistente
    from localfinance.preferenze import Preferenze
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")
    p = PaginaAssistente(Preferenze())
    qtbot.addWidget(p)
    p.show()
    qtbot.waitUntil(lambda: "ollama.com" in p.stato_ollama.text(), timeout=8000)
    assert not p.pulsante_invia.isEnabled() and p.invia("ciao") is None


def test_segno_unita_e_formati():
    dati_ = [{"risultato": {"ENI": {"variazione_pct": -5.2, "prezzo": 14.2, "volatilita_annua_pct": 27.0},
                            "utile_eur": 500.0, "valore_eur": 1950.0, "capitale": 2500000.0}, "argomenti": {}}]
    c = assistente.controlla_numeri
    assert c("ENI è salito del 5,2%.", dati_)["non_trovati"] == ["5,2%"]            # verso sbagliato
    assert c("ENI è sceso del 5,2%.", dati_)["non_trovati"] == []
    assert c("Hai perso −500 €.", dati_)["non_trovati"] == ["-500"]
    assert c("La volatilità è il 14,2%.", dati_)["non_trovati"] == ["14,2%"]        # 14,2 è un prezzo
    assert c("La volatilità è il 27%.", dati_)["non_trovati"] == []
    assert c("Il portafoglio vale 1.950 €.", dati_)["totale"] == 1                  # non è un anno
    assert c("Capitale di 2,5 milioni.", dati_)["non_trovati"] == []
    assert c("Vale 1,950.00 euro.", dati_)["non_trovati"] == []                     # all'inglese
    assert c("Il 22 dicembre l'S&P 500 e il FTSE MIB erano aperti.", dati_)["totale"] == 0
    assert c("Lo stop è a 9 € e il prezzo a 11 €.", dati_)["totale"] == 2           # piccoli con unità: controllati


def test_solo_ollama_su_questo_computer(monkeypatch):
    assert assistente.indirizzo_permesso("http://127.0.0.1:11434")
    assert assistente.indirizzo_permesso("http://localhost:11434")
    assert not assistente.indirizzo_permesso("http://ollama.example.com:11434")
    assert not assistente.indirizzo_permesso("http://8.8.8.8:11434")
    assert not assistente.indirizzo_permesso("http://192.168.1.5:11434")
    monkeypatch.setenv("LOCALFINANCE_OLLAMA_RETE_LOCALE", "1")
    assert assistente.indirizzo_permesso("http://192.168.1.5:11434")
    assert not assistente.indirizzo_permesso("http://8.8.8.8:11434")
    monkeypatch.setenv("OLLAMA_HOST", "http://ollama.example.com")
    with pytest.raises(assistente.ErroreOllama, match="solo con Ollama su questo computer"):
        assistente.modelli_disponibili()


def test_verificatore_illeggibile_o_spento_resta_la_bozza(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 12.345,67 €."),
        _risposta("boh"), _risposta("{}"),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "x"}], "qwen3:8b")
    assert r.controlli["esito"] == "non_verificato" and "leggibile" in r.controlli["nota"]
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 12.345,67 €."),
        (500, {"error": "out of memory"}),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "x"}], "qwen3:8b")
    assert r.testo == "Il valore tipico è 12.345,67 €." and r.controlli["esito"] == "non_verificato"


def test_critico_che_sostituisce_un_errore_con_un_altro_scartato(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 15.000 €."),
        _risposta(json.dumps({"esito": "da_correggere", "problemi": ["numero sbagliato"]})),
        _risposta("Il valore tipico è 16.000 €."),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "x"}], "qwen3:8b")
    assert r.testo == "Il valore tipico è 15.000 €." and r.controlli["esito"] == "da_controllare"


def test_interrotta_resta_la_bozza(ollama_finto, skill_fissa):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita"}),
        _risposta("Il valore tipico è 12.345,67 €."),
    ]
    r = assistente.chiedi_con_verifica([{"role": "user", "content": "x"}], "qwen3:8b", annullato=lambda: True)
    assert r.controlli["esito"] == "non_verificato" and len(ollama_finto.richieste) == 2


def test_pagina_interrompi(qtbot, ollama_finto, skill_fissa, monkeypatch):
    import threading
    from localfinance.pagina_assistente import PaginaAssistente
    from localfinance.preferenze import Preferenze
    p = PaginaAssistente(Preferenze())
    qtbot.addWidget(p)
    p.show()
    qtbot.waitUntil(lambda: p.scelta_modello.count() == 2, timeout=5000)
    via = threading.Event()
    vero = assistente.chiedi_con_verifica
    monkeypatch.setattr(assistente, "chiedi_con_verifica", lambda *a, **k: (via.wait(5), vero(*a, **k))[1])
    ollama_finto.copione = [_risposta("Ciao!")]
    p.invia("prima")
    assert p.pulsante_interrompi.isVisible() and not p.pulsante_nuova.isEnabled()
    p.interrompi()
    assert p._lavoro is None and p.pulsante_invia.isEnabled() and "interrotta" in p.chat.toPlainText()
    assert p.messaggi == []
    via.set()
    qtbot.waitUntil(lambda: not p._abbandonati, timeout=8000)
    assert "Ciao!" not in p.chat.toPlainText()               # la risposta abbandonata non compare


def test_ollama_host_zero_e_ipv6(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0")
    assert assistente.url_base() == "http://127.0.0.1:11434"
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0:12345")
    assert assistente.url_base() == "http://127.0.0.1:12345"
    monkeypatch.setenv("OLLAMA_HOST", "::1")
    assert assistente.url_base() == "http://[::1]:11434" and assistente.indirizzo_permesso(assistente.url_base())
