-- SQLite schema for Signal Stack. FastAPI creates it automatically on startup.
PRAGMA foreign_keys = ON;

CREATE TABLE companies (
    id INTEGER PRIMARY KEY,
    name VARCHAR NOT NULL,
    website VARCHAR NOT NULL UNIQUE,
    context_version INTEGER DEFAULT 0 NOT NULL
);

CREATE TABLE interview_turns (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    question VARCHAR NOT NULL,
    area VARCHAR NOT NULL,
    follow_up_to INTEGER,
    answer VARCHAR,
    skipped BOOLEAN NOT NULL,
    "order" INTEGER NOT NULL,
    use_for_discovery BOOLEAN NOT NULL,
    UNIQUE (company_id, "order"),
    CHECK ("order" BETWEEN 1 AND 10),
    CHECK (follow_up_to IS NULL OR (follow_up_to >= 1 AND follow_up_to < "order")),
    CHECK (NOT skipped OR answer IS NULL),
    CHECK (area IN ('business', 'customers', 'competitors', 'market', 'growth', 'internal', 'decisions'))
);

CREATE TABLE profile_facts (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    fact VARCHAR NOT NULL,
    value VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    source_url VARCHAR,
    evidence_snippet VARCHAR,
    manually_edited BOOLEAN DEFAULT 1 NOT NULL,
    use_for_discovery BOOLEAN NOT NULL,
    CHECK (status IN ('VERIFIED', 'ASSUMPTION', 'USER_PROVIDED')),
    CHECK (status != 'VERIFIED' OR source_url IS NOT NULL)
);
CREATE INDEX ix_profile_facts_company_id ON profile_facts (company_id);

CREATE TABLE research_runs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    status VARCHAR DEFAULT 'running' NOT NULL,
    started VARCHAR NOT NULL,
    finished VARCHAR,
    pages JSON NOT NULL,
    error VARCHAR,
    fact_count INTEGER DEFAULT 0 NOT NULL
);
CREATE INDEX ix_research_runs_company_id ON research_runs (company_id);
CREATE UNIQUE INDEX uq_active_research ON research_runs (company_id) WHERE status = 'running';

CREATE TABLE discovery_runs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    status VARCHAR DEFAULT 'running' NOT NULL,
    started VARCHAR NOT NULL,
    finished VARCHAR,
    "plan" JSON NOT NULL,
    failures JSON NOT NULL,
    source_count INTEGER DEFAULT 0 NOT NULL,
    competitor_count INTEGER DEFAULT 0 NOT NULL
);
CREATE INDEX ix_discovery_runs_company_id ON discovery_runs (company_id);
CREATE UNIQUE INDEX uq_active_discovery ON discovery_runs (company_id) WHERE status = 'running';

CREATE TABLE sources (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    category VARCHAR NOT NULL,
    url VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    specific_score INTEGER NOT NULL,
    recent_score INTEGER NOT NULL,
    credible_score INTEGER NOT NULL,
    status VARCHAR DEFAULT 'discovered' NOT NULL,
    health VARCHAR DEFAULT 'unchecked' NOT NULL,
    last_checked VARCHAR,
    origin VARCHAR NOT NULL,
    publisher VARCHAR,
    publisher_url VARCHAR,
    evidence_snippet VARCHAR,
    published_at DATE,
    discovered_at VARCHAR NOT NULL,
    UNIQUE (company_id, category, url),
    CHECK (category IN ('Customers', 'Competitors', 'Market', 'Internal')),
    CHECK (status IN ('discovered', 'approved', 'removed', 'dead')),
    CHECK (specific_score BETWEEN 0 AND 5 AND recent_score BETWEEN 0 AND 5 AND credible_score BETWEEN 0 AND 5)
);

CREATE TABLE competitors (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    name VARCHAR NOT NULL,
    name_key VARCHAR NOT NULL,
    url VARCHAR NOT NULL,
    type VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    evidence_snippet VARCHAR NOT NULL,
    published_at DATE,
    discovered_at VARCHAR NOT NULL,
    UNIQUE (company_id, name_key)
);

CREATE TABLE documents (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    url VARCHAR NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    text VARCHAR NOT NULL,
    title VARCHAR DEFAULT '' NOT NULL,
    evidence_snippet VARCHAR DEFAULT '' NOT NULL,
    first_seen VARCHAR NOT NULL,
    last_seen VARCHAR NOT NULL,
    published_at DATE,
    UNIQUE (company_id, content_hash)
);
CREATE INDEX ix_documents_source_id ON documents (source_id);

CREATE TABLE source_status_events (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    status VARCHAR NOT NULL,
    changed_at VARCHAR NOT NULL
);
CREATE INDEX ix_source_status_events_source_id ON source_status_events (source_id);

