import json
from datetime import date

import pandas as pd
import pytest

from finanza import assistente, db, skill


def _chiamata(nome, argomenti):
    return {"message": {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": nome, "arguments": argomenti}}]}}


def _risposta(contenuto):
    return {"message": {"role": "assistant", "content": contenuto}}


def test_url_base(monkeypatch):
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    assert assistente.url_base() == "http://127.0.0.1:11434"
    monkeypatch.setenv("OLLAMA_HOST", "localhost")
    assert assistente.url_base() == "http://localhost:11434"
    monkeypatch.setenv("OLLAMA_HOST", "http://192.168.1.5:9999/")
    assert assistente.url_base() == "http://192.168.1.5:9999"


def test_modelli_e_predefinito(ollama_finto):
    nomi = assistente.modelli_disponibili()
    assert "qwen3:8b" in nomi
    assert assistente.modello_predefinito(nomi) == "qwen3:8b"
    assert assistente.modello_predefinito(["nomic-embed-text:latest"]) is None
    assert assistente.modello_predefinito(["foo:1b", "bar:2b"]) == "foo:1b"


def test_ollama_non_raggiungibile():
    with pytest.raises(assistente.ErroreOllama, match="Non riesco a contattare"):
        assistente.modelli_disponibili(timeout=1)
    with pytest.raises(assistente.ErroreOllama):
        assistente.chiedi([{"role": "user", "content": "ciao"}], "qwen3:8b", timeout=1)


def test_errori_http(ollama_finto):
    ollama_finto.copione = [(404, {"error": "model 'x' not found"})]
    with pytest.raises(assistente.ErroreOllama, match="non è installato"):
        assistente.chiedi([{"role": "user", "content": "ciao"}], "x")
    ollama_finto.copione = [(400, {"error": "registry.ollama.ai/library/gemma3:4b does not support tools"})]
    with pytest.raises(assistente.ErroreOllama, match="non sa usare gli strumenti"):
        assistente.chiedi([{"role": "user", "content": "ciao"}], "gemma3:4b")


def test_richiesta_contiene_sistema_contesto_e_strumenti(ollama_finto):
    db.salva_prezzi("VWCE.DE", pd.Series([1.0, 2.0], index=pd.to_datetime(["2025-01-02", "2025-01-03"])))
    db.salva_posizioni(pd.DataFrame([{"ticker": "VWCE.DE", "quantita": 1, "prezzo_carico": 1}]))
    ollama_finto.copione = [_risposta("<think>ragiono...</think>Ciao! Come posso aiutarti?")]
    r = assistente.chiedi([{"role": "system", "content": "vecchio"}, {"role": "user", "content": "ciao"}], "qwen3:8b")
    assert r.testo == "Ciao! Come posso aiutarti?" and r.traccia == []
    assert [m["role"] for m in r.messaggi] == ["user", "assistant"]  # il messaggio di sistema non torna indietro
    richiesta = ollama_finto.richieste[0]
    assert richiesta["model"] == "qwen3:8b" and richiesta["stream"] is False
    assert richiesta["options"]["num_ctx"] == assistente.CONTESTO_TOKEN
    sistema = richiesta["messages"][0]
    assert sistema["role"] == "system" and "vecchio" not in sistema["content"]
    assert "VWCE.DE" in sistema["content"] and "posizioni salvate = 1" in sistema["content"]
    assert f"{date.today():%d/%m/%Y}" in sistema["content"]
    assert [t["function"]["name"] for t in richiesta["tools"]] == list(skill.SKILL)


def test_ciclo_con_skill(ollama_finto):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "demo · crescita", "anni": 5, "capitale_iniziale": 1000,
                                     "versamento_mensile": "100,5", "casualita": 1, "obiettivo": 9000}),
        _risposta("Il valore tipico è circa X."),
    ]
    passi = []
    r = assistente.chiedi([{"role": "user", "content": "simula"}], "qwen3:8b", su_passo=passi.append)
    assert r.testo == "Il valore tipico è circa X." and passi == ["Simulazione di scenari"]
    assert len(r.traccia) == 1 and r.traccia[0]["strumento"] == "simula_scenari"
    ris = r.traccia[0]["risultato"]
    assert "errore" not in ris and ris["strumento"] == "DEMO · Crescita" and ris["dati_fittizi"] is True
    # il secondo invio a Ollama contiene il risultato della skill
    seconda = ollama_finto.richieste[1]["messages"]
    assert seconda[-1]["role"] == "tool" and seconda[-1]["tool_name"] == "simula_scenari"
    assert json.loads(seconda[-1]["content"])["strumento"] == "DEMO · Crescita"
    assert seconda[-2]["tool_calls"][0]["function"]["name"] == "simula_scenari"


