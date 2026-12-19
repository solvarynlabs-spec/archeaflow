//
// CAPABILITY_PLANNER — run bin/capability_planner.py once per
// workflow invocation (Stage 2D).
//
// This process is the interface between the parent DAG and the capability
// planner. The CAPABILITY_PLANNING subworkflow builds ONE plan-request JSON
// from the collected validated input rows and the run's parent-stage
// declarations; this process feeds it to the planner and emits the plan file:
//
//     request.json  (in)  ->  python3 bin/capability_planner.py plan  ->  capability_plan.json  (out)
//
// The planner is deliberately a subprocess, not a Groovy re-implementation:
// the capability catalog (owners, dispatchable adapters, authoritative parent
// stages) lives in exactly one tested place, bin/capability_planner.py,
// and its unit tests (tests/bin/test_capability_planner.py) run without
// Nextflow. This process adds no policy of its own — it stages the request
// and publishes the plan.
//
// WHY NOT PER-SAMPLE INVOCATIONS:
// The plan-request channel carries one collected request per run, so this
// process spawns once per workflow invocation, never once per sample. The
// planner is a pure stdlib python script (json only): no environment is
// declared, no database is touched, and the task runs on the launching host's
// interpreter exactly like CANONICAL_TABLES' runtime preflight. The planner
// is reached by bare name through Nextflow's `bin/` PATH staging (the same
// mechanism that makes archeaflow_build.py callable), so it never needs a
// container-side copy.
//
// STUB PARITY:
// The stub runs the same deterministic command. It must, because downstream
// producers decode the plan file into the adapter request channel and
// -stub-run workflow tests assert dispatch counts from it — a stub that
// fabricated an empty plan would silently assert that no adapter ever
// dispatches. The real command is a pure function of request.json, so stub
// and script agreeing is correctness, not a shortcut.
//

process CAPABILITY_PLANNER {
    tag "capability-planner"
    label 'process_single'

    input:
    val request_json

    output:
    path "capability_plan.json", emit: plan
    path "versions.yml"        , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    """
    cat > request.json <<'JSON'
    ${request_json}
JSON
    capability_planner.py plan \\
        --request request.json \\
        --output capability_plan.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        capability_planner: \$( capability_planner.py --version 2>/dev/null || echo unknown )
    END_VERSIONS
    """

    stub:
    """
    cat > request.json <<'JSON'
    ${request_json}
JSON
    capability_planner.py plan \\
        --request request.json \\
        --output capability_plan.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        capability_planner: "1.0.0"
    END_VERSIONS
    """
}