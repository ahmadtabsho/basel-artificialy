import pathlib

root = pathlib.Path(__file__).resolve().parent.parent / "elsinore"
f = root / "extract.py"
s = f.read_text(encoding="utf-8")
old = '''                "SNC", "KG", "& Co. KG", "BV", "NV"]'''
new = '''                "SNC", "KG", "& Co. KG", "BV", "NV",
                # valid spellings that must never be rewritten
                "SRL", "Srl", "SpA", "SPA", "S.P.A.", "SARL", "S.A.R.L.", "Sarl", "SPRL", "BVBA", "SL", "S.L.",
                "S.L.U.", "SLU", "Ltd.", "Limited", "PLC", "plc", "LLC", "Inc.", "SE", "OHG", "OG", "e.V.", "AB",
                "ApS", "A/S", "AS", "Oyj", "Lda", "Unipessoal Lda", "EURL", "SCS", "SCA", "SAS.", "S.A.S.", "Sàrl.",
                "Sagl.", "AG.", "SA.", "GmbH.", "KGaA", "GbR", "UG", "eG", "Ltda.", "S.C.", "SC"]'''
assert old in s
f.write_text(s.replace(old, new), encoding="utf-8")
print("patched")
