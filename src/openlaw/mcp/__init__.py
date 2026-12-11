"""Indian-law retrieval, exposed over MCP.

This package lets an external legal workspace search `openlaw`'s corpus and
read whole judgments without duplicating any of the machinery that makes the
corpus trustworthy. The vector math, the `voyage-4-nano` query embedder, the
BM25 sparse hashing, the court/state jurisdiction scoping and the authority
rules all stay here, behind three read-only tools.

The package is deliberately separate from `openlaw.api`: it runs as its own
container, shares only the Settings object and the Qdrant corpus, and imports
nothing from the question-answering request path.
"""
