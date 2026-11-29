"""Submissions, page geometry and private storage buckets.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29

docs/02-database-schema.md §4.6, §4.7 and §5 (storage), docs/06 §5.

* Once a submission is finalised, its original file reference (path, SHA-256, size, page
  count) can never change (trigger). Originals are written once and never modified.
* Buckets `answer-scripts`, `evaluated-scripts`, `scheme-documents` are private
  (`public = false`, PDF only). No storage policy grants `anon` or `authenticated` anything:
  every object access goes through short-lived signed URLs issued by the backend.
* RLS forced; admin-only for now. Teacher read access to assigned submissions arrives with
  assignments (migration 0005).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Supabase Free allows 50 MB per file; the application limit (default 40 MB) is lower.
BUCKETS = {
    "answer-scripts": 52428800,
    "evaluated-scripts": 52428800,
    "scheme-documents": 52428800,
}


def upgrade() -> None:
    op.execute(
        """
        create table public.submissions (
          id uuid primary key default gen_random_uuid(),
          exam_id uuid not null references public.exams (id),
          register_number text not null
            check (register_number ~ '^[A-Za-z0-9][A-Za-z0-9/_.-]{0,49}$'),
          student_name text check (char_length(student_name) <= 200),
          status public.submission_status not null default 'uploading',
          source public.submission_source not null,
          external_ref text check (char_length(external_ref) <= 200),
          -- Quarantine object of the upload in progress (ADR 0003); cleared once finalised.
          upload_path text check (char_length(upload_path) <= 500),
          original_path text check (char_length(original_path) <= 500),
          original_sha256 char(64) check (original_sha256 ~ '^[0-9a-f]{64}$'),
          file_size_bytes bigint check (file_size_bytes > 0),
          page_count int check (page_count > 0),
          rejection_reason text check (char_length(rejection_reason) <= 500),
          evaluated_pdf_path text check (char_length(evaluated_pdf_path) <= 500),
          evaluated_pdf_version int not null default 0 check (evaluated_pdf_version >= 0),
          final_total numeric(6,2),
          uploaded_by uuid references public.profiles (id),
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now(),
          constraint submissions_register_key unique (exam_id, register_number),
          constraint submissions_ready_has_file check (
            status in ('uploading', 'validating', 'rejected')
            or (original_path is not null and original_sha256 is not null
                and file_size_bytes is not null and page_count is not null)
          )
        )
        """
    )
    op.execute(
        "create unique index submissions_external_ref_key on public.submissions "
        "(exam_id, source, external_ref) where external_ref is not null"
    )
    op.execute("create index submissions_exam_status_idx on public.submissions (exam_id, status)")
    op.execute("create index submissions_sha256_idx on public.submissions (original_sha256)")
    op.execute(
        "create trigger submissions_set_updated_at before update on public.submissions "
        "for each row execute function app.set_updated_at()"
    )
    op.execute(
        """
        create function app.submission_original_immutable() returns trigger
        language plpgsql set search_path = '' as $$
        begin
          if old.original_path is not null and (
               new.original_path is distinct from old.original_path
            or new.original_sha256 is distinct from old.original_sha256
            or new.file_size_bytes is distinct from old.file_size_bytes
            or new.page_count is distinct from old.page_count) then
            raise exception 'the original answer script of a submission cannot be changed'
              using errcode = 'check_violation';
          end if;
          if new.exam_id is distinct from old.exam_id then
            raise exception 'a submission cannot move to another exam'
              using errcode = 'check_violation';
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger submissions_original_immutable before update on public.submissions "
        "for each row execute function app.submission_original_immutable()"
    )

    op.execute(
        """
        create table public.submission_pages (
          id uuid primary key default gen_random_uuid(),
          submission_id uuid not null references public.submissions (id) on delete cascade,
          page_number int not null check (page_number >= 1),
          width_pt numeric(8,2) not null check (width_pt > 0),
          height_pt numeric(8,2) not null check (height_pt > 0),
          rotation smallint not null default 0 check (rotation in (0, 90, 180, 270)),
          ocr_text text,
          ocr_blocks jsonb,
          ocr_engine text,
          constraint submission_pages_number_key unique (submission_id, page_number)
        )
        """
    )

    bucket_sql = sa.text(
        """
        insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
        values (:name, :name, false, :size_limit, array['application/pdf'])
        on conflict (id) do update
          set public = false, file_size_limit = excluded.file_size_limit,
              allowed_mime_types = excluded.allowed_mime_types
        """
    )
    for name, limit in BUCKETS.items():
        op.execute(bucket_sql.bindparams(name=name, size_limit=limit))

    op.execute("revoke all on function app.submission_original_immutable() from public")
    for table in ("submissions", "submission_pages"):
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
        op.execute(
            f"create policy {table}_admin on public.{table} for all to authenticated "
            "using (app.is_admin()) with check (app.is_admin())"
        )
    op.execute("grant select, insert, update, delete on public.submissions to authenticated")
    op.execute("grant select, insert, delete on public.submission_pages to authenticated")


def downgrade() -> None:
    op.execute("drop table if exists public.submission_pages")
    op.execute("drop table if exists public.submissions")
    op.execute("drop function if exists app.submission_original_immutable()")
    # Buckets are kept: they may hold objects, and dropping storage is a manual decision.
