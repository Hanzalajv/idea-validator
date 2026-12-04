# ADR-0001: Hybrid Vector and Relational Knowledge Base

- **Status:** Accepted
- **Date:** 2026-12-04
- **Scope:** M6 Knowledge Base and M6i ingestion

## Context

The knowledge base must return evidence snippets by semantic relevance while
also honoring exact platform, recency, and niche filters. The project needs
repeatable local and CI ingestion without external embedding credentials or
model downloads. Card metadata, source provenance, and evidence chunks also
need separate persistence and query characteristics.

## Decision

- Store normalized card metadata in PostgreSQL tables `cards` and
  `card_sources`.
- Store evidence chunks as Qdrant points in the `idea_cards` collection. Each
  point carries the evidence ID, card ID, quote, source, URL, retrieval time,
  niche tags, and published timestamp payload.
- Use a deterministic 384-dimensional signed feature-hashing embedder. It
  hashes word unigrams, bigrams, and trigrams with SHA-256, then L2-normalizes
  the vector. The same embedder is used by ingestion and search.
- In fixture mode, M6i expands seed records deterministically, removes
  duplicate canonical URLs/content, chunks evidence, and upserts metadata and
  vectors. It can therefore seed 1,500 cards without external API keys or
  downloaded models.
- At search time, PostgreSQL first determines allowed source URLs for the
  requested filters; Qdrant ranks the query vector, and the KB only returns
  hits whose URLs are in that relational result.

The verification run on 2026-12-04 executed fixture ingestion against the
running Docker Postgres and Qdrant services. The job reported 1,500 cards,
1,500 evidence points, zero duplicates skipped, and 500 cards per platform.
The database and Qdrant collection each reported 1,500 stored records after
the run. These are fixture-generated variations, not 1,500 independently
collected live posts.

## Alternatives considered

- **Hosted embedding API:** rejected for the deterministic local/CI path
  because it requires credentials, network access, and remote model behavior.
- **Vectors only:** rejected because platform, recency, niche, and provenance
  constraints need relational filtering and durable normalized metadata.
- **PostgreSQL only:** rejected because it does not provide the vector-ranked
  retrieval used by the current KB contract.

## Consequences

- Local and CI embeddings are repeatable and have no model cold start.
- Relational metadata can constrain semantic retrieval and preserve source
  provenance.
- Hash embeddings are deterministic feature vectors, not a learned language
  model; search quality must be evaluated against representative data rather
  than inferred from fixture counts.
- Card metadata and evidence vectors are separate records and must be kept in
  sync by the ingestion job.

## Implementation references

- `services/kb/src/embedder.py`
- `services/kb/src/store.py`
- `services/kb/src/main.py`
- `jobs/ingestion/ingest.py`
- `libs/db/models.py`
- `eval/verdict/m11_calibration_cases.json` (for the independent M11 policy
  calibration fixture; not an M6 search dataset)
