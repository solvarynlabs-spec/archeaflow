process MULTIQC {
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    // MultiQC 1.35; CheckM2 support verified.
    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
    'https://depot.galaxyproject.org/singularity/multiqc:1.35--pyhdfd78af_1' :
    'quay.io/biocontainers/multiqc:1.35--pyhdfd78af_1' }"

    input:
    path multiqc_files, stageAs: "?/*"
    path multiqc_config

    output:
    path "multiqc_report.html", emit: report
    path "multiqc_report_data", emit: data
    path "versions.yml"       , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    """
    multiqc \\
        $args \\
        --force \\
        --config $multiqc_config \\
        --filename multiqc_report.html \\
        .

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        multiqc: \$( multiqc --version | sed 's/^.*version //' )
    END_VERSIONS
    """

    stub:
    """
    mkdir multiqc_report_data
    touch multiqc_report.html

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        multiqc: "1.35"
    END_VERSIONS
    """
}
