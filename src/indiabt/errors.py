"""Public error types for callers and plugins."""


class IndiaBTError(Exception):
    """Base class for project errors."""


class DataError(IndiaBTError):
    """Data could not be used."""


class QuarantinedDataError(DataError):
    """Data was quarantined."""


class ConfigError(IndiaBTError):
    """Configuration is invalid."""


class LookaheadError(IndiaBTError):
    """A decision attempted to read future information."""


class ValidationError(IndiaBTError):
    """Validation failed."""


class ExecutionError(IndiaBTError):
    """Execution failed."""


class MarginError(ExecutionError):
    """Margin requirements were violated."""


class SchemaError(DataError):
    """A record violates its schema."""
