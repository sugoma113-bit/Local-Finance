import json, time, urllib.parse, urllib.request
BASE = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
def q(params):
    url = BASE + "?" + urllib.parse.urlencode(params)
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sonda"}), timeout=60) as r:
            d = json.loads(r.read())
        docs = d.get("response", {}).get("docs", [])
        print(f"\n### {params} -> {d.get('response',{}).get('numFound')} in {time.time()-t:.1f}s")
        for x in docs[:3]:
            print({k: x.get(k) for k in ("isin","mic","gnr_full_name","gnr_cfi_code","gnr_notional_curr_code","status")})
    except Exception as e:
        print(f"\n### {params} -> ERRORE {e} in {time.time()-t:.1f}s")
q({"q": "isin:IE00BK5BQT80", "rows": 3, "wt": "json"})
q({"q": "isin:IE00BK5BQT80", "rows": 1, "wt": "json", "fl": "*"})
q({"q": "gnr_full_name:Vanguard*", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:VANGUARD*", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:/[Vv][Aa][Nn][Gg][Uu][Aa][Rr][Dd].*/", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:/[Vv][Aa][Nn][Gg][Uu][Aa][Rr][Dd]\\ [Ff][Tt][Ss][Ee].*/", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:Vanguard*", "fq": "gnr_cfi_code:CE*", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:Vanguard\\ FTSE*", "rows": 3, "wt": "json"})
q({"q": "Vanguard FTSE All-World", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name_exact:Vanguard*", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:*World*", "fq": "gnr_cfi_code:CE*", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:FERRARI*", "fq": "gnr_cfi_code:ES*", "rows": 3, "wt": "json"})
