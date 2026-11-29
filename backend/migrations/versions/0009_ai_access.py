"""AI suggestion access rules.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29

Decisions: ADR 0008. (docs/02's plan listed Google integrations as 0009; they move to 0010.)

* Teachers read the suggestions of scripts they hold a live assignment for, and may record a
  decision on a pending, completed suggestion (column-level grant: decision fields only).
* A mark with an AI source must link to a completed suggestion for the same script and
  question (trigger), so "AI accepted" can never be claimed for an unrelated suggestion.
* `app.enqueue_job()` lets teachers request AI suggestions only when the exam allows it and
  they hold the script.
* Nothing here lets AI output become a mark: marks are written only by teacher requests.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENQUEUE = """
create or replace function app.enqueue_job(p_type text, p_payload jsonb, p_dedupe text,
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
      elsif p_type = 'ai_evaluate_submission' and app.teacher_can_access_submission(v_sub)
            and exists (select 1 from public.submissions s join public.exams e on e.id = s.exam_id
                        where s.id = v_sub and e.ai_enabled and e.teacher_can_trigger_ai) then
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


def upgrade() -> None:
    op.execute(ENQUEUE)

    op.execute(
        "create policy ai_evaluations_teacher_read on public.ai_evaluations for select "
        "to authenticated using (app.current_user_role() = 'teacher' "
        "and app.teacher_can_access_submission(submission_id))"
    )
    op.execute(
        "create policy ai_evaluations_teacher_decide on public.ai_evaluations for update "
        "to authenticated using (app.current_user_role() = 'teacher' "
        "and app.teacher_can_access_submission(submission_id) "
        "and status = 'completed' and decision = 'pending') "
        "with check (decided_by = auth.uid())"
    )
    op.execute(
        "grant update (decision, decided_by, decided_at) on public.ai_evaluations to authenticated"
    )
    op.execute(
        "create policy jobs_teacher_own_ai on public.jobs for select to authenticated "
        "using (app.current_user_role() = 'teacher' and created_by = auth.uid() "
        "and type = 'ai_evaluate_submission')"
    )

    op.execute(
        """
        create function app.check_ai_mark_link() returns trigger
        language plpgsql security definer set search_path = '' as $$
        begin
          if new.ai_evaluation_id is not null and not exists (
               select 1 from public.ai_evaluations ai
               join public.evaluation_sessions s on s.submission_id = ai.submission_id
               where ai.id = new.ai_evaluation_id and s.id = new.session_id
                 and ai.exam_question_id = new.exam_question_id and ai.status = 'completed') then
            raise exception 'the AI suggestion does not belong to this script and question'
              using errcode = 'check_violation';
          end if;
          if new.source in ('ai_accepted', 'ai_modified') and new.ai_evaluation_id is null then
            raise exception 'an AI-sourced mark needs its suggestion'
              using errcode = 'check_violation';
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute("revoke all on function app.check_ai_mark_link() from public")
    op.execute(
        "create trigger question_marks_ai_link before insert or update on public.question_marks "
        "for each row execute function app.check_ai_mark_link()"
    )


def downgrade() -> None:
    op.execute("drop trigger if exists question_marks_ai_link on public.question_marks")
    op.execute("drop function if exists app.check_ai_mark_link()")
    op.execute("drop policy if exists jobs_teacher_own_ai on public.jobs")
    op.execute(
        "revoke update (decision, decided_by, decided_at) on public.ai_evaluations "
        "from authenticated"
    )
    op.execute("drop policy if exists ai_evaluations_teacher_decide on public.ai_evaluations")
    op.execute("drop policy if exists ai_evaluations_teacher_read on public.ai_evaluations")
    # Restore the 0008 rules (teachers may only queue their own evaluated-PDF renders).
    op.execute(
        ENQUEUE.replace(
            """      elsif p_type = 'ai_evaluate_submission' and app.teacher_can_access_submission(v_sub)
            and exists (select 1 from public.submissions s join public.exams e on e.id = s.exam_id
                        where s.id = v_sub and e.ai_enabled and e.teacher_can_trigger_ai) then
        null;
""",
            "",
        )
    )
