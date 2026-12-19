#!/usr/bin/env python3
import argparse
import json
import sys


class GateError(ValueError):
    pass


def _ids(value, field):
    if not isinstance(value, list):
        raise GateError(f"{field} must be a JSON list")
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise GateError(f"{field} must contain only non-empty strings")
        result.append(item.strip())
    return result


def validate(planned, observed, existing, bin_ids):
    planned_ids = _ids(planned, "planned")
    observed_ids = _ids(observed, "observed")
    existing_ids = _ids(existing, "existing")
    bin_id_list = _ids(bin_ids, "bin_ids")
    missing = [value for value in planned_ids if value not in observed_ids]
    if missing:
        raise GateError(
            f"planned MAG-derived functional analysis for {missing} "
            "but no valid MAG assembly arrived; refusing to report success "
            "with silently omitted samples."
        )
    duplicate = list(dict.fromkeys(
        value for value in observed_ids if value in existing_ids
    ))
    if duplicate:
        raise GateError(
            f"samples {duplicate} have both an original FASTA and a "
            "MAG-derived assembly; refusing to run duplicate functional analyses."
        )
    seen = set()
    duplicate_bins = []
    for value in bin_id_list:
        if value in seen and value not in duplicate_bins:
            duplicate_bins.append(value)
        seen.add(value)
    if duplicate_bins:
        raise GateError(
            f"duplicate MAG bin identity across handoffs: {duplicate_bins}; "
            "refusing ambiguous downstream identity."
        )
    return True


def _load(path, field):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as exc:
        raise GateError(f"cannot read {field} JSON {path}: {exc}")
    except ValueError as exc:
        raise GateError(f"cannot parse {field} JSON {path}: {exc}")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--planned", required=True)
    parser.add_argument("--observed", required=True)
    parser.add_argument("--existing", required=True)
    parser.add_argument("--bin-ids", required=True)
    parser.add_argument("--gate", required=True)
    args = parser.parse_args(argv)
    try:
        validate(
            _load(args.planned, "planned"),
            _load(args.observed, "observed"),
            _load(args.existing, "existing"),
            _load(args.bin_ids, "bin_ids"),
        )
    except GateError as exc:
        sys.stderr.write(f"MAG_ASSEMBLY_FEEDBACK: {exc}\n")
        return 1
    with open(args.gate, "w", encoding="utf-8") as fh:
        fh.write("ok\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
