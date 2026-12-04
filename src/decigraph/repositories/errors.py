"""Repository-specific errors."""


class RepositoryError(Exception):
    """Base exception for repository operations."""


class DecisionNotFound(RepositoryError):
    pass


class DecisionAlreadyExists(RepositoryError):
    pass


class RevisionConflict(RepositoryError):
    """Raised when a write is based on an outdated revision."""


class CorruptDecisionFile(RepositoryError):
    pass


class SchemaTooNew(RepositoryError):
    """A record was written by a newer decigraph than this one."""


class InvalidRelationship(RepositoryError):
    pass
