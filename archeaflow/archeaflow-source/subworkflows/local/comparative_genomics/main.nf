//
// ArcheaFlow — Comparative genomics subworkflow
//
//   Mash, FastANI                    MAFFT -> TrimAl -> IQ-TREE
//   (genome-genome distance)         (marker-gene phylogenomics)
//
// These are two independent tracks that both live under "comparative
// genomics" per the architecture, not one linear chain:
//
//   ch_fasta (assemblies) -> MASH_SKETCH -> MASH_PASTE -> MASH_DIST
//                          -> FASTANI
//                                        -> mash_distances.tsv / fastani_all_vs_all.tsv
//
//   ch_marker_fastas (per-locus unaligned sequences) -> MAFFT -> TRIMAL -> IQTREE
//                                        -> per-locus gene trees / a supermatrix tree
//
// ch_marker_fastas is NOT produced by anything in this subworkflow or
// upstream of it — the architecture's tool list has no ortholog/single-copy
// marker extraction step yet (that would be a builder, e.g.
// build_supermatrix.py, once Layer 3 exists). Until that builder exists, the
// caller is responsible for supplying ch_marker_fastas (e.g. from an
// external orthology run, or a hand-picked marker set). This subworkflow
// only orchestrates the align -> trim -> tree chain once given sequences.
//
// Nothing here is tagged as sample-specific: MASH_DIST and FASTANI both
// operate on the whole genome collection at once (see the comments in their
// own module main.nf for why), so their emitted channels are plain paths,
// not [meta, path] tuples — same convention as MERGE_QC/MULTIQC in the QC
// subworkflow.
//

include { MASH_SKETCH } from '../../../modules/local/mash/sketch/main'
include { MASH_PASTE  } from '../../../modules/local/mash/paste/main'
include { MASH_DIST   } from '../../../modules/local/mash/dist/main'
include { FASTANI      } from '../../../modules/local/fastani/main'
include { MAFFT        } from '../../../modules/local/mafft/main'
include { TRIMAL       } from '../../../modules/local/trimal/main'
include { IQTREE       } from '../../../modules/local/iqtree/main'

workflow COMPARATIVE_GENOMICS {

    take:
    ch_fasta         // channel: [ val(meta), path(fasta) ]  — genome assemblies, for Mash/FastANI
    ch_marker_fastas // channel: [ val(meta), path(fasta) ]  — per-locus unaligned sequences, for MAFFT. May be Channel.empty() if not yet available.

    main:
    ch_versions = Channel.empty()

    // ---- Genome-genome distance: Mash ----
    MASH_SKETCH ( ch_fasta )
    ch_versions = ch_versions.mix(MASH_SKETCH.out.versions)

    MASH_PASTE ( MASH_SKETCH.out.sketch.map { meta, msh -> msh }.collect() )
    ch_versions = ch_versions.mix(MASH_PASTE.out.versions)

    // All-vs-all: the combined sketch against itself.
    MASH_DIST ( MASH_PASTE.out.sketch, MASH_PASTE.out.sketch )
    ch_versions = ch_versions.mix(MASH_DIST.out.versions)

    // ---- Genome-genome distance: FastANI ----
    FASTANI ( ch_fasta.map { meta, fasta -> fasta }.collect() )
    ch_versions = ch_versions.mix(FASTANI.out.versions)

    // ---- Marker-gene phylogenomics: MAFFT -> TrimAl -> IQ-TREE ----
    MAFFT ( ch_marker_fastas )
    ch_versions = ch_versions.mix(MAFFT.out.versions)

    TRIMAL ( MAFFT.out.alignment )
    ch_versions = ch_versions.mix(TRIMAL.out.versions)

    IQTREE ( TRIMAL.out.alignment )
    ch_versions = ch_versions.mix(IQTREE.out.versions)

    emit:
    mash_sketches   = MASH_SKETCH.out.sketch
    mash_distances  = MASH_DIST.out.dist
    fastani_results = FASTANI.out.ani
    alignments      = MAFFT.out.alignment
    trimmed         = TRIMAL.out.alignment
    trees           = IQTREE.out.tree
    iqtree_reports  = IQTREE.out.report
    versions        = ch_versions
    done            = ch_versions.collect()
}
