-- Run once in Supabase: SQL Editor → New query → paste → Run.
create table if not exists leads (
  id uuid primary key,
  site_id text not null,
  site_name text,
  email text not null,
  page text,
  created timestamptz not null default now(),
  conversation jsonb
);
-- No policies: only the server's service key can read or write, never visitors' browsers.
alter table leads enable row level security;
