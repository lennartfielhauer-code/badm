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

-- Chat log for the customer dashboard: one row per answered question (the full entry is in `data`).
create table if not exists chats (
  id bigint generated always as identity primary key,
  site_id text not null,
  ts double precision not null,
  data jsonb not null
);
create index if not exists chats_site_ts on chats (site_id, ts);
alter table chats enable row level security;

-- Knowledge entries a business adds in the dashboard: all entries of one site in one row.
create table if not exists knowledge (
  site_id text primary key,
  entries jsonb not null default '[]'::jsonb
);
alter table knowledge enable row level security;

grant select, insert, update, delete on public.chats, public.knowledge to service_role;
