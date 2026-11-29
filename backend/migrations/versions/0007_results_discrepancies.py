"""Results, result question marks, discrepancies; submit / reopen functions.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29

docs/02-database-schema.md §4.13a-4.13c and §7 (migration plan item 7). Decisions: ADR 0006.

* `submission_results` holds the FINAL marks, separate from the teacher's valuation, so admin
  corrections never overwrite teacher work. `result_question_marks` are copied from the
  submitted valuation; corrections change only these rows (reason mandatory) and are recorded
  in `question_mark_history`.
* Teacher approval is mandatory before finalisation: a result can only be created from, and
  approved against, a session whose status is `submitted` (triggers).
* An approved result is read-only until an admin reopens it.
* `app.submit_session()` and `app.reopen_session()` (SECURITY DEFINER) are the only paths that
  freeze or unfreeze a valuation and move assignment, script and bundle status; teachers have
  no write grants on those tables or on results.
* `discrepancies` exists for second valuation (V2); no V1 code path writes it.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create table public.submission_results (
          id uuid primary key default gen_random_uuid(),
          submission_id uuid not null unique references public.submissions (id),
          status public.result_status not null default 'pending_review',
          method public.result_method not null default 'single_valuation',
          source_session_id uuid references public.evaluation_sessions (id),
          total numeric(6,2) not null check (total >= 0),
          section_totals jsonb not null default '{}'::jsonb
            check (jsonb_typeof(section_totals) = 'object'),
          version int not null default 1 check (version >= 1),
          reviewed_by uuid references public.profiles (id),
          approved_by uuid references public.profiles (id),
          approved_at timestamptz,
          withheld_reason text check (char_length(withheld_reason) <= 1000),
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now(),
          constraint submission_results_approval
            check (status <> 'approved' or (approved_by is not null and approved_at is not null)),
          constraint submission_results_withheld_reason
            check (status <> 'withheld' or char_length(btrim(coalesce(withheld_reason, ''))) > 0)
        )
        """
    )
    op.execute("create index submission_results_status_idx on public.submission_results (status)")
    op.execute(
        "create trigger submission_results_set_updated_at before update on "
        "public.submission_results for each row execute function app.set_updated_at()"
    )

    op.execute(
        """
        create table public.result_question_marks (
          id uuid primary key default gen_random_uuid(),
          result_id uuid not null references public.submission_results (id),
          exam_question_id uuid not null references public.exam_questions (id),
          awarded_marks numeric(6,2) check (awarded_marks >= 0),
          not_attempted boolean not null default false,
          source public.mark_source not null default 'manual',
          source_question_mark_id uuid references public.question_marks (id),
          correction_reason text check (char_length(correction_reason) <= 1000),
          updated_by uuid references public.profiles (id),
          updated_at timestamptz not null default now(),
          constraint result_question_marks_result_question_key unique (result_id, exam_question_id),
          constraint result_question_marks_attempt_consistent
            check (not (not_attempted and awarded_marks is not null)),
          constraint result_question_marks_correction_reason
            check (source <> 'admin_correction'
                   or char_length(btrim(coalesce(correction_reason, ''))) > 0)
        )
        """
    )
    op.execute(
        "create trigger result_question_marks_set_updated_at before update on "
        "public.result_question_marks for each row execute function app.set_updated_at()"
    )
    # 0006's history check let a NULL reason through (NULL > 0 is not false): replace it.
    op.execute(
        "alter table public.question_mark_history "
        "drop constraint question_mark_history_correction_reason"
    )
    op.execute(
        "alter table public.question_mark_history add constraint "
        "question_mark_history_correction_reason check (source <> 'admin_correction' "
        "or char_length(btrim(coalesce(reason, ''))) > 0)"
    )
    op.execute(
        "alter table public.question_mark_history add constraint "
        "question_mark_history_result_mark_fkey foreign key (result_question_mark_id) "
        "references public.result_question_marks (id)"
    )

    op.execute(
        """
        create table public.discrepancies (
          id uuid primary key default gen_random_uuid(),
          submission_id uuid not null references public.submissions (id),
          exam_question_id uuid references public.exam_questions (id),
          first_session_id uuid not null references public.evaluation_sessions (id),
          second_session_id uuid not null references public.evaluation_sessions (id),
          first_value numeric(6,2) not null,
          second_value numeric(6,2) not null,
          difference numeric(6,2) generated always as (abs(first_value - second_value)) stored,
          threshold_applied numeric(6,2) not null,
          status public.discrepancy_status not null default 'open',
          moderation_session_id uuid references public.evaluation_sessions (id),
          resolution_note text check (char_length(resolution_note) <= 2000),
          resolved_by uuid references public.profiles (id),
          resolved_at timestamptz,
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now(),
          constraint discrepancies_distinct_sessions check (first_session_id <> second_session_id)
        )
        """
    )
    op.execute(
        "create unique index discrepancies_one_open_idx on public.discrepancies "
        "(submission_id, coalesce(exam_question_id, '00000000-0000-0000-0000-000000000000'::uuid)) "
        "where status in ('open', 'moderation_assigned')"
    )

    # ------------------------------------------------------------------ integrity triggers
    op.execute(
        """
        create function app.check_result() returns trigger
        language plpgsql security definer set search_path = '' as $$
        declare
          v_ok boolean;
        begin
          if tg_op = 'UPDATE' and old.status = 'approved' and new.status = 'approved' then
            raise exception 'an approved result is read-only; reopen it first'
              using errcode = 'check_violation';
          end if;
          if tg_op = 'UPDATE' and new.submission_id <> old.submission_id then
            raise exception 'a result cannot move between scripts' using errcode = 'check_violation';
          end if;
          if tg_op = 'INSERT' or new.status = 'approved' then
            -- Teacher approval is mandatory: the source valuation must be submitted.
            select exists (
              select 1 from public.evaluation_sessions s
              where s.id = new.source_session_id and s.submission_id = new.submission_id
                and s.status = 'submitted'
            ) into v_ok;
            if not v_ok then
              raise exception 'a result requires a submitted teacher valuation'
                using errcode = 'check_violation';
            end if;
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger submission_results_check before insert or update on "
        "public.submission_results for each row execute function app.check_result()"
    )
    op.execute(
        """
        create function app.check_result_mark() returns trigger
        language plpgsql security definer set search_path = '' as $$
        declare
          v_result uuid := case when tg_op = 'DELETE' then old.result_id else new.result_id end;
          v_status public.result_status;
          v_max numeric;
          v_step numeric;
        begin
          select r.status into v_status from public.submission_results r where r.id = v_result;
          if v_status = 'approved' then
            raise exception 'an approved result is read-only; reopen it first'
              using errcode = 'check_violation';
          end if;
          if tg_op = 'DELETE' then
            return old;
          end if;
          if tg_op = 'UPDATE' and (new.result_id <> old.result_id
                                   or new.exam_question_id <> old.exam_question_id) then
            raise exception 'result marks cannot move' using errcode = 'check_violation';
          end if;
          select q.max_marks, e.marks_step into v_max, v_step
          from public.exam_questions q
          join public.exams e on e.id = q.exam_id
          join public.submissions s on s.exam_id = q.exam_id
          join public.submission_results r on r.submission_id = s.id
          where q.id = new.exam_question_id and r.id = new.result_id;
          if v_max is null then
            raise exception 'question does not belong to this result' using errcode = 'check_violation';
          end if;
          if exists (select 1 from public.exam_questions c where c.parent_id = new.exam_question_id)
          then
            raise exception 'marks are entered on sub-questions, not on their parent'
              using errcode = 'check_violation';
          end if;
          if new.awarded_marks is not null and (new.awarded_marks > v_max
                                                or mod(new.awarded_marks, v_step) <> 0) then
            raise exception 'awarded marks % are outside 0..% or not a multiple of %',
              new.awarded_marks, v_max, v_step using errcode = 'check_violation';
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger result_question_marks_check before insert or update or delete on "
        "public.result_question_marks for each row execute function app.check_result_mark()"
    )

    # ------------------------------------------------------------- submit / reopen
    op.execute(
        """
        create function app.submit_session(p_session uuid, p_total numeric, p_section_totals jsonb)
        returns uuid
        language plpgsql security definer set search_path = '' as $$
        declare
          s record;
          v_result uuid;
          v_status public.result_status;
          m record;
          r record;
        begin
          select es.* into s from public.evaluation_sessions es
          join public.paper_assignments a on a.id = es.assignment_id and a.status <> 'revoked'
          join public.profiles p on p.id = es.teacher_id and p.is_active and p.role = 'teacher'
          where es.id = p_session and es.teacher_id = auth.uid()
          for update of es;
          if not found then
            raise exception 'session not found' using errcode = 'no_data_found';
          end if;
          if s.status = 'submitted' then
            raise exception 'this evaluation is already submitted' using errcode = 'check_violation';
          end if;
          select id, status into v_result, v_status from public.submission_results
            where submission_id = s.submission_id for update;
          if v_status = 'approved' then
            raise exception 'the result of this script is approved' using errcode = 'check_violation';
          end if;

          update public.evaluation_sessions
            set status = 'submitted', submitted_at = now(), computed_total = p_total,
                section_totals = p_section_totals, version = version + 1, last_saved_at = now()
            where id = s.id;
          update public.paper_assignments set status = 'submitted' where id = s.assignment_id;
          update public.submissions set status = 'under_review' where id = s.submission_id;
          update public.bundles b set status = 'completed'
            from public.paper_assignments a
            where a.id = s.assignment_id and b.id = a.bundle_id
              and not exists (select 1 from public.paper_assignments o
                              where o.bundle_id = b.id and o.status in ('assigned', 'in_progress'));

          if v_result is null then
            insert into public.submission_results
              (submission_id, status, method, source_session_id, total, section_totals)
            values (s.submission_id, 'pending_review', 'single_valuation', s.id, p_total,
                    p_section_totals)
            returning id into v_result;
          else
            update public.submission_results
              set status = 'pending_review', method = 'single_valuation', source_session_id = s.id,
                  total = p_total, section_totals = p_section_totals, version = version + 1,
                  withheld_reason = null, reviewed_by = null
              where id = v_result;
          end if;

          -- Copy the valuation. On a resubmission (after reopen) the result follows the new
          -- valuation and every change, including superseded corrections, enters the history.
          for m in select * from public.question_marks where session_id = s.id loop
            select * into r from public.result_question_marks
              where result_id = v_result and exam_question_id = m.exam_question_id;
            if r.id is null then
              insert into public.result_question_marks
                (result_id, exam_question_id, awarded_marks, not_attempted, source,
                 source_question_mark_id, updated_by)
              values (v_result, m.exam_question_id, m.awarded_marks, m.not_attempted, 'manual',
                      m.id, s.teacher_id);
            elsif r.awarded_marks is distinct from m.awarded_marks
                  or r.not_attempted is distinct from m.not_attempted
                  or r.source <> 'manual' then
              update public.result_question_marks
                set awarded_marks = m.awarded_marks, not_attempted = m.not_attempted,
                    source = 'manual', source_question_mark_id = m.id, correction_reason = null,
                    updated_by = s.teacher_id
                where id = r.id;
              insert into public.question_mark_history
                (result_question_mark_id, exam_question_id, old_awarded, new_awarded,
                 old_not_attempted, new_not_attempted, source, reason, changed_by)
              values (r.id, m.exam_question_id, r.awarded_marks, m.awarded_marks,
                      r.not_attempted, m.not_attempted, 'manual', 'valuation resubmitted',
                      s.teacher_id);
            end if;
          end loop;
          -- Questions no longer marked in the valuation are cleared in the result.
          for r in select rq.* from public.result_question_marks rq
                   where rq.result_id = v_result
                     and not exists (select 1 from public.question_marks qm
                                     where qm.session_id = s.id
                                       and qm.exam_question_id = rq.exam_question_id)
                     and (rq.awarded_marks is not null or rq.not_attempted) loop
            update public.result_question_marks
              set awarded_marks = null, not_attempted = false, source = 'manual',
                  source_question_mark_id = null, correction_reason = null,
                  updated_by = s.teacher_id
              where id = r.id;
            insert into public.question_mark_history
              (result_question_mark_id, exam_question_id, old_awarded, new_awarded,
               old_not_attempted, new_not_attempted, source, reason, changed_by)
            values (r.id, r.exam_question_id, r.awarded_marks, null, r.not_attempted, false,
                    'manual', 'valuation resubmitted', s.teacher_id);
          end loop;
          return v_result;
        end;
        $$
        """
    )
    op.execute(
        """
        create function app.reopen_session(p_session uuid, p_reason text) returns void
        language plpgsql security definer set search_path = '' as $$
        declare
          s record;
        begin
          if not app.is_admin() then
            raise exception 'only administrators can reopen an evaluation'
              using errcode = 'insufficient_privilege';
          end if;
          if p_reason is null or char_length(btrim(p_reason)) = 0 then
            raise exception 'a reason is required' using errcode = 'check_violation';
          end if;
          select * into s from public.evaluation_sessions where id = p_session for update;
          if not found then
            raise exception 'session not found' using errcode = 'no_data_found';
          end if;
          if s.status <> 'submitted' then
            raise exception 'only a submitted evaluation can be reopened'
              using errcode = 'check_violation';
          end if;
          if exists (select 1 from public.submission_results
                     where submission_id = s.submission_id and status = 'approved') then
            raise exception 'the result of this script is approved; reopen the result first'
              using errcode = 'check_violation';
          end if;
          if exists (select 1 from public.paper_assignments
                     where id = s.assignment_id and status = 'revoked') then
            raise exception 'the assignment of this evaluation was withdrawn'
              using errcode = 'check_violation';
          end if;
          update public.evaluation_sessions
            set status = 'reopened', reopened_at = now(), reopen_reason = btrim(p_reason),
                version = version + 1
            where id = s.id;
          update public.paper_assignments set status = 'in_progress' where id = s.assignment_id;
          update public.submissions set status = 'in_evaluation' where id = s.submission_id;
          update public.bundles b set status = 'in_progress'
            from public.paper_assignments a
            where a.id = s.assignment_id and b.id = a.bundle_id and b.status = 'completed';
        end;
        $$
        """
    )

    for fn in (
        "app.check_result()",
        "app.check_result_mark()",
        "app.submit_session(uuid, numeric, jsonb)",
        "app.reopen_session(uuid, text)",
    ):
        op.execute(f"revoke all on function {fn} from public")
    op.execute(
        "grant execute on function app.submit_session(uuid, numeric, jsonb) to authenticated"
    )
    op.execute("grant execute on function app.reopen_session(uuid, text) to authenticated")

    # ----------------------------------------------------------------------- RLS
    # V1: results are administrator-only (docs/02 §6). Teachers see their assignment status.
    for table in ("submission_results", "result_question_marks", "discrepancies"):
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
    for table in ("submission_results", "result_question_marks"):
        op.execute(
            f"create policy {table}_admin on public.{table} for all to authenticated "
            "using (app.is_admin()) with check (app.is_admin())"
        )
        op.execute(f"grant select, insert, update on public.{table} to authenticated")
    op.execute(
        "create policy discrepancies_admin_read on public.discrepancies for select "
        "to authenticated using (app.is_admin())"
    )
    op.execute("grant select on public.discrepancies to authenticated")


def downgrade() -> None:
    for fn in (
        "app.reopen_session(uuid, text)",
        "app.submit_session(uuid, numeric, jsonb)",
    ):
        op.execute(f"drop function if exists {fn}")
    op.execute("drop table if exists public.discrepancies")
    # Result history cannot outlive the result tables (append-only trigger lifted for this).
    op.execute(
        "alter table public.question_mark_history disable trigger question_mark_history_append_only"
    )
    op.execute("delete from public.question_mark_history where result_question_mark_id is not null")
    op.execute(
        "alter table public.question_mark_history enable trigger question_mark_history_append_only"
    )
    op.execute(
        "alter table public.question_mark_history "
        "drop constraint if exists question_mark_history_result_mark_fkey"
    )
    op.execute(
        "alter table public.question_mark_history "
        "drop constraint question_mark_history_correction_reason"
    )
    op.execute(
        "alter table public.question_mark_history add constraint "
        "question_mark_history_correction_reason "
        "check (source <> 'admin_correction' or char_length(btrim(reason)) > 0)"
    )
    op.execute("drop table if exists public.result_question_marks")
    op.execute("drop table if exists public.submission_results")
    for fn in ("app.check_result_mark()", "app.check_result()"):
        op.execute(f"drop function if exists {fn}")
