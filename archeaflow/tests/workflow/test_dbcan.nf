#!/usr/bin/env nextflow
nextflow.enable.dsl = 2

include { PRODIGAL } from '../../modules/local/prodigal/main'
include { DBCAN    } from '../../modules/local/dbcan/main'

workflow {

    ch_fasta = Channel.of(
        [ [ id: 'sample1' ], file("${projectDir}/test_data/sample1.fasta", checkIfExists: true) ],
        [ [ id: 'sample2' ], file("${projectDir}/test_data/sample2.fasta", checkIfExists: true) ],
        [ [ id: 'sample3' ], file("${projectDir}/test_data/sample3.fasta", checkIfExists: true) ],
        [ [ id: 'sample4' ], file("${projectDir}/test_data/sample4.fasta", checkIfExists: true) ],
        [ [ id: 'sample5' ], file("${projectDir}/test_data/sample5.fasta", checkIfExists: true) ]
    )

    ch_dbcan_db = Channel.value(file(params.dbcan_db, checkIfExists: true))

    PRODIGAL ( ch_fasta )

    ch_dbcan_in = PRODIGAL.out.faa
        .join(PRODIGAL.out.gff, by: 0, failOnMismatch: true, failOnDuplicate: true)

    DBCAN ( ch_dbcan_in, ch_dbcan_db )

    DBCAN.out.overview.view { meta, ov -> "DBCAN ${meta.id} -> ${ov}" }
}
