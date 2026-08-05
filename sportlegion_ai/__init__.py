"""AI / RAG assistant for SportLegion.

Provides a retrieval-augmented Q&A endpoint backed by LangChain, LangGraph,
a Qdrant vector store, and an OpenAI chat model. The pipeline is expressed
as a LangGraph state machine: intent routing, domain-filtered retrieval,
cross-encoder reranking, a grounding check, answer generation, and a
safety filter that appends disclaimers for health-related questions.

Invoked internally by ``sportlegion_booking`` — never exposed directly to
end users.
"""

__version__ = "0.0.1"
