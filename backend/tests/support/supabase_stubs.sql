-- Minimal stand-ins for the parts of Supabase that migrations and RLS rely on.
-- Applied ONLY to disposable test databases (local pgserver, CI postgres service).
-- Never run this against a Supabase project: there these objects already exist.
--
-- Mirrors Supabase behaviour that matters for PaperMark:
--   * roles anon / authenticated / service_role (nologin, assumed via SET ROLE)
--   * auth.users with the columns the application reads
--   * auth.uid() reading the `sub` claim from request.jwt.claims, like Supabase

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin noinherit;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin noinherit;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then
    create role service_role nologin noinherit bypassrls;
  end if;
end
$$;

create schema if not exists auth;

create table if not exists auth.users (
  id uuid primary key default gen_random_uuid(),
  email text,
  created_at timestamptz not null default now()
);

create or replace function auth.uid() returns uuid
language sql stable as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')
  )::uuid
$$;

grant usage on schema auth to anon, authenticated, service_role;
grant execute on function auth.uid() to anon, authenticated, service_role;

-- Supabase's default: the Data API roles may use the public schema.
grant usage on schema public to anon, authenticated, service_role;

-- Supabase Storage metadata tables (only the columns PaperMark's migrations touch).
create schema if not exists storage;

create table if not exists storage.buckets (
  id text primary key,
  name text not null,
  public boolean default false,
  file_size_limit bigint,
  allowed_mime_types text[],
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

create table if not exists storage.objects (
  id uuid primary key default gen_random_uuid(),
  bucket_id text references storage.buckets (id),
  name text,
  created_at timestamptz default now()
);
alter table storage.objects enable row level security;
