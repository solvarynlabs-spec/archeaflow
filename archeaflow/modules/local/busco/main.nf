process BUSCO {
    tag "$meta.id"
    label 'process_medium'

    conda "${moduleDir}/environment.yml"

    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/busco@sha256:d55ad622a5cafcd63c42fc309108688ab255bb9586ee756a5149e249d418c8bd' :
        'quay.io/biocontainers/busco@sha256:d55ad622a5cafcd63c42fc309108688ab255bb9586ee756a5149e249d418c8bd' }"

    input:
    tuple val(meta), path(fasta)
    path lineage_dataset

    output:
    tuple val(meta), path("${meta.id}/short_summary*.txt"), emit: short_summary
    tuple val(meta), path("short_summary_${meta.id}.txt")                , emit: multiqc_summary
    tuple val(meta), path("${meta.id}")                    , emit: results
    path "versions.yml"                                     , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''

    """
    busco \\
        $args \\
        -i $fasta \\
        -m genome \\
        -c $task.cpus \\
        -o ${meta.id} \\
        --out_path . \\
        --offline \\
        -l \$PWD/$lineage_dataset

    summary=\$(find ${meta.id} -maxdepth 1 -type f -name 'short_summary*.txt' -print -quit)
    test -n "\$summary"
    cp "\$summary" "short_summary_${meta.id}.txt"

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        busco: \$( busco --version 2>&1 | sed 's/^BUSCO //' )
    END_VERSIONS
    """

    stub:
    """
    mkdir -p ${meta.id}

    touch ${meta.id}/short_summary.txt
    touch short_summary_${meta.id}.txt

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        busco: "6.1.0"
    END_VERSIONS
    """
}