CREATE TABLE document_observations (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    url VARCHAR NOT NULL,
    title VARCHAR NOT NULL,
    observed_hash VARCHAR NOT NULL,
    evidence_snippet VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    change VARCHAR NOT NULL,
    published_at DATE,
    first_seen VARCHAR NOT NULL,
    last_seen VARCHAR NOT NULL
);
CREATE INDEX ix_observation_source_url ON document_observations (source_id, url, id);
CREATE INDEX ix_document_observations_document_id ON document_observations (document_id);

CREATE TABLE crawl_runs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    trigger VARCHAR NOT NULL,
    status VARCHAR DEFAULT 'running' NOT NULL,
    started VARCHAR NOT NULL,
    finished VARCHAR,
    error VARCHAR,
    counts JSON NOT NULL
);
CREATE INDEX ix_crawl_runs_company_id ON crawl_runs (company_id);
CREATE UNIQUE INDEX uq_active_crawl ON crawl_runs (company_id) WHERE status = 'running';

CREATE TABLE crawl_source_results (
    id INTEGER PRIMARY KEY,
    run_id INTEGER NOT NULL REFERENCES crawl_runs(id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    health VARCHAR NOT NULL,
    checked_at VARCHAR NOT NULL,
    counts JSON NOT NULL,
    failures JSON NOT NULL
);
CREATE INDEX ix_crawl_source_results_run_id ON crawl_source_results (run_id);
CREATE INDEX ix_crawl_source_results_source_id ON crawl_source_results (source_id);

CREATE TABLE analysis_records (
    document_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    status VARCHAR NOT NULL,
    created_at VARCHAR NOT NULL
);

CREATE TABLE signals (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    category VARCHAR NOT NULL,
    competitor VARCHAR,
    title VARCHAR NOT NULL,
    what_happened VARCHAR NOT NULL,
    event_date DATE,
    published_at DATE,
    discovered_at VARCHAR NOT NULL,
    source_url VARCHAR NOT NULL,
    evidence_snippet VARCHAR NOT NULL,
    verified BOOLEAN NOT NULL,
    verification_status VARCHAR NOT NULL,
    why_it_matters VARCHAR NOT NULL,
    business_area VARCHAR NOT NULL,
    type VARCHAR NOT NULL,
    suggested_action VARCHAR NOT NULL,
    suggested_owner VARCHAR NOT NULL,
    urgency INTEGER NOT NULL,
    relevance INTEGER NOT NULL,
    impact INTEGER NOT NULL,
    credibility INTEGER NOT NULL,
    recency INTEGER NOT NULL,
    novelty INTEGER NOT NULL,
    rank_score FLOAT NOT NULL,
    rank_explanation VARCHAR NOT NULL,
    reliability INTEGER NOT NULL,
    evidence_strength INTEGER NOT NULL,
    strategic_relevance INTEGER NOT NULL,
    interpretation_flag BOOLEAN NOT NULL
);
CREATE INDEX ix_signals_source_id ON signals (source_id);
CREATE INDEX ix_signals_company_id ON signals (company_id);

CREATE TABLE briefs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    week DATE NOT NULL,
    markdown VARCHAR NOT NULL,
    created_at VARCHAR NOT NULL,
    updated_at VARCHAR NOT NULL,
    UNIQUE (company_id, week)
);

CREATE TABLE actions (
    id INTEGER PRIMARY KEY,
    brief_id INTEGER NOT NULL REFERENCES briefs(id) ON DELETE CASCADE,
    signal_id INTEGER NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
    action VARCHAR NOT NULL,
    owner VARCHAR NOT NULL,
    priority VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    status VARCHAR DEFAULT 'open' NOT NULL,
    UNIQUE (brief_id, signal_id)
);

CREATE TABLE settings (
    company_id INTEGER PRIMARY KEY REFERENCES companies(id) ON DELETE CASCADE,
    timezone VARCHAR DEFAULT 'UTC' NOT NULL,
    briefing_time VARCHAR DEFAULT '09:00' NOT NULL,
    monitoring_hours INTEGER DEFAULT 0 NOT NULL,
    source_refresh_days INTEGER DEFAULT 0 NOT NULL,
    audit_day INTEGER DEFAULT 1 NOT NULL,
    audit_every_months INTEGER DEFAULT 1 NOT NULL
);

CREATE TABLE job_runs (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    job VARCHAR NOT NULL,
    trigger VARCHAR NOT NULL,
    slot VARCHAR,
    status VARCHAR DEFAULT 'running' NOT NULL,
    started VARCHAR NOT NULL,
    finished VARCHAR,
    error VARCHAR,
    details JSON NOT NULL,
    UNIQUE (company_id, job, slot)
);
CREATE INDEX ix_job_runs_company_id ON job_runs (company_id);
CREATE UNIQUE INDEX uq_active_job ON job_runs (company_id) WHERE status = 'running';
