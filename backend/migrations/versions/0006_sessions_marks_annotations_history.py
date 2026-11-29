"""Evaluation sessions, question marks, mark history and annotations.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29

docs/02-database-schema.md §4.10-4.12 (migration plan item 6). Decisions: ADR 0005.

* A session belongs to exactly one live assignment; only that teacher may work in it.
* Annotations live here, never in the PDF; the original upload is untouched.
* `version` is the optimistic-concurrency counter for annotation and mark batches;
  `last_batch_id` makes a retried batch idempotent.
* Marks: 0 <= awarded <= question max, leaf questions of the session's exam only, frozen once
  the session is submitted (triggers). Every change is recorded in the append-only
  `question_mark_history`.
* `ai_evaluation_id` / `result_question_mark_id` get their foreign keys when those tables are
  created (migrations 0007/0008).
* `app.open_session()` (SECURITY DEFINER) creates or resumes the caller's session and moves
  assignment, script and bundle to "in progress" without granting teachers write access to
  those tables.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create table public.evaluation_sessions (
          id uuid primary key default gen_random_uuid(),
          assignment_id uuid not null unique references public.paper_assignments (id),
          submission_id uuid not null references public.submissions (id),
          teacher_id uuid not null references public.profiles (id),
          status public.session_status not null default 'in_progress',
          version int not null default 1 check (version >= 1),
          last_batch_id uuid,
          last_page int not null default 1 check (last_page >= 1),
          computed_total numeric(6,2),
          section_totals jsonb,
          started_at timestamptz not null default now(),
          last_saved_at timestamptz,
          submitted_at timestamptz,
          reopened_at timestamptz,
          reopen_reason text check (char_length(reopen_reason) <= 500)
        )
        """
    )
    op.execute(
        "create index evaluation_sessions_teacher_status_idx "
        "on public.evaluation_sessions (teacher_id, status)"
    )
    op.execute(
        "create index evaluation_sessions_submission_idx on public.evaluation_sessions (submission_id)"
    )

    op.execute(
        """
        create table public.question_marks (
          id uuid primary key default gen_random_uuid(),
          session_id uuid not null references public.evaluation_sessions (id),
          exam_question_id uuid not null references public.exam_questions (id),
          awarded_marks numeric(6,2) check (awarded_marks >= 0),
          not_attempted boolean not null default false,
          source public.mark_source not null default 'manual',
          ai_evaluation_id uuid,
          comment text check (char_length(comment) <= 2000),
          updated_by uuid references public.profiles (id),
          updated_at timestamptz not null default now(),
          constraint question_marks_session_question_key unique (session_id, exam_question_id),
          constraint question_marks_attempt_consistent
            check (not (not_attempted and awarded_marks is not null)),
          constraint question_marks_ai_link check (source = 'manual' or ai_evaluation_id is not null)
        )
        """
    )
    op.execute(
        "create trigger question_marks_set_updated_at before update on public.question_marks "
        "for each row execute function app.set_updated_at()"
    )

    op.execute(
        """
        create table public.question_mark_history (
          id uuid primary key default gen_random_uuid(),
          question_mark_id uuid references public.question_marks (id),
          result_question_mark_id uuid,
          session_id uuid references public.evaluation_sessions (id),
          exam_question_id uuid not null references public.exam_questions (id),
          old_awarded numeric(6,2),
          new_awarded numeric(6,2),
          old_not_attempted boolean,
          new_not_attempted boolean,
          source public.mark_source not null,
          reason text check (char_length(reason) <= 1000),
          changed_by uuid not null references public.profiles (id),
          changed_at timestamptz not null default now(),
          constraint question_mark_history_one_target
            check ((question_mark_id is null) <> (result_question_mark_id is null)),
          constraint question_mark_history_correction_reason
            check (source <> 'admin_correction' or char_length(btrim(reason)) > 0)
        )
        """
    )
    op.execute(
        "create index question_mark_history_mark_idx "
        "on public.question_mark_history (question_mark_id, changed_at)"
    )
    op.execute(
        "create index question_mark_history_result_idx "
        "on public.question_mark_history (result_question_mark_id, changed_at)"
    )
    op.execute(
        "create trigger question_mark_history_append_only before update or delete "
        "on public.question_mark_history for each row execute function app.forbid_mutation()"
    )
    op.execute(
        "create trigger question_mark_history_no_truncate before truncate "
        "on public.question_mark_history for each statement execute function app.forbid_mutation()"
    )

    op.execute(
        """
        create table public.annotations (
          id uuid primary key,
          session_id uuid not null references public.evaluation_sessions (id),
          page_number int not null check (page_number >= 1),
          type public.annotation_type not null,
          data jsonb not null check (jsonb_typeof(data) = 'object'
                                     and pg_column_size(data) <= 65536),
          z_index int not null default 0,
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now(),
          deleted_at timestamptz
        )
        """
    )
    op.execute(
        "create index annotations_session_page_idx on public.annotations (session_id, page_number) "
        "where deleted_at is null"
    )
    op.execute(
        "create trigger annotations_set_updated_at before update on public.annotations "
        "for each row execute function app.set_updated_at()"
    )

    # ------------------------------------------------------------------ integrity triggers
    op.execute(
        """
        create function app.session_writable(p_session uuid) returns boolean
        language sql stable security definer set search_path = '' as $$
          select exists (
            select 1 from public.evaluation_sessions s
            join public.paper_assignments a on a.id = s.assignment_id
            where s.id = p_session and s.status <> 'submitted' and a.status <> 'revoked'
          )
        $$
        """
    )
    op.execute(
        """
        create function app.check_question_mark() returns trigger
        language plpgsql security definer set search_path = '' as $$
        declare
          v_max numeric;
          v_step numeric;
        begin
          if not app.session_writable(new.session_id) then
            raise exception 'this evaluation is submitted or withdrawn and cannot be changed'
              using errcode = 'check_violation';
          end if;
          select q.max_marks, e.marks_step into v_max, v_step
          from public.exam_questions q
          join public.exams e on e.id = q.exam_id
          join public.submissions s on s.exam_id = q.exam_id
          join public.evaluation_sessions es on es.submission_id = s.id
          where q.id = new.exam_question_id and es.id = new.session_id;
          if v_max is null then
            raise exception 'question does not belong to this evaluation'
              using errcode = 'check_violation';
          end if;
          if exists (select 1 from public.exam_questions c where c.parent_id = new.exam_question_id)
          then
            raise exception 'marks are entered on sub-questions, not on their parent'
              using errcode = 'check_violation';
          end if;
          if new.awarded_marks is not null then
            if new.awarded_marks > v_max then
              raise exception 'awarded marks % exceed the maximum %', new.awarded_marks, v_max
                using errcode = 'check_violation';
            end if;
            if mod(new.awarded_marks, v_step) <> 0 then
              raise exception 'awarded marks must be a multiple of %', v_step
                using errcode = 'check_violation';
            end if;
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger question_marks_check before insert or update on public.question_marks "
        "for each row execute function app.check_question_mark()"
    )
    op.execute(
        """
        create function app.check_annotation_write() returns trigger
        language plpgsql security definer set search_path = '' as $$
        declare
          v_session uuid := case when tg_op = 'DELETE' then old.session_id else new.session_id end;
        begin
          if not app.session_writable(v_session) then
            raise exception 'this evaluation is submitted or withdrawn and cannot be changed'
              using errcode = 'check_violation';
          end if;
          if tg_op = 'UPDATE' and new.session_id <> old.session_id then
            raise exception 'annotations cannot move between evaluations'
              using errcode = 'check_violation';
          end if;
          if tg_op <> 'DELETE' and new.page_number > (
               select s.page_count from public.submissions s
               join public.evaluation_sessions es on es.submission_id = s.id
               where es.id = new.session_id) then
            raise exception 'page % does not exist in this script', new.page_number
              using errcode = 'check_violation';
          end if;
          return case when tg_op = 'DELETE' then old else new end;
        end;
        $$
        """
    )
    op.execute(
        "create trigger annotations_check before insert or update or delete on public.annotations "
        "for each row execute function app.check_annotation_write()"
    )

    # ------------------------------------------------------------- open / resume
    op.execute(
        """
        create function app.open_session(p_assignment uuid) returns uuid
        language plpgsql security definer set search_path = '' as $$
        declare
          a record;
          v_session uuid;
        begin
          select pa.* into a from public.paper_assignments pa
          join public.profiles p on p.id = pa.teacher_id and p.is_active
          where pa.id = p_assignment and pa.teacher_id = auth.uid() and pa.status <> 'revoked'
          for update of pa;
          if not found then
            raise exception 'assignment not found' using errcode = 'no_data_found';
          end if;
          select id into v_session from public.evaluation_sessions where assignment_id = a.id;
          if v_session is null then
            insert into public.evaluation_sessions (assignment_id, submission_id, teacher_id)
            values (a.id, a.submission_id, a.teacher_id)
            returning id into v_session;
            update public.paper_assignments set status = 'in_progress'
              where id = a.id and status = 'assigned';
            update public.submissions set status = 'in_evaluation'
              where id = a.submission_id and status = 'assigned';
            update public.bundles set status = 'in_progress'
              where id = a.bundle_id and status = 'assigned';
          end if;
          return v_session;
        end;
        $$
        """
    )

    for fn in (
        "app.session_writable(uuid)",
        "app.check_question_mark()",
        "app.check_annotation_write()",
        "app.open_session(uuid)",
    ):
        op.execute(f"revoke all on function {fn} from public")
    op.execute("grant execute on function app.session_writable(uuid) to authenticated")
    op.execute("grant execute on function app.open_session(uuid) to authenticated")

    # ----------------------------------------------------------------------- RLS
    own_session = (
        "exists (select 1 from public.evaluation_sessions s where s.id = session_id "
        "and s.teacher_id = auth.uid()) and app.current_user_role() = 'teacher'"
    )
    for table in ("evaluation_sessions", "question_marks", "question_mark_history", "annotations"):
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
        op.execute(
            f"create policy {table}_admin_read on public.{table} for select to authenticated "
            "using (app.is_admin())"
        )
    op.execute(
        # A reassigned (revoked) teacher no longer sees the session; marks and annotations
        # follow, because their policies read sessions through this policy.
        "create policy evaluation_sessions_teacher on public.evaluation_sessions "
        "for select to authenticated using (teacher_id = auth.uid() "
        "and app.current_user_role() = 'teacher' and exists (select 1 from "
        "public.paper_assignments a where a.id = assignment_id and a.status <> 'revoked'))"
    )
    op.execute(
        "create policy evaluation_sessions_teacher_update on public.evaluation_sessions "
        "for update to authenticated using (teacher_id = auth.uid() "
        "and app.current_user_role() = 'teacher' and app.session_writable(id)) "
        "with check (teacher_id = auth.uid())"
    )
    for table in ("question_marks", "annotations"):
        op.execute(
            f"create policy {table}_teacher on public.{table} for all to authenticated "
            f"using ({own_session}) with check ({own_session} and app.session_writable(session_id))"
        )
    op.execute(
        f"create policy question_mark_history_teacher_read on public.question_mark_history "
        f"for select to authenticated using ({own_session})"
    )
    op.execute(
        "create policy question_mark_history_insert on public.question_mark_history "
        "for insert to authenticated with check (changed_by = auth.uid() and "
        f"(app.is_admin() or ({own_session})))"
    )
    op.execute("grant select on public.evaluation_sessions to authenticated")
    op.execute(
        "grant update (version, last_batch_id, last_page, computed_total, section_totals, "
        "last_saved_at) on public.evaluation_sessions to authenticated"
    )
    op.execute("grant select, insert, update on public.question_marks to authenticated")
    op.execute("grant select, insert, update on public.annotations to authenticated")
    op.execute("grant select, insert on public.question_mark_history to authenticated")


def downgrade() -> None:
    op.execute("drop table if exists public.annotations")
    op.execute("drop table if exists public.question_mark_history")
    op.execute("drop table if exists public.question_marks")
    op.execute("drop table if exists public.evaluation_sessions")
    for fn in (
        "app.open_session(uuid)",
        "app.check_annotation_write()",
        "app.check_question_mark()",
        "app.session_writable(uuid)",
    ):
        op.execute(f"drop function if exists {fn}")
