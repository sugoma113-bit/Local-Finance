import json, time, urllib.parse, urllib.request
BASE = "https://registers.esma.europa.eu/solr/esma_registers_firds/select"
def q(params, mostra=3):
    url = BASE + "?" + urllib.parse.urlencode(params, doseq=True)
    t = time.time()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sonda"}), timeout=60) as r:
            d = json.loads(r.read())
        print(f"\n### {params} in {time.time()-t:.1f}s keys={list(d)}")
        if "grouped" in d:
            g = d["grouped"]["isin"]
            print("ngroups", g.get("ngroups"), "matches", g.get("matches"), "groups", len(g["groups"]))
            for gr in g["groups"][:mostra]:
                dl = gr["doclist"]
                print(gr["groupValue"], dl["numFound"], [(x.get("mic"), x.get("gnr_full_name"), x.get("status")) for x in dl["docs"][:4]])
        else:
            r = d.get("response", {})
            print("numFound", r.get("numFound"))
            for x in r.get("docs", [])[:mostra]:
                print({k: x.get(k) for k in ("isin","mic","gnr_full_name","gnr_cfi_code","status","mrkt_trdng_start_date","lei")})
    except Exception as e:
        print(f"\n### {params} -> ERRORE {e} in {time.time()-t:.1f}s")
q({"q": "gnr_full_name:msci* AND gnr_full_name:world*", "fq": "gnr_cfi_code:CE*", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:vanguard* AND gnr_full_name:all* AND gnr_full_name:world*", "fq": "gnr_cfi_code:CE* AND NOT status:TERM", "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:vanguard* AND gnr_full_name:all* AND gnr_full_name:world*", "fq": ["gnr_cfi_code:CE*", "-status:TERM"], "rows": 3, "wt": "json"})
q({"q": "gnr_full_name:msci* AND gnr_full_name:world*", "fq": ["gnr_cfi_code:CE*", "-status:TERM"], "rows": 40, "wt": "json", "group": "true", "group.field": "isin", "group.limit": 50, "group.ngroups": "true"})
q({"q": "gnr_full_name:ferrari*", "fq": ["(gnr_cfi_code:ES* OR gnr_cfi_code:EP*)", "-status:TERM"], "rows": 40, "wt": "json", "group": "true", "group.field": "isin", "group.limit": 50, "group.ngroups": "true"})
q({"q": "gnr_full_name:ferrari*", "fq": ["(gnr_cfi_code:ES* OR gnr_cfi_code:EP*)", "-status:TERM", "{!collapse field=isin}"], "rows": 40, "wt": "json"})
q({"q": "gnr_full_name:s* AND gnr_full_name:p* AND gnr_full_name:500*", "fq": ["gnr_cfi_code:CE*", "-status:TERM"], "rows": 40, "wt": "json", "group": "true", "group.field": "isin", "group.limit": 1, "group.ngroups": "true"})
q({"q": "isin:IE00BK5BQT80", "fq": ["-status:TERM"], "rows": 100, "wt": "json"}, mostra=100)
