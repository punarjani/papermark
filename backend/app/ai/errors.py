"""AI error kinds. They decide what happens to the job and to each suggestion row."""


class AIUnavailable(Exception):
    """Provider unreachable, timed out or overloaded: retry the job later (back-off)."""


class AINotAllowed(Exception):
    """Configuration or policy forbids this run (provider not allowed, approval missing,
    AI disabled for the exam): fail permanently, do not retry."""


class AIOutputInvalid(Exception):
    """The model answered, but not with a valid suggestion: store the row as failed,
    never guess or correct the value."""
