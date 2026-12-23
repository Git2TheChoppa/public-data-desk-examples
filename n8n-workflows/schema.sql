-- Public Data Desk — Financial & B2B Intelligence Pack
-- Optional Postgres tables for Workflows 02, 03, and 05

CREATE TABLE IF NOT EXISTS sec_8k_briefs (
  accession_number TEXT PRIMARY KEY,
  ticker TEXT NOT NULL,
  company TEXT,
  filing_date DATE,
  severity TEXT,
  sentiment TEXT,
  materiality_score INTEGER,
  headline TEXT,
  executive_summary TEXT,
  filing_url TEXT,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS b2b_leads (
  domain TEXT PRIMARY KEY,
  lead_score INTEGER,
  best_email TEXT,
  all_verified_emails TEXT,
  phones TEXT,
  linkedin TEXT,
  enriched_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS competitor_jobs (
  job_id TEXT PRIMARY KEY,
  company TEXT NOT NULL,
  title TEXT NOT NULL,
  signal_category TEXT,
  location TEXT,
  salary TEXT,
  url TEXT,
  detected_at TIMESTAMPTZ DEFAULT NOW()
);