def test_argomenti_come_stringa_e_chiamata_scritta_nel_testo(ollama_finto):
    ollama_finto.copione = [
        _chiamata("simula_scenari", json.dumps({"strumento": "DEMO · Prudente", "anni": 3})),
        _risposta("ok"),
    ]
    r = assistente.chiedi([{"role": "user", "content": "x"}], "m")
    assert "errore" not in r.traccia[0]["risultato"]
    # modello che non usa il campo tool_calls ma scrive la chiamata come JSON
    ollama_finto.copione = [
        _risposta('<think>uso lo strumento</think>```json\n{"name": "spiega_termine", "arguments": {"termine": "RSI"}}\n```'),
        _risposta("L'RSI è un indicatore."),
    ]
    r = assistente.chiedi([{"role": "user", "content": "cos'è l'RSI?"}], "m")
    assert r.traccia[0]["strumento"] == "spiega_termine" and r.traccia[0]["risultato"]["definizioni"]
    assert r.testo == "L'RSI è un indicatore."
    # un JSON qualsiasi che non è una chiamata resta testo
    ollama_finto.copione = [_risposta('{"name": "pippo", "arguments": {}}')]
    r = assistente.chiedi([{"role": "user", "content": "x"}], "m")
    assert r.traccia == [] and "pippo" in r.testo


def test_errori_delle_skill_tornano_al_modello(ollama_finto):
    ollama_finto.copione = [
        _chiamata("simula_scenari", {"strumento": "NON ESISTE", "anni": 5}),
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita", "anni": 500}),
        _chiamata("strumento_inventato", {}),
        _chiamata("simula_scenari", {"strumento": "DEMO · Crescita", "anni": "boh"}),
        _risposta("mi dispiace"),
    ]
    r = assistente.chiedi([{"role": "user", "content": "x"}], "m")
    errori = [t["risultato"].get("errore", "") for t in r.traccia]
    assert "non disponibile" in errori[0] and "al massimo 40" in errori[1]
    assert "sconosciuta" in errori[2] and "non è un numero" in errori[3]
    assert r.testo == "mi dispiace"


def test_troppi_giri_e_risposta_vuota(ollama_finto):
    ollama_finto.copione = [_chiamata("elenca_strumenti", {}) for _ in range(10)]
    r = assistente.chiedi([{"role": "user", "content": "x"}], "m", max_giri=3)
    assert "troppi passaggi" in r.testo and len(r.traccia) == 3
    ollama_finto.copione = [_risposta("<think>solo pensiero</think>")]
    assert "non ha prodotto" in assistente.chiedi([{"role": "user", "content": "x"}], "m").testo
    ollama_finto.copione = [_risposta("ragionamento senza apertura</think>Risposta vera.")]
    assert assistente.chiedi([{"role": "user", "content": "x"}], "m").testo == "Risposta vera."


def test_la_cronologia_lunga_viene_ridotta(ollama_finto):
    lunga = []
    for i in range(30):
        lunga += [{"role": "user", "content": f"domanda {i}"}, {"role": "assistant", "content": f"risposta {i}"}]
    lunga.append({"role": "user", "content": "ultima"})
    ollama_finto.copione = [_risposta("fatto")]
    r = assistente.chiedi(lunga, "m")
    inviati = ollama_finto.richieste[0]["messages"]
    assert len(inviati) <= assistente.MAX_MESSAGGI + 1 and inviati[0]["role"] == "system"
    assert inviati[1]["role"] == "user" and inviati[-1]["content"] == "ultima"
    assert len(r.messaggi) == 62  # all'utente resta la conversazione intera
    solo_strumenti = [{"role": "user", "content": "u"}] + [{"role": "tool", "content": "t"}] * 40
    assert assistente._riduci(solo_strumenti) == [{"role": "user", "content": "u"}]


def test_risultati_troppo_lunghi_vengono_accorciati():
    grande = {"voci": [{"n": i, "testo": "x" * 50} for i in range(400)]}
    testo = assistente._per_il_modello(grande)
    assert len(testo) <= assistente.MAX_CARATTERI_STRUMENTO + 40 and "non mostrati" in testo
    piccolo = {"a": [1, 2, 3], "b": {"c": "ok"}}
    assert json.loads(assistente._per_il_modello(piccolo)) == piccolo


def test_commenta_scheda(ollama_finto):
    ollama_finto.copione = [_risposta("<think>.</think>Lo strumento è salito del 10%."), _risposta("")]
    testo = assistente.commenta_scheda({"strumento": "X", "rendimento_annuo_medio_pct": 10.0}, "qwen3:8b")
    assert testo == "Lo strumento è salito del 10%."
    richiesta = ollama_finto.richieste[0]
    assert "tools" not in richiesta and '"strumento": "X"' in richiesta["messages"][1]["content"]
    with pytest.raises(assistente.ErroreOllama, match="non ha prodotto un commento"):
        assistente.commenta_scheda({}, "qwen3:8b")
