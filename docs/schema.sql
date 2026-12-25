-- ReconLoop — Supabase (Postgres) schema
-- Paste into the Supabase SQL editor. Idempotent: safe to re-run on an existing project.
--
-- SUPABASE_KEY must be the project's *secret* key (server-side only). Row level security is
-- enabled below without any policies, so public keys can neither read nor write.

-- One row per pipeline execution. Counts are per ledger order and sum to total_events.
CREATE TABLE IF NOT EXISTS recon_runs (
    run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    seed INTEGER,
    total_events INTEGER NOT NULL,
    auto_matched_count INTEGER NOT NULL,
    review_count INTEGER NOT NULL,
    exception_count INTEGER NOT NULL,
    match_rate NUMERIC(5,4) NOT NULL,
    processing_time_ms NUMERIC(10,2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per MatchRecord (every match/no-match decision).
-- details holds root_cause, reason, exposure_paise, explanation_source and
-- explanation_confidence for everything that did not auto-match.
CREATE TABLE IF NOT EXISTS audit_log (
    match_id UUID PRIMARY KEY,
    run_id UUID REFERENCES recon_runs(run_id),
    txn_ids TEXT[] NOT NULL,
    match_stage TEXT NOT NULL CHECK (match_stage IN ('exact', 'fuzzy', 'unmatched')),
    confidence_score NUMERIC(4,3) NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('auto_matched', 'needs_review', 'exception')),
    rule_or_model TEXT NOT NULL,
    matched_at TIMESTAMPTZ NOT NULL,
    explanation TEXT DEFAULT '',
    details JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One row per human decision. Changing your mind appends another row; the latest wins.
CREATE TABLE IF NOT EXISTS resolution_log (
    resolution_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id UUID NOT NULL REFERENCES audit_log(match_id),
    run_id UUID REFERENCES recon_runs(run_id),
    root_cause TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL CHECK (action IN ('approved', 'corrected', 'written_off', 'escalated')),
    note TEXT NOT NULL DEFAULT '',
    resolved_by TEXT NOT NULL DEFAULT '',
    resolved_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- For databases created before decisions recorded their root cause.
ALTER TABLE resolution_log ADD COLUMN IF NOT EXISTS root_cause TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_recon_runs_created_at ON recon_runs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_log_run_status ON audit_log (run_id, status);
CREATE INDEX IF NOT EXISTS idx_audit_log_txn_ids ON audit_log USING GIN (txn_ids);
CREATE INDEX IF NOT EXISTS idx_resolution_log_match_id ON resolution_log (match_id, resolved_at);
CREATE INDEX IF NOT EXISTS idx_resolution_log_root_cause ON resolution_log (root_cause, resolved_at DESC);
-- Superseded by idx_audit_log_run_status.
DROP INDEX IF EXISTS idx_audit_log_run_id;
DROP INDEX IF EXISTS idx_audit_log_status;

-- Append-only: the database itself rejects changes to history, whoever is asking.
CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
END;
$$;

DO $$
DECLARE
    audited TEXT;
BEGIN
    FOREACH audited IN ARRAY ARRAY['recon_runs', 'audit_log', 'resolution_log'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS append_only ON %I', audited);
        EXECUTE format(
            'CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON %I '
            'FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation()', audited);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', audited);
        -- Supabase's API only sees tables granted explicitly. Secret keys act as service_role.
        IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'service_role') THEN
            EXECUTE format('GRANT SELECT, INSERT ON %I TO service_role', audited);
        END IF;
    END LOOP;
END;
$$;
