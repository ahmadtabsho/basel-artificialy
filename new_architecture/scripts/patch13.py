import pathlib

root = pathlib.Path(__file__).resolve().parent.parent / "elsinore"
f = root / "extract.py"
s = f.read_text(encoding="utf-8")
old = '''_NUM_LBL = re.compile(r"(?i)(rechnung|facture|fattura|invoice|factuur|fatura|factura|lasku)"'''
new = '''_NUM_LBL = re.compile(r"(?i)(rechnung|facture|fattura|invoice|factuur|fatura|factura|lasku|n°\\s?documento|"
                      r"numero documento|documento n|beleg-?nr|belegnummer|document no|n°\\s?document|n°\\s?de facture|"
                      r"rechnungsnummer|numéro de facture|numero fattura)"'''
assert old in s
f.write_text(s.replace(old, new), encoding="utf-8")
print("patched")
