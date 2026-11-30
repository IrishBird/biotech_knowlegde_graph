# biotech_knowlegde_graph — Disease / Symptom / Blood-sample GraphRAG

A GraphRAG framework for questions about how **diseases**, **symptoms** and **blood
samples** relate to each other. For example:

- *"Which blood sample is used to test for type 2 diabetes?"*
- *"How is fatigue related to a serum sample?"*
- *"A patient has fever and confusion. Which blood tests and tubes are relevant?"*

The framework finds the entities in your question inside a knowledge graph and pulls
out the subgraph that connects them. It then asks Claude to answer **using only those
triples, citing each one** (`[E3]`, `[E7]`, ...).

> ⚠️ The bundled seed graph is a small, hand-curated **illustrative** dataset for
> development and tests. It is not clinical guidance. For real use, load the
> open-source knowledge graphs listed below.

---

## 1. How it works

```
question
   │
   ▼
┌─────────────────────┐   n-gram + alias matching (fuzzy for typos)
│ 1. Entity linking   │   "type 2 diabetis" → Disease: Type 2 diabetes mellitus
└─────────┬───────────┘
          ▼
┌─────────────────────┐   all shortest paths between linked entities
│ 2. Path finding     │   Fatigue ←HAS_SYMPTOM─ Hypothyroidism ─HAS_BIOMARKER→ TSH ─MEASURED_IN→ Serum
└─────────┬───────────┘
          ▼
┌─────────────────────┐   k-hop BFS around the entities, capped at RETRIEVAL_MAX_EDGES
│ 3. Subgraph expand  │
└─────────┬───────────┘
          ▼
┌─────────────────────┐   numbered triples [E1]..[En] + paths
│ 4. Serialize        │
└─────────┬───────────┘
          ▼
┌─────────────────────┐   Claude (model from .env) answers with inline citations
│ 5. Generate answer  │
└─────────────────────┘
```

If no entity in the question matches the graph, the pipeline stops and makes no model
call, so you aren't billed for an ungrounded answer.

### Graph schema

| Relation          | Head → Tail                | Properties                                  |
|-------------------|----------------------------|---------------------------------------------|
| `HAS_SYMPTOM`     | Disease → Symptom          |                                             |
| `HAS_BIOMARKER`   | Disease → Biomarker        | `direction`: increased / decreased / positive |
| `MEASURED_IN`     | Biomarker → BloodSample    |                                             |
| `ASSOCIATED_GENE` | Disease → Gene             | (from PrimeKG)                              |

A **Biomarker** is a blood test or analyte, such as HbA1c, ferritin or troponin. A
**BloodSample** is the specimen type the test runs on, such as serum, EDTA whole blood,
heparin plasma, fluoride plasma or a blood-culture bottle. The add methods check that
every edge connects the node types its relation expects, so a bad loader fails loudly.

Every node can carry `aliases` (used for entity linking) and `xrefs` (ontology IDs such
as MONDO, HPO or LOINC). Every edge records its `source` for provenance.

---

## 2. Project layout

```
graphrag/
  schema.py          Node/Edge types and the relation signatures
  graph_store.py     In-memory graph, alias index, shortest-path search
  neo4j_store.py     Neo4j-backed graph with the same read interface + importer
  retriever.py       Entity linking, path finding, subgraph expansion, serialization
  prompts.py         System prompt (static, cacheable) + user-message template
  llm.py             Anthropic SDK wrapper (effort, refusal fallback, refusal handling)
  pipeline.py        GraphRAG: retrieve → answer
  config.py          Settings from .env
  loaders/
    seed.py          Curated JSON graph loader
    primekg.py       PrimeKG kg.csv loader (disease–phenotype, disease–protein)
  __main__.py        CLI
data/seed_graph.json Illustrative curated graph (7 diseases, 14 symptoms, 16 tests, 5 specimens)
tests/               Offline tests (no API key needed)
.env.example         Configuration template (copied to .env)
docker-compose.yml   Local Neo4j server
```

---

## 3. Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # already done once; .env is git-ignored
```

Then fill in `.env`:

| Variable               | Purpose                                                                  |
|------------------------|--------------------------------------------------------------------------|
| `ANTHROPIC_API_KEY`    | **Required** for answers. Create a key at platform.claude.com.           |
| `ANTHROPIC_MODEL`      | **Required** for answers. Recommended: `claude-opus-5-5` (see §5).       |
| `ANTHROPIC_EFFORT`     | `low` / `medium` / `high` / `xhigh` / `max`. Empty = model default. `high` is a good start for multi-hop medical reasoning. |
| `ANTHROPIC_FALLBACKS`  | `default` enables the server-side refusal fallback: if the model declines (for example a false-positive safety decline on a biomedical question), the API retries on a fallback model in the same call. Sent only for models that support it. Leave empty to disable. |
| `ANTHROPIC_MAX_TOKENS` | Answer length cap (default 16000).                                       |
| `GRAPH_SOURCES`        | Comma-separated `kind:path` list, e.g. `seed:data/seed_graph.json,primekg:data/raw/kg.csv`. |
| `RETRIEVAL_HOPS`       | BFS depth around linked entities (default 3: symptom → disease → test → sample). |
| `RETRIEVAL_MAX_EDGES`  | Cap on triples sent to the model (default 150).                          |

Values already in your shell environment take precedence over `.env`.

### 3.1 Neo4j backend (optional)

By default the graph is loaded into memory on every run (`GRAPH_BACKEND=memory`).
For larger graphs, such as PrimeKG, run Neo4j in Docker and query it instead.

| Variable          | Purpose                                                             |
|-------------------|---------------------------------------------------------------------|
| `GRAPH_BACKEND`   | `memory` (default) or `neo4j`                                       |
| `NEO4J_URI`       | `bolt://localhost:7687`                                             |
| `NEO4J_USER`      | `neo4j`                                                             |
| `NEO4J_PASSWORD`  | Initial password for the container (8+ characters); also used by the Python driver |
| `NEO4J_DATABASE`  | `neo4j` (Community Edition has a single user database)              |

