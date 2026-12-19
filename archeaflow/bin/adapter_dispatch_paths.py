#!/usr/bin/env python3
import argparse
import hashlib
import os
import re
import sys

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")

# Sanitized components are ASCII, so characters and UTF-8 bytes are the same.
# Leave room for the "-" + 8-hex-digit dispatch suffix under the common 255-byte
# filesystem component limit.
MAX_COMPONENT_LENGTH = 200


class DispatchPathError(ValueError):
    pass


def sanitize_component(value, field):
    if not isinstance(value, str) or not value.strip():
        raise DispatchPathError(f"{field} is missing or empty")
    if "\x00" in value:
        raise DispatchPathError(f"{field} contains a NUL byte")
    text = value.strip()
    safe = _UNSAFE.sub("_", text)
    safe = re.sub(r"_+", "_", safe).strip("._-")
    if not safe or safe in {".", ".."}:
        raise DispatchPathError(f"{field} is not a safe path component: {value!r}")
    if len(safe) > MAX_COMPONENT_LENGTH:
        raise DispatchPathError(
            f"{field} is too long after sanitization: {len(safe)} characters; "
            f"maximum is {MAX_COMPONENT_LENGTH}"
        )
    return safe


def dispatch_id(adapter, run_id):
    adapter_component = sanitize_component(adapter, "adapter")
    run_component = sanitize_component(run_id, "run_id")
    # Hash the RAW adapter and run id. Hashing only the sanitized adapter would
    # let two distinct adapter names that sanitize to the same component share
    # a bundle identity.
    digest = hashlib.sha256(f"{adapter}\0{run_id}".encode("utf-8")).hexdigest()[:8]
    return f"{run_component}-{digest}"


def bundle_dir(adapter, run_id):
    adapter_component = sanitize_component(adapter, "adapter")
    return os.path.join("dispatch_bundle", adapter_component, dispatch_id(adapter, run_id))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    try:
        print(bundle_dir(args.adapter, args.run_id))
    except DispatchPathError as exc:
        sys.stderr.write(f"ADAPTER_DISPATCH_PATHS: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
