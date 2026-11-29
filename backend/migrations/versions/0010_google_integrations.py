"""Google Classroom and Forms integrations.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29

docs/02 §4.15 (migration plan item 10). Decisions: ADR 0009.

* `google_integrations`: one connected Google account per admin and product, refresh token
  encrypted (AES-256-GCM, key from env). The encrypted column is not readable by the
  `authenticated` role at all (column grants): only the backend's privileged connection
  decrypts it, for imports.
* `google_oauth_states`: single-use OAuth `state` with the PKCE verifier (encrypted),
  10-minute lifetime; consumed by the callback.
* `exam_external_sources`: links an exam to a coursework or a form, with the register-number
  mapping; imports are idempotent through `submissions (exam_id, source, external_ref)`.
* Administrators only (forced RLS).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create table public.google_integrations (
          id uuid primary key default gen_random_uuid(),
          profile_id uuid not null references public.profiles (id),
          provider public.integration_provider not null,
          google_account_email text not null check (char_length(google_account_email) <= 320),
          scopes text[] not null,
          refresh_token_encrypted bytea not null,
          status public.integration_status not null default 'active',
          connected_at timestamptz not null default now(),
          last_synced_at timestamptz,
          last_error text check (char_length(last_error) <= 1000),
          constraint google_integrations_account_key unique (profile_id, provider, google_account_email)
        )
        """
    )
    op.execute(
        """
        create table public.google_oauth_states (
          state text primary key check (char_length(state) between 32 and 128),
          profile_id uuid not null references public.profiles (id),
          provider public.integration_provider not null,
          code_verifier_encrypted bytea not null,
          created_at timestamptz not null default now(),
          expires_at timestamptz not null default now() + interval '10 minutes'
        )
        """
    )
    op.execute(
        """
        create table public.exam_external_sources (
          id uuid primary key default gen_random_uuid(),
          exam_id uuid not null references public.exams (id),
          integration_id uuid not null references public.google_integrations (id),
          provider public.integration_provider not null,
          course_id text check (char_length(course_id) <= 100),
          coursework_id text check (char_length(coursework_id) <= 100),
          form_id text check (char_length(form_id) <= 200),
          register_number_field text check (char_length(register_number_field) <= 200),
          file_question_id text check (char_length(file_question_id) <= 200),
          register_mapping jsonb not null default '{"mode": "email_local_part"}'::jsonb
            check (jsonb_typeof(register_mapping) = 'object'),
          title text check (char_length(title) <= 300),
          created_by uuid references public.profiles (id),
          created_at timestamptz not null default now(),
          last_imported_at timestamptz,
          last_result jsonb,
          constraint exam_external_sources_target check (
            (provider = 'google_classroom' and course_id is not null and coursework_id is not null
             and form_id is null)
            or (provider = 'google_forms' and form_id is not null and course_id is null
                and register_number_field is not null and file_question_id is not null)
          )
        )
        """
    )
    op.execute(
        "create index exam_external_sources_exam_idx on public.exam_external_sources (exam_id)"
    )

    for table in ("google_integrations", "google_oauth_states", "exam_external_sources"):
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
        op.execute(
            f"create policy {table}_admin on public.{table} for all to authenticated "
            "using (app.is_admin()) with check (app.is_admin())"
        )
    # The encrypted token is never readable through the user role.
    op.execute(
        "grant select (id, profile_id, provider, google_account_email, scopes, status, "
        "connected_at, last_synced_at, last_error) on public.google_integrations to authenticated"
    )
    op.execute(
        "grant update (status, last_synced_at, last_error) on public.google_integrations "
        "to authenticated"
    )
    op.execute(
        "grant select, insert, update, delete on public.exam_external_sources to authenticated"
    )


def downgrade() -> None:
    op.execute("drop table if exists public.exam_external_sources")
    op.execute("drop table if exists public.google_oauth_states")
    op.execute("drop table if exists public.google_integrations")
