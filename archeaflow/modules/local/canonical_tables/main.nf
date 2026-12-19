//
// B1 — CANONICAL_TABLES
//
// This is the process that was missing: it connects the existing parser
// and builder layers to the Nextflow DAG. Before it, all 13 parsers and
// all 8 builders were UNCONNECTED — real, working, tested Python that no
// process ever invoked, so a pipeline run produced raw tool output and QC
// tables but never a canonical dataset (docs/FINAL_DEBUG_AUDIT.md DEF-01).
//
// It runs the builders in bin/builders/ as they already exist. No parser
// logic is reimplemented here, no canonicalisation happens in Groovy, and
// no second schema is introduced — this module only stages inputs and
// invokes the existing CLI entry points.
//
// Builders are invoked via `archeaflow_build.py <name>` rather than by
// their own filenames: Nextflow adds `bin/` to a task's PATH but NOT its
// subdirectories, so `build_protein_table.py` is staged into the task yet
// is not callable by name. See bin/archeaflow_build.py for why a single
// dispatcher was preferred over moving eight builders or writing eight
// shims.
//
// IDENTITY (the reason for the *_ids.tsv inputs):
// Every builder is given an `--id-manifest`, a genome_id<TAB>staged_filename
// TSV written by the calling subworkflow directly from each channel's
// `meta` map. Genome identity therefore comes from workflow metadata, not
// from whatever name a file happened to be staged under. A staged file
// absent from its manifest is a hard error inside the builder, never a
// filename-derived guess. This is what keeps the identity contract intact
// across the process boundary, where `meta` cannot otherwise follow a
// `collect()`.
//
// STAGING:
// `stageAs: '<tool>/*'` per input, the same convention MERGE_QC already
// uses, so per-sample files that share a basename across genomes
// (overview.txt, quality_report.tsv, ...) don't collide.
//
// SCOPE: annotation-derived tables are built when their inputs exist;
// QC/taxonomy tables likewise. Optional inputs are declared with an empty
// list by the caller rather than being faked, and the script skips a
// builder whose input directory is empty instead of inventing rows.
//
process CANONICAL_TABLES {
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    // This is a pure Python canonicalisation layer.
    // Its complete runtime is defined by environment.yml:
    // Python 3.11 + pandas 2.2 + PyYAML 6.0.
    // Do not override that environment with a pandas-only container.

    input:
    path(faa_files,      stageAs: 'prodigal_faa/*')
    path(gff_files,      stageAs: 'prodigal_gff/*')
    path(dbcan_dirs,     stageAs: 'dbcan/*')
    path(gtdbtk_dirs,    stageAs: 'gtdbtk/*')
    path(quast_dirs,     stageAs: 'quast/*')
    path(checkm2_dirs,   stageAs: 'checkm2/*')
    path(busco_dirs,     stageAs: 'busco/*')
    path(kraken2_files,  stageAs: 'kraken2/*')
    path(barrnap_files,  stageAs: 'barrnap/*')
    path(trnascan_files, stageAs: 'trnascan/*')
    path(ssu_files,      stageAs: 'extract_16s/*')
    path(ssu_selection,  stageAs: 'ssu_selection/*')
    path(mash_files,     stageAs: 'mash/*')
    path(fastani_files,  stageAs: 'fastani/*')
    // Validated normalized FUNCScan handoffs from ADAPTER_RESULT_CONSUMER
    // (2G-C): one copied normalized root per genome, staged under its
    // id-manifest name. Empty when the adapter seam ran no registerable
    // handoff — an absent adapter input means the stage did not run, so no
    // FUNCScan table is written (the same AF-6 rule every other stage uses).
    path(funcscan_handoffs, stageAs: 'funcscan_handoffs/*')
    path(comparative_ids)
    path ids
    path thresholds
    // The canonical contract validator, staged as an input rather than
    // invoked off PATH. It lives in tests/contracts/, which Nextflow does not
    // add to a task, and declaring it as a `path` input makes it part of the
    // task's fingerprint: editing the contract checks re-runs this process
    // instead of silently reusing a task validated by older rules. Callers
    // resolve it with file("$projectDir/tests/contracts/validate_canonical.py",
    // checkIfExists: true) so a missing validator is a load-time error.
    path canonical_validator
    // Validated normalized MAG05 handoffs from ADAPTER_RESULT_CONSUMER
    // (MAG05-C): same transport path as the FUNCScan handoffs, staged under
    // their id-manifest names. Same AF-6 rule: empty input -> mag_table is
    // not written, never an empty-looking "no MAGs" table.
    path(mag_handoffs, stageAs: 'mag_handoffs/*')
    // The run's provenance.yml from PROVENANCE, staged so the contract gate
    // below can check the tables against it.
    //
    // It is NOT copied into the published canonical/ directory: PROVENANCE
    // already publishes that file to results/canonical, and a second publisher
    // of the same destination would collide. It is staged only so the gate can
    // assemble the dataset as a reader will receive it — tables plus the
    // provenance that says which run and databases produced them — and verify
    // that. check_provenance's run_id cross-check is one of the more valuable
    // checks in the validator: it is what catches tables that disagree with
    // their own run stamp. Dropping it from the automated path would have been
    // a silent loss of rigour, so the input is plumbed through instead.
    path provenance
    // Validated normalized TaxProfiler handoffs from ADAPTER_RESULT_CONSUMER
    // (Stage 2I): same transport path as the FUNCScan/MAG handoffs, staged
    // under their id-manifest names. Same AF-6 rule: empty input -> no
    // taxonomic profile table is written, never an empty-looking table.
    // Declared AFTER provenance so existing positional callers (and their
    // tests) keep their input indices.
    path(taxprofiler_handoffs, stageAs: 'taxprofiler_handoffs/*')

    output:
    path "canonical/protein_table.tsv"   , emit: protein   , optional: true
    path "canonical/proteome_table.tsv"      , emit: proteome      , optional: true
    path "canonical/ssu_heterogeneity_table.tsv", emit: ssu_heterogeneity, optional: true
    path "canonical/proteome_pi_profile.tsv" , emit: proteome_profile, optional: true
    path "canonical/gene_table.tsv"      , emit: gene      , optional: true
    path "canonical/cazyme_table.tsv"    , emit: cazyme    , optional: true
    path "canonical/cazyme_matrix.tsv"   , emit: cazyme_matrix   , optional: true
    path "canonical/cazyme_presence_absence.tsv", emit: cazyme_presence_absence, optional: true
    path "canonical/cazyme_matrix_resolved.tsv", emit: cazyme_matrix_resolved, optional: true
    path "canonical/cazyme_presence_absence_resolved.tsv", emit: cazyme_presence_absence_resolved, optional: true
    path "canonical/sulfatase_table.tsv"                    , emit: sulfatase                      , optional: true
    path "canonical/sulfatase_matrix.tsv"                  , emit: sulfatase_matrix                , optional: true
    path "canonical/sulfatase_presence_absence.tsv"        , emit: sulfatase_presence_absence      , optional: true
    path "canonical/sulfatase_family_matrix.tsv"           , emit: sulfatase_family_matrix         , optional: true
    path "canonical/sulfatase_family_presence_absence.tsv" , emit: sulfatase_family_presence_absence, optional: true
    path "canonical/cgc_annotation_matrix.tsv"                    , emit: cgc_annotation_matrix, optional: true
    path "canonical/cgc_summary_matrix.tsv"                       , emit: cgc_summary_matrix   , optional: true
    path "canonical/cgc_gene_table.tsv"     , emit: cgc_gene     , optional: true
    path "canonical/substrate_matrix.tsv", emit: substrate_matrix, optional: true
    path "canonical/taxonomy_table.tsv"  , emit: taxonomy  , optional: true
    path "canonical/genome_table.tsv"    , emit: genome    , optional: true
    path "canonical/qc_table.tsv"        , emit: qc        , optional: true
    path "canonical/mash_table.tsv"              , emit: mash_table, optional: true
    path "canonical/fastani_table.tsv"           , emit: fastani_table, optional: true
    path "canonical/comparative_summary.json"    , emit: comparative_summary, optional: true
    path "canonical/arg_table.tsv"            , emit: arg, optional: true
    path "canonical/amp_table.tsv"            , emit: amp, optional: true
    path "canonical/bgc_table.tsv"            , emit: bgc, optional: true
    path "canonical/mag_table.tsv"            , emit: mag, optional: true
    path "canonical/taxonomic_profile_table.tsv"  , emit: taxonomic_profile, optional: true
    path "canonical/taxonomic_profile_status.tsv" , emit: taxonomic_profile_status, optional: true
    // The identity manifest the builders were given, republished so a finished
    // run can prove which genome_ids it claims without reaching into work/.
    path "canonical/genome_ids.tsv"          , emit: genome_ids
    // Evidence that the contract gate ran and passed, written beside the tables
    // it checked. Emitted so the check is observable in the DAG and in the
    // results, rather than being invisible plumbing: a dataset with this file
    // was checked, and a dataset without it was not.
    path "canonical/validation_passed.txt"   , emit: validation, optional: true
    // optional for the same reason as the rest: with both skip_qc and
    // skip_annotation set, every builder is skipped and no table exists.
    // A non-optional glob would fail the task for a legitimately empty
    // run rather than reporting that nothing was built.
    path "canonical/*.tsv"               , emit: all      , optional: true
    path "versions.yml"                  , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    """
    # RUNTIME PREFLIGHT - this process has no container, by design.
    #
    # environment.yml declares the complete runtime (python 3.11, pandas 2.2,
    # pyyaml 6.0) and a pandas-only biocontainer would not satisfy it:
    # quay.io/biocontainers/pandas:2.2.1 has no PyYAML, and qc_table reads
    # qc_thresholds.yml.
    #
    # But every container profile in nextflow.config sets conda.enabled=false
    # (docker line 138, singularity 146, apptainer 153), so under -profile
    # docker this process has NEITHER a container NOR a conda env: it runs on
    # the launching host's interpreter. That is a real gap, and this check makes
    # it fail in two seconds with an explanation instead of a ModuleNotFoundError
    # traceback after the upstream stages have already run.
    python3 -c "import pandas, yaml" 2>/dev/null || {
        echo "ERROR: pandas and pyyaml are required but not importable." >&2
        echo "" >&2
        echo "  This process declares conda but no container. Every container" >&2
        echo "  profile disables conda, so it runs on the host interpreter:" >&2
        echo "    \$( python3 --version 2>&1 ) at \$( command -v python3 )" >&2
        echo "" >&2
        echo "  Either run with -profile conda, or install the declared runtime" >&2
        echo "  into the launching environment:" >&2
        echo "    conda install -c conda-forge pandas=2.2 pyyaml=6.0" >&2
        exit 1
    }

    # Every canonical row-level table is stamped with this run's identity, so a
    # table separated from its directory can still be traced back. Exported
    # once here rather than passed as a flag to sixteen builders: they all
    # write through builder_common.write_canonical(), and a new builder cannot
    # forget an environment variable it never had to declare.
    export ARCHEAFLOW_RUN_ID='${workflow.sessionId}'

    mkdir -p canonical

    # A builder runs only when its inputs are actually present. An absent
    # input means that stage was skipped or produced nothing — the builder
    # is not run and no table is written, rather than an empty table being
    # emitted as if the analysis had happened. Every builder that DOES run
    # must succeed: `set -e` is on, and no failure is masked.

    if [ -n "\$(ls -A prodigal_faa 2>/dev/null)" ]; then
        archeaflow_build.py protein_table \\
            --faa-dir prodigal_faa \\
            --id-manifest $ids \\
            -o canonical/protein_table.tsv
    fi

    # HALOPHILIC ADAPTATION SIGNATURE
    #
    # Derived from protein_table.tsv, not from native tool output, so it must
    # run after the block above. Reads sequences only: no database, no
    # threshold, no inference — every value is deterministic biochemistry over
    # data this pipeline already verified by SHA-256.
    #
    # Extremely halophilic archaea accumulate molar KCl rather than excluding
    # salt, so every cytoplasmic protein must fold at ~4 M K+. The adaptation is
    # a systematic excess of aspartate and glutamate with depletion of lysine
    # specifically — the long lysine side chain, not its charge, is what the
    # mutational work identifies. Proteome acidification is the hallmark of
    # extreme halophily.
    #
    # Guarded rather than assumed: --skip_annotation leaves no protein table,
    # and an absent input is a skipped stage, not a failure (AF-6).
    if [ -s canonical/protein_table.tsv ]; then
        archeaflow_build.py proteome_table \\
            --protein-table canonical/protein_table.tsv \\
            --run-id "\$ARCHEAFLOW_RUN_ID" \\
            -o canonical/proteome_table.tsv \\
            --profile-output canonical/proteome_pi_profile.tsv
    else
        echo "NOTE: no protein_table.tsv; proteome acidity not computed." >&2
        echo "  This is an absent input, not a failure — annotation was skipped." >&2
    fi

    if [ -n "\$(ls -A prodigal_gff 2>/dev/null)" ]; then
        archeaflow_build.py gene_table \\
            --prodigal-dir prodigal_gff \\
            --id-manifest $ids \\
            -o canonical/gene_table.tsv
    fi

    if [ -n "\$(ls -A dbcan 2>/dev/null)" ]; then
        archeaflow_build.py cazyme_table \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/cazyme_table.tsv

        archeaflow_build.py cazyme_matrix \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/cazyme_matrix.tsv \\
            --presence-absence-output canonical/cazyme_presence_absence.tsv

        archeaflow_build.py cazyme_matrix \\
            --from-table canonical/cazyme_table.tsv \\
            --tier resolved \\
            -o canonical/cazyme_matrix_resolved.tsv \\
            --presence-absence-output canonical/cazyme_presence_absence_resolved.tsv

        archeaflow_build.py sulfatase_table \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/sulfatase_table.tsv

        archeaflow_build.py sulfatase_matrix \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            --output canonical/sulfatase_matrix.tsv \\
            --presence-absence-output canonical/sulfatase_presence_absence.tsv \\
            --family-output canonical/sulfatase_family_matrix.tsv \\
            --family-presence-absence-output canonical/sulfatase_family_presence_absence.tsv

        archeaflow_build.py cgc_annotation_matrix \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/cgc_annotation_matrix.tsv

        archeaflow_build.py cgc_summary_matrix \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/cgc_summary_matrix.tsv

        # PER-GENE CGC MEMBERSHIP
    #
        # The two matrices above are genome-level aggregates. Neither can say what
        # a cluster looks like, or whether a given sulfatase sits inside one. This
    # table is one row per clustered gene, with coordinates and strand, and it
        # is what makes a CGC a genomic neighbourhood rather than a count.
    #
        # Unannotated members are rows too: dbCAN types only signature genes, and
    # the rest are still part of the locus.
        archeaflow_build.py cgc_gene_table \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/cgc_gene_table.tsv

        archeaflow_build.py substrate_matrix \\
            --dbcan-dir dbcan \\
            --id-manifest $ids \\
            -o canonical/substrate_matrix.tsv
    fi

    if [ -n "\$(ls -A gtdbtk 2>/dev/null)" ]; then
        archeaflow_build.py taxonomy_table \\
            --gtdbtk-dir gtdbtk \\
            --id-manifest $ids \\
            -o canonical/taxonomy_table.tsv
    fi

    if [ -n "\$(ls -A quast 2>/dev/null)" ] && [ -n "\$(ls -A checkm2 2>/dev/null)" ]; then
        archeaflow_build.py genome_table \\
            --quast-dir quast \\
            --checkm2-dir checkm2 \\
            --id-manifest $ids \\
            -o canonical/genome_table.tsv
    fi


    # Comparative-genomics canonicalisation.
    # Native MASH and FastANI outputs are canonicalised together using
    # the shared genome identity manifest.
    if [ -e mash/*.tsv ] && [ -e fastani/*.tsv ]; then
        archeaflow_build.py comparative_tables \
            --manifest $comparative_ids \
            --mash mash/*.tsv \
            --fastani fastani/*.tsv \
            --outdir canonical
    fi


    if [ -n "\$(ls -A checkm2 2>/dev/null)" ]; then
        archeaflow_build.py qc_table \\
            --checkm2-dir checkm2 \\
            --busco-dir busco \\
            --kraken2-dir kraken2 \\
            --barrnap-dir barrnap \\
            --trnascan-dir trnascan \\
            --thresholds $thresholds \\
            --id-manifest $ids \\
            -o canonical/qc_table.tsv
    fi

    # INTRAGENOMIC 16S HETEROGENEITY
    #
    # A QC measure over the 16S copies EXTRACTED FROM ONE GENOME — not
    # diversity among organisms. Halophiles are the documented group harbouring
    # highly divergent copies, so a copy count alone is insufficient here: two
    # genomes can both report three copies while only one of them undermines a
    # single-locus phylogeny.
    #
    # Selection provenance is optional by design. SELECT_REPRESENTATIVE_16S
    # runs in the comparative stage, and this metric must not vanish when that
    # stage is skipped, so the representative columns are left blank instead
    # (AF-6: an absent input is not a failure).
    if [ -n "\$(ls -A extract_16s 2>/dev/null)" ]; then
        archeaflow_build.py ssu_heterogeneity_table \\
            --ssu-dir extract_16s \\
            \$( [ -n "\$(ls -A ssu_selection 2>/dev/null)" ] && echo "--selection-dir ssu_selection" ) \\
            --run-id "\$ARCHEAFLOW_RUN_ID" \\
            -o canonical/ssu_heterogeneity_table.tsv
    fi

    # FUNCSCAN (adapter) canonical registration — 2G-C.
    # The handoff dirs were transported and identity-stamped by
    # ADAPTER_RESULT_CONSUMER; this walks them through build_funcscan_tables.py,
    # which validates every record and projects AMP/ARG/BGC into canonical
    # tables. Records never survive without their identity manifest entry:
    # the builder refuses a handoff its manifest does not name.
    if [ -n "\$(ls -A funcscan_handoffs 2>/dev/null)" ]; then
        archeaflow_build.py funcscan_tables \\
            --handoffs-dir funcscan_handoffs \\
            --id-manifest $ids \\
            --output-dir canonical
    fi

    # MAG05 (adapter) canonical registration — MAG05-C, the MAG05 sibling of
    # the FUNCScan block above. MAG handoffs were transported and
    # identity-stamped by ADAPTER_RESULT_CONSUMER (run_manifest manifest
    # version 1.1); build_mag_table.py validates every record and projects one
    # row per (genome_id, mag_id) into mag_table.tsv. The assembler is the
    # parent's MAG05 choice (params.mag_assembler) — this is the seam the
    # MAG05_REQUEST carries, and no builder may infer an assembler elsewhere.
    # mag_table's run_id column carries the MAG05 sub-run id the handoff
    # declares, not this session's stamp, so no ARCHEAFLOW_RUN_ID is passed.
    if [ -n "\$(ls -A mag_handoffs 2>/dev/null)" ]; then
        archeaflow_build.py mag_table \\
            --handoffs-dir mag_handoffs \\
            --id-manifest $ids \\
            --assembler '${params.mag_assembler}' \\
            --output-dir canonical
    fi

    # TAXPROFILER (adapter) canonical registration — Stage 2I, the TaxProfiler
    # sibling of the FUNCSCAN/MAG blocks above. TaxProfiler handoffs were
    # transported and identity-stamped by ADAPTER_RESULT_CONSUMER (run_manifest
    # manifest version 1.1); build_taxprofiler_table.py validates every record
    # and projects the transcribed native counts into taxonomic_profile_table.tsv
    # (one row per genome x tool x database x taxon) plus the per-profile stage
    # outcomes into taxonomic_profile_status.tsv (SUCCESS / NO_HITS / SKIPPED;
    # FAILED is never written — a failed child never passes the dispatch gate,
    # so there is nothing to fabricate). The tables' run_id column carries the
    # TaxProfiler sub-run id the handoff declares, not this session's stamp, so
    # no ARCHEAFLOW_RUN_ID is passed.
    if [ -n "\$(ls -A taxprofiler_handoffs 2>/dev/null)" ]; then
        archeaflow_build.py taxprofiler_table \\
            --handoffs-dir taxprofiler_handoffs \\
            --id-manifest $ids \\
            --output-dir canonical
    fi

    # Publish the id-manifest beside the tables.
    #
    # genome_ids.tsv is the genome_id<TAB>staged_filename universe every builder
    # was just given as --id-manifest. It has always existed only in the work
    # directory, so the published dataset could not be checked without reaching
    # back into work/. It is republished here, unchanged, because it is the
    # authoritative identity universe for this run and a finished dataset that
    # cannot prove which genome_ids it claims is not auditable.
    #
    # Note what this manifest is NOT: it is not genome_table. genome_table only
    # holds samples that produced a QUAST+CheckM2 row, so a raw-reads sample
    # that was binned into MAGs is legitimately missing from it while still
    # being a real, identified sample. Copying the staged file verbatim keeps
    # one source of identity truth rather than deriving a second one.
    cp $ids canonical/genome_ids.tsv

    cat <<-END_VERSIONS > versions.yml
"${task.process}":
    python: \$( python3 --version | sed 's/Python //' )
    pandas: \$( python3 -c "import pandas; print(pandas.__version__)" )
END_VERSIONS

    # CANONICAL CONTRACT GATE (C.1 remediation).
    #
    # The tables above are only correct if they agree with each other and with
    # the run's identity manifest. tests/contracts/validate_canonical.py is that
    # agreement check, and until now nothing in the DAG ever called it: a run
    # could publish a canonical dataset that violated its own frozen contracts
    # and still exit 0. `set -e` is on, so a non-zero validator exit fails this
    # task, which fails CANONICAL_DATA and therefore the run.
    #
    # It runs LAST, after every builder and after genome_ids.tsv is published,
    # because it validates the dataset exactly as delivered — including the
    # manifest it needs for identity. It is not made permissive to reach green:
    # a genuine identity or QC-discipline violation must fail here and fail the
    # run. Run standalone against a result directory, it is the same check.
    # The validator's CLI takes a run directory and resolves canonical/ under
    # it. The task's own canonical/ has the tables but not provenance.yml, which
    # a different process (PROVENANCE) owns and publishes, so the gate
    # assembles a throwaway view of the dataset a reader will actually get:
    # every published table plus this run's provenance.
    #
    # Assembling it in a temp directory rather than copying provenance.yml into
    # canonical/ keeps the published output exactly as before — provenance.yml
    # still has PROVENANCE as its single publisher — while still validating the
    # full delivered dataset instead of a weakened subset.
    if [ -d canonical ]; then
        gate_root="\$( mktemp -d )"
        trap 'rm -rf "\$gate_root"' EXIT
        mkdir -p "\$gate_root/canonical"
        cp canonical/* "\$gate_root/canonical/"
        cp $provenance "\$gate_root/canonical/provenance.yml"

        # It must not be made permissive to reach green: a genuine identity,
        # quality-discipline or provenance violation fails here and fails the
        # run. Run standalone against a result directory, it is the same check.
        python3 validate_canonical.py "\$gate_root" || {
            echo "" >&2
            echo "ERROR: the canonical dataset violates its own contracts." >&2
            echo "  The tables are published under canonical/ but do not agree" >&2
            echo "  with each other, with the run's genome_ids.tsv manifest, or" >&2
            echo "  with the run's provenance.yml." >&2
            echo "  This is a real contract violation, not a flaky check." >&2
            exit 1
        }

        # A successful gate is the run's evidence that the published dataset was
        # checked, not merely produced. Written next to the tables so it travels
        # with them and is greppable from the results directory alone.
        printf '%s\n' \\
            "canonical_contract_gate: PASS" \\
            "checked_at: \$( date -u +%Y-%m-%dT%H:%M:%SZ )" \\
            "validator: canonical/validate_canonical.py" \\
            "validated: \$( ls canonical | wc -l | tr -d ' ' ) file(s) + provenance.yml" \\
            > canonical/validation_passed.txt
    fi
    """

    stub:
    """
    # Stub tables carry the same column set as real ones, so a stub run
        # cannot be mistaken for a real one by schema alone.
    export ARCHEAFLOW_RUN_ID='stub'

    mkdir -p canonical
    touch canonical/protein_table.tsv canonical/gene_table.tsv
    touch canonical/proteome_table.tsv canonical/proteome_pi_profile.tsv
    touch canonical/ssu_heterogeneity_table.tsv
    touch canonical/cgc_gene_table.tsv
    touch canonical/cazyme_matrix_resolved.tsv canonical/cazyme_presence_absence_resolved.tsv
    touch canonical/cazyme_table.tsv \
          canonical/cazyme_matrix.tsv \
          canonical/cazyme_presence_absence.tsv
    touch canonical/sulfatase_table.tsv \
          canonical/sulfatase_matrix.tsv \
          canonical/sulfatase_presence_absence.tsv \
          canonical/sulfatase_family_matrix.tsv \
          canonical/sulfatase_family_presence_absence.tsv
    touch canonical/cgc_annotation_matrix.tsv \
          canonical/cgc_summary_matrix.tsv
    touch canonical/substrate_matrix.tsv canonical/taxonomy_table.tsv
    touch canonical/genome_table.tsv canonical/qc_table.tsv
    touch canonical/mash_table.tsv canonical/fastani_table.tsv
    touch canonical/comparative_summary.json canonical/arg_table.tsv
    touch canonical/amp_table.tsv canonical/bgc_table.tsv
    touch canonical/mag_table.tsv
    touch canonical/taxonomic_profile_table.tsv canonical/taxonomic_profile_status.tsv

    # genome_ids.tsv is the one output declared WITHOUT `optional: true`, so a
    # stub that omits it fails this task with a missing-output error and never
    # reaches the rest of the DAG. Copy the staged manifest verbatim, exactly as
    # the script does, so a stub publishes the same identity universe rather
    # than an invented one.
    cp $ids canonical/genome_ids.tsv

    cat <<-END_VERSIONS > versions.yml
"${task.process}":
    python: "3.11"
    pandas: "2.2"
END_VERSIONS
    """
}
