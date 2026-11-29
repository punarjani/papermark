"""Job queue and AI evaluations.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29

docs/02-database-schema.md §4.13 and §4.16 (migration plan item 8). Decisions: ADR 0007.

* `jobs` is a durable queue: workers claim with `FOR UPDATE SKIP LOCKED`, hold a lease
  (`locked_until`) so a crashed worker never strands a job, retry with exponential back-off
  up to `max_attempts`. `dedupe_key` keeps one live job per purpose.
* `ai_evaluations` stores AI suggestions (Phase 8 writes them). Suggestions never become marks
  by themselves: only a teacher action writes `question_marks` (`ai_accepted`/`ai_modified`
  with a link back), enforced in Phase 8.
* Only the backend's privileged connection writes jobs; administrators read them. Teachers read
  their own AI jobs and the suggestions of scripts they hold a live assignment for (Phase 8).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create table public.jobs (
          id uuid primary key default gen_random_uuid(),
          type text not null check (type ~ '^[a-z_]{3,40}$'),
          payload jsonb not null default '{}'::jsonb check (jsonb_typeof(payload) = 'object'),
          status public.job_status not null default 'queued',
          priority smallint not null default 100,
          attempts int not null default 0 check (attempts >= 0),
          max_attempts int not null default 3 check (max_attempts between 1 and 20),
          run_after timestamptz not null default now(),
          locked_until timestamptz,
          locked_by text check (char_length(locked_by) <= 200),
          last_error text check (char_length(last_error) <= 4000),
          result jsonb,
          dedupe_key text check (char_length(dedupe_key) <= 300),
          created_by uuid references public.profiles (id),
          created_at timestamptz not null default now(),
          started_at timestamptz,
          finished_at timestamptz
        )
        """
    )
    op.execute("create index jobs_claim_idx on public.jobs (status, priority, run_after)")
    # One QUEUED job per purpose (ADR 0007 §2): a change during a run (e.g. approval while a
    # PDF renders) must be able to queue a fresh run.
    op.execute(
        "create unique index jobs_dedupe_queued_idx on public.jobs (dedupe_key) "
        "where status = 'queued' and dedupe_key is not null"
    )
    op.execute("create index jobs_type_created_idx on public.jobs (type, created_at desc)")

    op.execute(
        """
        create table public.ai_evaluations (
          id uuid primary key default gen_random_uuid(),
          submission_id uuid not null references public.submissions (id),
          exam_question_id uuid not null references public.exam_questions (id),
          marking_scheme_id uuid not null references public.marking_schemes (id),
          job_id uuid references public.jobs (id),
          status public.ai_status not null default 'queued',
          provider text not null check (char_length(provider) <= 100),
          model text not null check (char_length(model) <= 200),
          prompt_version text not null check (char_length(prompt_version) <= 50),
          transcription text check (char_length(transcription) <= 20000),
          suggested_marks numeric(6,2) check (suggested_marks >= 0),
          max_marks numeric(6,2) not null check (max_marks > 0),
          confidence numeric(3,2) check (confidence between 0 and 1),
          explanation text check (char_length(explanation) <= 4000),
          step_analysis jsonb check (step_analysis is null or jsonb_typeof(step_analysis) = 'array'),
          alternative_method boolean not null default false,
          flags text[] not null default '{}',
          regions jsonb check (regions is null or jsonb_typeof(regions) = 'array'),
          raw_response jsonb,
          error text check (char_length(error) <= 4000),
          decision public.ai_decision not null default 'pending',
          decided_by uuid references public.profiles (id),
          decided_at timestamptz,
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now(),
          constraint ai_evaluations_within_max
            check (suggested_marks is null or suggested_marks <= max_marks),
          constraint ai_evaluations_decision_actor
            check (decision = 'pending' or (decided_by is not null and decided_at is not null))
        )
        """
    )
    op.execute(
        "create index ai_evaluations_latest_idx on public.ai_evaluations "
        "(submission_id, exam_question_id, created_at desc)"
    )
    op.execute("create index ai_evaluations_status_idx on public.ai_evaluations (status)")
    op.execute(
        "create trigger ai_evaluations_set_updated_at before update on public.ai_evaluations "
        "for each row execute function app.set_updated_at()"
    )
    op.execute(
        "alter table public.question_marks add constraint question_marks_ai_evaluation_fkey "
        "foreign key (ai_evaluation_id) references public.ai_evaluations (id)"
    )

    # Users never insert jobs directly. app.enqueue_job() lets the backend queue work in the
    # caller's transaction, with per-role rules; privileged service code is trusted.
    op.execute(
        """
        create function app.enqueue_job(p_type text, p_payload jsonb, p_dedupe text,
                                        p_priority smallint default 100,
                                        p_max_attempts int default 3,
                                        p_created_by uuid default null)
        returns uuid
        language plpgsql security definer set search_path = '' as $$
        declare
          v_id uuid;
          v_by uuid := p_created_by;
          v_sub uuid;
        begin
          if app.caller_is_untrusted() then
            v_by := auth.uid();
            if app.is_admin() then
              if p_type not in ('generate_evaluated_pdf', 'ai_evaluate_submission',
                                'ocr_submission', 'google_import', 'report_export') then
                raise exception 'job type not allowed' using errcode = 'insufficient_privilege';
              end if;
            elsif app.current_user_role() = 'teacher' then
              v_sub := (p_payload ->> 'submission_id')::uuid;
              if p_type = 'generate_evaluated_pdf' and exists (
                   select 1 from public.evaluation_sessions s
                   where s.submission_id = v_sub and s.teacher_id = auth.uid()
                     and s.status = 'submitted') then
                null;
              else
                raise exception 'job type not allowed' using errcode = 'insufficient_privilege';
              end if;
            else
              raise exception 'job type not allowed' using errcode = 'insufficient_privilege';
            end if;
          end if;
          insert into public.jobs (type, payload, dedupe_key, priority, max_attempts, created_by)
          values (p_type, p_payload, p_dedupe, p_priority, p_max_attempts, v_by)
          on conflict (dedupe_key) where status = 'queued' and dedupe_key is not null do nothing
          returning id into v_id;
          return v_id;
        end;
        $$
        """
    )
    op.execute(
        "revoke all on function app.enqueue_job(text, jsonb, text, smallint, int, uuid) from public"
    )
    op.execute(
        "grant execute on function app.enqueue_job(text, jsonb, text, smallint, int, uuid) "
        "to authenticated"
    )

    for table in ("jobs", "ai_evaluations"):
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
        op.execute(
            f"create policy {table}_admin_read on public.{table} for select to authenticated "
            "using (app.is_admin())"
        )
        op.execute(f"grant select on public.{table} to authenticated")


def downgrade() -> None:
    op.execute("drop function if exists app.enqueue_job(text, jsonb, text, smallint, int, uuid)")
    op.execute(
        "alter table public.question_marks drop constraint if exists "
        "question_marks_ai_evaluation_fkey"
    )
    op.execute("drop table if exists public.ai_evaluations")
    op.execute("drop table if exists public.jobs")
