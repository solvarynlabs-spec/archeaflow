# Test genomes

| Fixture       | Organism                | Assembly        |
|---------------|-------------------------|-----------------|
| sample1.fasta | Halarchaeum sp. CBA1220 | NZ_CP054707-712 |
| sample2.fasta | Haloferax volcanii      | GCF_000025685.1 |
| sample3.fasta | Halobacterium salinarum | GCF_004799605.1 |
| sample4.fasta | Natrialba magadii       | GCF_000025625.1 |
| sample5.fasta | Haloferax mediterranei  | GCF_005406325.1 |

sample2.fasta was previously a byte-identical copy of sample1.fasta, which made
every 2-genome comparison a genome against itself. Replaced 2026-08-14.

16S invariant for sample1: sample1.16S.expected.tsv
