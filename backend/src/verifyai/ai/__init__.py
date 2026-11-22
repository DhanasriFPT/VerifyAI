"""Provider-agnostic AI layer.

Business modules depend only on :class:`AIProvider` / :class:`AIGateway`. Concrete providers
(``MockAIProvider`` now, ``RealAIProvider`` later) are selected by ``VERIFYAI_AI_PROVIDER``.
AI output is advisory: it never changes case status and never makes verification or hiring
decisions.
"""
