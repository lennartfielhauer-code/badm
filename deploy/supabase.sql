-- Run once in Supabase: SQL Editor → New query → paste → Run.
create table if not exists leads (
  id uuid primary key,
  site_id text not null,
  site_name text,
  email text not null,
  page text,
  created timestamptz not null default now(),
  conversation jsonb,
  details jsonb
);
-- For tables created before lead details existed.
alter table leads add column if not exists details jsonb;
-- No policies: only the server's service key can read or write, never visitors' browsers.
alter table leads enable row level security;
-- Newer projects don't expose tables to the API automatically; the server's secret key acts as service_role.
grant select, insert, update, delete on public.leads to service_role;
