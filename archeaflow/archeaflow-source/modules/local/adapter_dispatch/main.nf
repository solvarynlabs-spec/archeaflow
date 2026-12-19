//
// ADAPTER_DISPATCH — run one child capability adapter through the shared
// registry interface (core/cli.py), never through a copied implementation.
//
// WHY THIS PROCESS EXISTS
//
// MAG05 and FUNCScan are child capability adapters owned by the adapter-dev
// repository (~/Desktop/ArcheaFlow_adapter_dev). ArcheaFlow is the parent
// orchestrator and the semantic authority: the biological meaning of a row,
// whether a stage ran, and whether data reaches canonical tables are all
// decided here, not inside an adapter. The adapters compute, and report their
// results through one canonical wire contract:
//
//     execution_request.yml  (in)  ->  python3 -m core.cli run  ->  adapter_result.yml  (out)
//
// This process is the ONLY ArcheaFlow→adapter seam. It never imports adapter
// Python, never mirrors adapter business logic, and never fabricates an
// adapter outcome the registry did not report.
//
// WHY THIS RUNS AS A SUBPROCESS AND NOT AN IMPORT
//
// A subprocess keeps the two repositories decoupled (no cross-project import
// graph, no shared virtualenv), makes the contract a real file-level
// hand-off that can be inspected, replayed and tested on its own, and lets
// the child pipeline run in its own environment. The exit code carries the
// only truth this process needs to interpret:
//
//     0  request handled and adapter_status is OK.
//     1  request handled but adapter_status is ERROR: adapter_result.yml is
//        still written and inspectable, and the task FAILS so the
//        orchestrator never treats a failed child as a success.
//     2  the request itself was invalid (malformed YAML, unknown adapter,
//        missing/invalid execution fields). Nothing to inspect, the task
//        fails so the orchestrator never consumes a half-written result.
//
// MULTI-FILE INPUT
//
// input_files is one or more paths staged by Nextflow (a single FASTA for
// FUNCScan, or short_reads_1+short_reads_2 for MAG05, optionally plus an
// assembly). The request's inputs must reference the SAME basenames the
// parent staged: the script rewrites every input value whose basename
// matches a staged copy to the staged workdir copy, so the request YAML
// always carries explicit paths that exist on the executing node. Identity
// (which file is R1, which is R2 or the assembly) is decided by the parent
// and carried verbatim in request_params.inputs — never inferred from
// filenames inside this process or the registry.
//
// TESTABILITY WITHOUT WEAKENING PRODUCTION
//
// The default runner is the real native one. For integration tests the
// runner can be switched to a fixture via params so the boundary can be
// exercised end-to-end (Nextflow → process → CLI → registry lifecycle)
// without launching a real nf-core pipeline:
//
//     --adapter_dispatch_runner fake \
//     --adapter_fake_runner_module /.../tests/integration/fake_parent_runner.py
//
process ADAPTER_DISPATCH {
    tag "$adapter|${meta.id}"
    label 'process_single'

    conda "${moduleDir}/environment.yml"

    input:
    tuple val(meta), val(adapter), val(request_params), path(input_files)

    output:
    path "execution_request.yml", emit: request
    path "adapter_result.yml"   , emit: result
    path "versions.yml"         , emit: versions
    path "dispatch_bundle/**"   , emit: bundle

    when:
    task.ext.when == null || task.ext.when

    script:
    def adapter_root = params.adapter_root ?: ''
    // Exact Python 3.12.4 runtime for the child adapter CLI. When an identity
    // envelope is present the adapter runs the shared wheel preflight in this
    // interpreter; legacy requests keep the historical sys.executable path.
    def adapter_python = params.adapter_python ?: ''
    def identity_provenance = params.identity_provenance ?: ''
    def runner = params.adapter_dispatch_runner ?: 'native'
    def fake_runner_module = params.adapter_fake_runner_module ?: ''
    def adapter_profile = params.adapter_profile ?: 'docker'
    def adapter_container_engine = params.adapter_container_engine ?: 'docker'
    def max_cpus = params.max_cpus?.toString() ?: ''
    def max_memory = params.max_memory?.toString() ?: ''
    // Opt-in Docker DNS override (params.adapter_docker_dns). Accepts the
    // config-file List form or a comma/space-separated String; the task's
    // Python re-validates every address (ipaddress) and fails the task
    // before the child pipeline launches when anything is malformed. Empty
    // by default: no DNS block is generated and child behavior is exactly
    // as before this parameter existed. Both adapter dispatch paths
    // (ADAPTER_INTEGRATION and ADAPTER_INTEGRATION_MAG) include this same
    // module, so this one read covers nf-core/mag and nf-core/funcscan.
    def adapter_dns = (params.adapter_docker_dns instanceof List)
        ? params.adapter_docker_dns.collect { it?.toString() }.findAll { it }.join(',')
        : (params.adapter_docker_dns?.toString() ?: '')
    def req = groovy.json.JsonOutput.toJson(request_params)
    """
    # ---------------------------------------------------------------------
    # WIRE REQUEST
    #
    # The planner supplies the biological parts of the request (inputs,
    # parameters); the task supplies its own execution geography, because
    # work_dir/outdir are only known once this task's work directory exists.
    # Nextflow stages input_files into that work directory under their
    # basenames, so every request input whose basename matches a staged copy
    # is rewritten to the copy here (recursively, so flat and nested input
    # shapes both resolve).
    # ---------------------------------------------------------------------
    cat > request.json <<'JSON'
    ${req}
JSON
    cat > dispatch_identity.json <<'JSON'
    ${groovy.json.JsonOutput.toJson([adapter: adapter, run_id: request_params?.run_id])}
JSON
    PYTHONPATH="${adapter_root}:\${PYTHONPATH:-}" \
    ADAPTER_PYTHON="${adapter_python}" \
    ARCHEAFLOW_IDENTITY_PROVENANCE="${identity_provenance}" \
    ADAPTER_PROFILE="${adapter_profile}" \
    ADAPTER_CONTAINER_ENGINE="${adapter_container_engine}" \
    ADAPTER_MAX_CPUS="${max_cpus}" \
    ADAPTER_MAX_MEMORY="${max_memory}" \
    ADAPTER_DOCKER_DNS="${adapter_dns}" \
    python3 - <<'PY'
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import yaml

sys.path.insert(0, "${projectDir}/bin")
from adapter_dispatch_paths import bundle_dir as dispatch_bundle_dir

# ---------------------------------------------------------------------
# Docker DNS override (params.adapter_docker_dns, opt-in). Validated here
# BEFORE anything else so a malformed value fails the task — and never
# launches the child pipeline — with a message that names the offending
# entry. Comma/space-separated IPv4 addresses; whitespace is tolerated;
# duplicates collapse preserving order.
# ---------------------------------------------------------------------
_dns_servers: list = []
_raw_dns = os.environ.get("ADAPTER_DOCKER_DNS", "").strip()
if _raw_dns:
    for token in re.split(r"[,\s]+", _raw_dns):
        if not token:
            continue
        try:
            addr = ipaddress.ip_address(token)
        except ValueError:
            sys.stderr.write(
                "ADAPTER_DISPATCH: invalid adapter_docker_dns entry "
                f"{token!r}: not a valid IP address. "
                "Expected comma-separated IPv4 addresses, e.g. "
                "'1.1.1.1,1.0.0.1'. The child pipeline was NOT launched.\\n"
            )
            sys.exit(2)
        if addr.version != 4:
            sys.stderr.write(
                "ADAPTER_DISPATCH: invalid adapter_docker_dns entry "
                f"{token!r}: only IPv4 addresses are supported. "
                "The child pipeline was NOT launched.\\n"
            )
            sys.exit(2)
        _dns_servers.append(str(addr))
    _dns_servers = list(dict.fromkeys(_dns_servers))

with open("request.json", encoding="utf-8") as fh:
    request = json.load(fh)
with open("dispatch_identity.json", encoding="utf-8") as fh:
    identity = json.load(fh)
try:
    bundle_dir = dispatch_bundle_dir(identity.get("adapter"), identity.get("run_id"))
except ValueError as exc:
    sys.stderr.write(f"ADAPTER_DISPATCH: {exc}\\n")
    sys.exit(2)

work_dir = os.path.abspath(os.getcwd())
execution = request.setdefault("execution", {})
execution.setdefault("work_dir", work_dir)
execution.setdefault("outdir", os.path.join(work_dir, "adapter_out"))
execution.setdefault("profile", os.environ.get("ADAPTER_PROFILE", "docker"))
execution.setdefault("resume", False)
execution.setdefault("container_engine", os.environ.get("ADAPTER_CONTAINER_ENGINE", "docker"))
# Inherit the parent run's resource ceiling so nf-core child tasks stay
# within what this machine actually provides. nf-core pipelines hardcode
# generous per-label requests in their conf/base.config (e.g. funcscan's
# process_medium = 36 GB for pyrodigal) and do not read params.max_memory,
# so CLI flags alone cannot cap them -- the supported mechanism is a config
# file with process.resourceLimits capping cpus/memory/time per task,
# exactly what nf-core's own conf/test.config does to run on small boxes.
_lines = []
_cap_requested = False
if any(os.environ.get(key) for key, _, _ in
       (("ADAPTER_MAX_CPUS", "cpus", False), ("ADAPTER_MAX_MEMORY", "memory", True))):
    _lines = ["process {", "    resourceLimits = ["]
    for key, directive, quote in (("ADAPTER_MAX_CPUS", "cpus", False), ("ADAPTER_MAX_MEMORY", "memory", True)):
        value = os.environ.get(key)
        if value:
            rendered = f"'{value}'" if quote else value
            _lines.append(f"        {directive}: {rendered},")
    _lines.append("    ]")
    _lines.append("}")
    _cap_requested = True
# Opt-in Docker DNS override (params.adapter_docker_dns). Applied through
# docker.runOptions -- the supported run-options mechanism -- in the same
# -c config file, which Nextflow loads AFTER the child pipeline's own
# nextflow.config, so this assignment wins over the child's docker profile.
# A runOptions assignment REPLACES (not appends to) the child's value, and
# both child pipelines set '-u \$(id -u):\$(id -g)' there, so the user
# mapping is re-applied verbatim to keep container file-ownership behavior
# unchanged. Absent ADAPTER_DOCKER_DNS generates no docker block at all.
_dns_block = []
if _dns_servers:
    _dns_flags = " ".join(f"--dns {server}" for server in _dns_servers)
    _dns_block = [
        "docker {",
        "    runOptions = '-u \$(id -u):\$(id -g) " + _dns_flags + "'",
        "}",
    ]
if _cap_requested or _dns_block:
    cap_path = os.path.join(work_dir, "child_cap.config")
    with open(cap_path, "w", encoding="utf-8") as fh:
        fh.write(os.linesep.join(_lines + _dns_block) + os.linesep)
    execution.setdefault("extra_nextflow_args", ["-c", cap_path])
os.makedirs(execution["outdir"], exist_ok=True)

def _map_input(value):
    if isinstance(value, str):
        candidate = os.path.join(work_dir, os.path.basename(value))
        if os.path.exists(candidate):
            return candidate
        return value
    if isinstance(value, list):
        return [_map_input(v) for v in value]
    if isinstance(value, dict):
        return {k: _map_input(v) for k, v in value.items()}
    return value

request["inputs"] = _map_input(request.get("inputs", {}) or {})

with open("execution_request.yml", "w", encoding="utf-8") as fh:
    yaml.safe_dump(request, fh, sort_keys=False)

adapter_python = os.environ.get("ADAPTER_PYTHON", "").strip()
cli_python = adapter_python or sys.executable
argv = [
    cli_python, "-m", "core.cli", "run",
    "--adapter", "${adapter}",
    "--request", "execution_request.yml",
    "--result", "adapter_result.yml",
    "--runner", "${runner}",
]
if "${fake_runner_module}":
    argv += ["--fake-runner-module", "${fake_runner_module}"]
completed = subprocess.run(argv, capture_output=True, text=True)

if not os.path.exists("adapter_result.yml"):
    if completed.stdout:
        sys.stdout.write(completed.stdout)
    sys.stderr.write(completed.stderr or "")
    sys.stderr.write("ADAPTER_DISPATCH: registry produced no adapter_result.yml\\n")
    sys.exit(1)
if completed.stdout:
    sys.stdout.write(completed.stdout)
if completed.stderr:
    sys.stderr.write(completed.stderr)
if os.path.exists("adapter_result.yml"):
    os.makedirs(bundle_dir, exist_ok=True)
    shutil.copyfile("execution_request.yml", os.path.join(bundle_dir, "execution_request.yml"))
    shutil.copyfile("adapter_result.yml", os.path.join(bundle_dir, "adapter_result.yml"))
with open("dispatch_dir.txt", "w", encoding="utf-8") as fh:
    fh.write(bundle_dir + "\\n")
sys.exit(completed.returncode)
PY
    BUNDLE_DIR=\$(cat dispatch_dir.txt)
    cat <<-END_VERSIONS > versions.yml
"${task.process}":
    python: \$( python3 --version 2>&1 | sed 's/^Python //' )
END_VERSIONS
    cp versions.yml "\$BUNDLE_DIR/versions.yml"
    """

    stub:
    def req = groovy.json.JsonOutput.toJson(request_params)
    """
    cat > request.json <<'JSON'
    ${req}
JSON
    python3 "${projectDir}/bin/adapter_stub.py" \\
        --adapter "${adapter}" \\
        --request-json-file request.json \\
        --work-dir "\$PWD"
    BUNDLE_DIR=\$(cat dispatch_dir.txt)

    cat <<-END_VERSIONS > versions.yml
"${task.process}":
    python: "3.12"
END_VERSIONS
    cp versions.yml "\$BUNDLE_DIR/versions.yml"
    """
}