```bash
docker compose up -d                          # start Neo4j (data persists in ./neo4j/)
.venv/bin/python -m graphrag --import-neo4j   # copy GRAPH_SOURCES into Neo4j (idempotent MERGE)
GRAPH_BACKEND=neo4j .venv/bin/python -m graphrag --retrieve-only "How is fatigue related to serum?"
.venv/bin/python -m pytest tests/test_neo4j.py   # memory vs Neo4j parity check
```

Open the Neo4j Browser at <http://localhost:7474> and log in with the same user and
password. Both ports are bound to `127.0.0.1` only. Try:

```cypher
MATCH p = (s:Symptom {name: "Fatigue"})<-[:HAS_SYMPTOM]-(:Disease)-[:HAS_BIOMARKER]->(:Biomarker)-[:MEASURED_IN]->(:BloodSample {name: "Serum"})
RETURN p
```

The data model in Neo4j:
`(:Entity:<Type> {id, name, aliases, xrefs_json, props_json})`, plus an alias index
`(:Alias {key})-[:ALIAS_OF]->(:Entity)` for entity linking. The four relation types are
stored as native relationship types. `NEO4J_PASSWORD` sets the password only when
`./neo4j/data` is first created. To change it later, use `ALTER USER` in Neo4j, or
delete `./neo4j/` and start again.

---

## 4. Usage

```bash
# Inspect the graph
.venv/bin/python -m graphrag --stats

# Retrieval only - works before the API key is filled in
.venv/bin/python -m graphrag --retrieve-only "How is fatigue related to a serum sample?"

# Full GraphRAG answer (needs ANTHROPIC_API_KEY + ANTHROPIC_MODEL)
.venv/bin/python -m graphrag "Which blood sample is used to test for type 2 diabetes?"
.venv/bin/python -m graphrag --show-context "Patient has fever and confusion - which blood tests and tubes?"

# Tests (offline; the Claude client is faked)
.venv/bin/python -m pytest
```

From Python:

```python
from graphrag import GraphRAG, Settings

rag = GraphRAG(Settings.from_env())
result = rag.ask("Which tests separate iron deficiency anemia from CKD?")
print(result.text)                      # answer with [E#] citations
print(result.retrieval.to_context())    # the exact evidence the model saw
```

---

## 5. Which model to use

### 5.1 Answer generation (the LLM)

The LLM's job here is **grounded multi-hop reasoning over a supplied subgraph**. It
follows chains such as symptom → disease → biomarker → specimen, compares candidate
diseases, and cites every step. That rewards a strong reasoning model more than a fast
one.

| Use case                                             | `ANTHROPIC_MODEL`   | Price (input / output per 1M tokens) |
|------------------------------------------------------|---------------------|--------------------------------------|
| **Default: best answer quality**                     | `claude-opus-5-5`   | $4 / $20                             |
| High-volume / cost-sensitive production traffic      | `claude-sonnet-5-5` | $2 / $10                             |
| Cheap helper steps (query rewriting, entity extraction) | `claude-haiku-5-5` | $0.10 / $0.50                       |

Prices are Anthropic API list prices as of November 2026. Check
platform.claude.com/docs for current pricing.

Recommendations:

- **Start with `claude-opus-5-5` at `ANTHROPIC_EFFORT=high`.** Opus 5.5's default
  effort is `medium`, so set it explicitly. Before you switch to a cheaper model to save
  money, try lowering effort (`medium` or `low`) on Opus. That often holds quality
  better than changing model tier.
- **Keep `ANTHROPIC_FALLBACKS=default`.** Biomedical questions can occasionally trip a
  safety classifier. The fallback retries on another model inside the same request
  instead of returning nothing.
- One model call per question is enough. The graph is retrieved deterministically
  first, so no agent loop is needed. Consider a tool-using agent only when the model
  must decide *which* graph queries to run, for example interactive exploration of a
  very large graph.

### 5.2 Supporting models (roadmap, not yet wired in)

