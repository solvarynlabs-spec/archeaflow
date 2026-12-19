nextflow.enable.dsl=2

include {
    MULTIQC_RNA_QC
} from '../../../modules/local/multiqc_rna_qc/main'

workflow {

    println "TEST launchDir = ${launchDir}"
    println "TEST projectDir = ${projectDir}"

    barrnap = Channel.fromPath(
        "${launchDir}/tests/bin/builders/test_data/barrnap/sample1.barrnap.gff",
        checkIfExists: true
    )

    trnascan = Channel.fromPath(
        "${launchDir}/tests/bin/builders/test_data/trnascan/sample1.trnascan.txt",
        checkIfExists: true
    )

    fasta16s = Channel.fromPath(
        "${launchDir}/tests/workflow/test_data/rna_multiqc/sample1.16S.fasta",
        checkIfExists: true
    )

    MULTIQC_RNA_QC(
        barrnap.collect(),
        trnascan.collect(),
        fasta16s.collect()
    )
}
