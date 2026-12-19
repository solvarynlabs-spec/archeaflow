#!/usr/bin/env nextflow
nextflow.enable.dsl = 2

// projectDir here is this script's own directory (tests/workflow).
include { COMPARATIVE_GENOMICS } from '../../subworkflows/local/comparative_genomics/main'

params.marker_fasta = '/tmp/test_16s_chain/results/16S_rRNA.marker.fasta'

workflow {

    ch_fasta = Channel.of(
        [ [ id: 'sample1' ], file("${projectDir}/test_data/sample1.fasta", checkIfExists: true) ],
        [ [ id: 'sample2' ], file("${projectDir}/test_data/sample2.fasta", checkIfExists: true) ],
        [ [ id: 'sample3' ], file("${projectDir}/test_data/sample3.fasta", checkIfExists: true) ],
        [ [ id: 'sample4' ], file("${projectDir}/test_data/sample4.fasta", checkIfExists: true) ],
        [ [ id: 'sample5' ], file("${projectDir}/test_data/sample5.fasta", checkIfExists: true) ]
    )

    // Real 16S locus produced by the validated BARRNAP -> EXTRACT_16S chain.
    ch_marker = Channel.of(
        [ [ id: '16S_rRNA', locus: '16S_rRNA' ],
          file(params.marker_fasta, checkIfExists: true) ]
    )

    COMPARATIVE_GENOMICS ( ch_fasta, ch_marker )

    COMPARATIVE_GENOMICS.out.fastani_results.view { f    -> "FASTANI -> ${f}" }
    COMPARATIVE_GENOMICS.out.mash_distances.view  { f    -> "MASH    -> ${f}" }
    COMPARATIVE_GENOMICS.out.trees.view           { m, t -> "TREE    -> ${t}" }
}