| Step                         | Recommended open-source model / tool                                      | Why |
|------------------------------|---------------------------------------------------------------------------|-----|
| Entity linking (synonyms)    | **SapBERT** (`cambridgeltl/SapBERT-from-PubMedBERT-fulltext`)             | Trained on UMLS synonyms. Maps "heart attack", "AMI" and "myocardial infarction" to one concept. Replaces the string and fuzzy matcher at scale. |
| Entity linking (alternative) | **BioLORD-2023** (`FremyCompany/BioLORD-2023`)                            | Biomedical concept and sentence embeddings grounded in ontology definitions. |
| Biomedical NER               | **scispaCy** (`en_core_sci_md` + UMLS linker)                             | Pulls disease and symptom mentions out of free-text notes before linking. |
| Link prediction / graph completion | **PyKEEN** (TransE, RotatE, ComplEx) or **PyTorch Geometric** GNNs | Suggests *missing* disease–symptom or disease–biomarker edges for curator review. |
| Disease-centric GNN reference | **TxGNN** (trained on PrimeKG)                                            | Reference architecture for zero-shot reasoning over diseases on PrimeKG. |
| Graph store at scale         | **Neo4j Community Edition**                                               | Implement `KnowledgeGraph`'s public methods over Cypher once the graph exceeds a few million edges. |

---

## 6. Which open-source knowledge to use

No single open resource covers all three of disease, symptom and **blood specimen**. Use
it in layers.

### 6.1 Disease ↔ symptom

| Source | What it adds | Access / licence* |
|--------|--------------|-------------------|
| **HPO + HPO annotations (`phenotype.hpoa`)** | Disease → phenotype/symptom links with frequency and onset, for rare and common diseases | Free, attribution required |
| **MONDO** | Unified disease ontology. Use its IDs as the canonical disease key and merge OMIM, Orphanet, DOID and ICD into it | CC BY 4.0 |
| **PrimeKG** *(loader included)* | Precomputed multi-source graph: about 17k diseases, disease–phenotype, disease–protein, drugs | Harvard Dataverse. Inherits the licences of its sources |
| **Hetionet** | `Disease–presents–Symptom` edges (MeSH symptoms) plus genes and compounds | CC0 |
| **MeSH** | Disease and symptom vocabulary with synonyms, useful for aliases | Free from NLM |

### 6.2 Disease ↔ blood biomarker

| Source | What it adds | Access / licence* |
|--------|--------------|-------------------|
| **Human Protein Atlas – Blood protein section** | Which proteins are detectable in blood, and by which assay | Open, attribution |
| **HMDB** | Blood (serum/plasma) metabolite concentrations and disease associations | Free for academic use; commercial use needs permission |
| **Open Targets Platform** | Disease ↔ target evidence (genetics, literature, drugs) | Open |
| **CTD** | Curated chemical–gene–disease relationships | Free for research |
| **DisGeNET** | Gene/variant–disease associations | Registration; academic tier, commercial licence |

### 6.3 Biomarker ↔ blood specimen (the hardest layer)

| Source | What it adds | Access / licence* |
|--------|--------------|-------------------|
| **LOINC** | **Most important for this project.** Every lab-test code has a *System* axis that encodes the specimen (`Ser`, `Plas`, `Ser/Plas`, `Bld`, ...), which turns directly into `MEASURED_IN` edges | Free with registration, LOINC licence |
| **UBERON** | Ontology terms for blood, blood serum and blood plasma, so specimen nodes get stable IDs | CC BY |
| **SNOMED CT (specimen hierarchy)** | Detailed specimen types, such as tube additives | Licence required (free in member countries) |

### 6.4 Synonyms for entity linking

| Source | What it adds | Access / licence* |
|--------|--------------|-------------------|
| **UMLS Metathesaurus** | Synonym sets across vocabularies; pairs with SapBERT | Free licence from NLM, required |

\* Licence terms change. Verify each one before redistribution or commercial use.

**Suggested order:** MONDO (disease IDs) → HPO annotations (symptoms) → LOINC
(test ↔ specimen) → HPA / HMDB (blood biomarkers) → PrimeKG / Hetionet (breadth). Keep
the curated seed graph for regression tests.

---

## 7. Extending the framework

**Add a data source.** Write `graphrag/loaders/<name>.py` with
`load_<name>(graph, path)`, register it in `graphrag/loaders/__init__.py` (`LOADERS`),
and add `<name>:<path>` to `GRAPH_SOURCES`. Use ontology IDs as node ids, or put them in
`xrefs`, so different sources merge onto the same node. `add_node` merges aliases and
xrefs when an id already exists.

**Next steps on the roadmap:**

1. LOINC loader → `Biomarker` / `BloodSample` / `MEASURED_IN` at scale.
2. HPO annotation loader with MONDO IDs, replacing the seed symptoms.
3. Embedding-based entity linker (SapBERT) behind the same `link_entities` interface.
4. ~~Neo4j-backed graph store~~ — done (`graphrag/neo4j_store.py`, see §3.1).
5. An evaluation set of question / expected-triple pairs to measure retrieval recall
   and answer faithfulness before changing models or prompts.

---

## Disclaimer

This is a research and decision-support tool. Its answers are only as good as the graph
behind them, and it does not provide a diagnosis.
