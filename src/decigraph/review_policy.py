"""Review exit-code levels, shared by the CLI parser and the review engine."""

FAIL_LEVELS = {
    "never": (),
    "errors": ("error",),
    "conflicts": ("error", "conflict"),
    "warnings": ("error", "conflict", "warning"),
    # Every error and every new conflict, plus only the warnings listed in TAMPER_CODE_DOCS (see below).
    "tamper": ("error", "conflict"),
}
