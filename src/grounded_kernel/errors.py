"""Error types for the Grounded Kernel Harness.

Errors teach (pillar 3): messages carry the correction, not just the failure.
No stack traces are intended to reach the model.
"""


class KernelError(Exception):
    """Base error for harness misuse or environment problems."""


class UnknownVerbError(KernelError):
    """Raised when the caller asks the Kernel for a verb that does not exist.

    The message always lists the valid verbs with one-line usage, and names
    the closest valid verb when one exists.
    """
