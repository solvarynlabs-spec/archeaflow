import csv, os, sys
B = sys.argv[1]
rd = lambda f: list(csv.DictReader((l for l in open(f"{B}/{f}") if not l.startswith('#')), delimiter='\t'))
sul, cgc = rd("sulfatase_table.tsv"), rd("cgc_gene_table.tsv")

clustered = {(r["genome_id"], r["gene_id"]) for r in cgc if r["is_sulfatase"] == "True"}
cgc_of = {(r["genome_id"], r["gene_id"]): r["cgc_id"] for r in cgc}

genomes = sorted({r["genome_id"] for r in sul})
print("Q1  Is the clustered fraction concentrated or even?\n")
print(f"    {'genome':<10}{'total':>7}{'clustered':>11}{'%':>8}")
for g in genomes:
    tot = sum(1 for r in sul if r["genome_id"] == g)
    cl  = sum(1 for r in sul if r["genome_id"] == g and (g, r["target_id"]) in clustered)
    print(f"    {g:<10}{tot:>7}{cl:>11}{100*cl/tot:>7.1f}%")
tot = len(sul); cl = sum(1 for r in sul if (r["genome_id"], r["target_id"]) in clustered)
print(f"    {'ALL':<10}{tot:>7}{cl:>11}{100*cl/tot:>7.1f}%")

print("\nQ2  Are clustered sulfatases a distinct subfamily subset?\n")
from collections import Counter
inside  = Counter(r["sulfatase_subfamily_token"] for r in sul
                  if (r["genome_id"], r["target_id"]) in clustered)
outside = Counter(r["sulfatase_subfamily_token"] for r in sul
                  if (r["genome_id"], r["target_id"]) not in clustered)
print(f"    distinct tokens inside CGCs : {len(inside)}")
print(f"    distinct tokens outside     : {len(outside)}")
print(f"    tokens ONLY inside          : {sorted(set(inside) - set(outside))}")
print()
print(f"    {'token':<10}{'inside':>8}{'outside':>9}{'enrichment':>12}")
for tok, n in inside.most_common():
    o = outside.get(tok, 0)
    rate_in = n / cl
    rate_out = o / (tot - cl) if tot > cl else 0
    e = f"{rate_in/rate_out:.1f}x" if rate_out else "inside only"
    print(f"    {tok:<10}{n:>8}{o:>9}{e:>12}")

print("\nQ3  What sits beside them?\n")
members = {}
for r in cgc:
    members.setdefault((r["genome_id"], r["cgc_id"]), []).append(r)
seen = set()
for r in sul:
    key = (r["genome_id"], r["target_id"])
    if key not in clustered: continue
    ck = (r["genome_id"], cgc_of[key])
    fams = sorted({f for m in members[ck] for f in (m["cazyme_family"] or "").split(";") if f})
    n_sul = sum(1 for m in members[ck] if m["is_sulfatase"] == "True")
    print(f"    {r['genome_id']:<9} {cgc_of[key]:<7} {r['sulfatase_subfamily_token']:<7} "
          f"{len(members[ck])} genes · {n_sul} sulfatase(s) · CAZy: {', '.join(fams) or 'none'}")
