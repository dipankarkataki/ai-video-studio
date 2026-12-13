"""Errors shared by the provider modules and the pipeline."""


class GenerationBlocked(Exception):
    """The model refused (usually a safety filter). Worth retrying with a rewritten prompt."""


class QuotaExhausted(Exception):
    """A provider is out of quota/credits or rate-limited past our retries.
    The pipeline pauses the step at this checkpoint instead of failing it."""

    def __init__(self, provider: str, detail: str):
        super().__init__(f"{provider} quota/rate limit reached: {detail[:300]}")
        self.provider = provider


class VideoOutcomeUnknown(RuntimeError):
    """A paid video request whose outcome is not known: it may have been charged. Never sent again by itself - the
    creator checks and unlocks it first."""
