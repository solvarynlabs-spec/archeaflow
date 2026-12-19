class IdentityError(ValueError):
    """Base error for identity primitives."""


class CanonicalJSONError(IdentityError):
    """Raised when a value cannot be serialized under AF-CJSON-1."""


class UnsupportedValueError(TypeError, IdentityError):
    """Raised when a value type is not accepted by the identity contract."""


class FASTAError(IdentityError):
    """Raised when bytes cannot be normalized under AF-FASTA-1."""


class SampleIdentityError(IdentityError):
    """Raised when sample identity inputs are missing, partial, or conflicting."""


class MixedSubmissionError(SampleIdentityError):
    """Raised when a submission mixes canonical and legacy-only samples."""


class AliasCollisionError(SampleIdentityError):
    """Raised when one alias maps to more than one canonical sample."""


class InputManifestError(IdentityError):
    """Raised when a deterministic input manifest cannot be constructed."""


class SubmissionResumeError(IdentityError):
    """Raised when a resumed submission envelope no longer matches its request."""


class RuntimePreflightError(IdentityError):
    """Raised when the deployed identity runtime fails its startup check."""
