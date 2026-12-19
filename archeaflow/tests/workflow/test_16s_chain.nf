#!/usr/bin/env nextflow
nextflow.enable.dsl = 2

// projectDir here is this script's own directory (tests/workflow).
include { BARRNAP     } from '../../modules/local/barrnap/main'
include { EXTRACT_16S } from '../../modules/local/extract_16s/main'
include { MAFFT       } from '../../modules/local/mafft/main'
include { TRIMAL      } from '../../modules/local/trimal/main'
include { IQTREE      } from '../../modules/local/iqtree/main'

workflow {

    ch_fasta = Channel.of(
        [ [ id: 'sample1' ], file("${projectDir}/test_data/sample1.fasta", checkIfExists: true) ],
        [ [ id: 'sample2' ], file("${projectDir}/test_data/sample2.fasta", checkIfExists: true) ],
        [ [ id: 'sample3' ], file("${projectDir}/test_data/sample3.fasta", checkIfExists: true) ],
        [ [ id: 'sample4' ], file("${projectDir}/test_data/sample4.fasta", checkIfExists: true) ],
        [ [ id: 'sample5' ], file("${projectDir}/test_data/sample5.fasta", checkIfExists: true) ]
    )

    BARRNAP ( ch_fasta )

    ch_16s_input = ch_fasta
        .join(BARRNAP.out.gff, by: 0, failOnMismatch: true, failOnDuplicate: true)
        .branch { meta, fasta, gff ->
            found: gff.text.readLines().any { line ->
                       !line.startsWith('#') &&
                       ( line.contains('Name=16S') || line.contains('product=16S ribosomal RNA') )
                   }
            absent: true
        }

    ch_16s_input.absent.view { meta, fasta, gff -> "WARNING: no 16S for ${meta.id}" }

    EXTRACT_16S ( ch_16s_input.found )

    ch_marker = EXTRACT_16S.out.fasta
        .map { meta, fasta -> fasta }
        .collectFile(name: '16S_rRNA.marker.fasta', sort: true, storeDir: "${launchDir}/results")
        .map { fasta -> [ [ id: '16S_rRNA', locus: '16S_rRNA' ], fasta ] }

    MAFFT  ( ch_marker )
    TRIMAL ( MAFFT.out.alignment )
    IQTREE ( TRIMAL.out.alignment )

    IQTREE.out.tree.view { locus_meta, tree -> "TREE ${locus_meta.id} -> ${tree}" }
}
