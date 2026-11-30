"""Exams, sections, questions and versioned marking schemes.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29

docs/02-database-schema.md §4.2-4.5. Additions recorded in ADR 0002: `exams.duration_minutes`
and `exams.class_name`.

Database-level guarantees (the API checks the same rules first, with friendly messages):
* A sub-question belongs to the same exam and section as its parent, nesting depth <= 3, and
  sub-question maxima add up exactly to the parent (deferred constraint trigger, checked at
  commit so a whole tree can be replaced in one transaction).
* Sections and questions can only change while the exam is in `draft`.
* An archived exam is read-only.
* At most one active marking-scheme version per question.

RLS: forced on every table; admins have full access. Teachers get read access to the exams
they are assigned in migration 0005 (assignments do not exist yet).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("exams", "exam_sections", "exam_questions", "marking_schemes")


def upgrade() -> None:
    # ------------------------------------------------------------------- exams
    op.execute(
        """
        create table public.exams (
          id uuid primary key default gen_random_uuid(),
          code text not null unique check (char_length(btrim(code)) between 1 and 50),
          title text not null check (char_length(btrim(title)) between 1 and 200),
          course_code text not null check (char_length(btrim(course_code)) between 1 and 30),
          course_name text not null check (char_length(btrim(course_name)) between 1 and 200),
          academic_year text not null check (academic_year ~ '^[0-9]{4}-[0-9]{2}$'),
          semester text check (char_length(semester) <= 30),
          class_name text check (char_length(class_name) <= 100),
          exam_date date,
          duration_minutes int check (duration_minutes between 1 and 1440),
          total_max_marks numeric(6,2) not null check (total_max_marks > 0),
          pass_marks numeric(6,2) check (pass_marks >= 0 and pass_marks <= total_max_marks),
          marks_step numeric(4,2) not null default 0.5 check (marks_step > 0),
          valuation_mode public.valuation_mode not null default 'single',
          discrepancy_threshold numeric(6,2) check (discrepancy_threshold > 0),
          discrepancy_threshold_pct numeric(5,2)
            check (discrepancy_threshold_pct > 0 and discrepancy_threshold_pct <= 100),
          moderator_sees_prior_valuations boolean not null default true,
          ai_enabled boolean not null default false,
          teacher_can_trigger_ai boolean not null default false,
          status public.exam_status not null default 'draft',
          instructions text check (char_length(instructions) <= 10000),
          created_by uuid references public.profiles (id),
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now()
        )
        """
    )
    op.execute("create index exams_status_idx on public.exams (status)")
    op.execute("create index exams_year_course_idx on public.exams (academic_year, course_code)")
    op.execute(
        "create trigger exams_set_updated_at before update on public.exams "
        "for each row execute function app.set_updated_at()"
    )
    op.execute(
        """
        create function app.exam_archived_read_only() returns trigger
        language plpgsql set search_path = '' as $$
        begin
          if tg_op = 'DELETE' then
            if old.status <> 'draft' then
              raise exception 'only draft exams can be deleted'
                using errcode = 'check_violation';
            end if;
            return old;
          end if;
          if old.status = 'archived' then
            raise exception 'archived exams are read-only' using errcode = 'check_violation';
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger exams_archived_read_only before update or delete on public.exams "
        "for each row execute function app.exam_archived_read_only()"
    )

    # ---------------------------------------------------------------- sections
    op.execute(
        """
        create table public.exam_sections (
          id uuid primary key default gen_random_uuid(),
          exam_id uuid not null references public.exams (id),
          label text not null check (char_length(btrim(label)) between 1 and 20),
          title text check (char_length(title) <= 200),
          display_order int not null check (display_order >= 0),
          required_answers int check (required_answers > 0),
          choice_rule public.choice_rule not null default 'best_n',
          max_marks numeric(6,2) not null check (max_marks > 0),
          constraint exam_sections_label_key unique (exam_id, label)
            deferrable initially deferred,
          constraint exam_sections_order_key unique (exam_id, display_order)
            deferrable initially deferred
        )
        """
    )

    # --------------------------------------------------------------- questions
    op.execute(
        """
        create table public.exam_questions (
          id uuid primary key default gen_random_uuid(),
          exam_id uuid not null references public.exams (id),
          section_id uuid not null references public.exam_sections (id),
          parent_id uuid references public.exam_questions (id),
          number text not null check (char_length(btrim(number)) between 1 and 20),
          display_order int not null check (display_order >= 0),
          question_text text check (char_length(question_text) <= 5000),
          max_marks numeric(6,2) not null check (max_marks > 0),
          is_optional boolean not null default false,
          constraint exam_questions_number_key unique (exam_id, number)
            deferrable initially deferred,
          constraint exam_questions_not_own_parent check (parent_id is null or parent_id <> id)
        )
        """
    )
    op.execute(
        "create index exam_questions_section_order_idx "
        "on public.exam_questions (section_id, display_order)"
    )
    op.execute("create index exam_questions_parent_idx on public.exam_questions (parent_id)")

    # Section must belong to the same exam as the question.
    op.execute(
        """
        create function app.check_question_tree() returns trigger
        language plpgsql set search_path = '' as $$
        declare
          q record;
          depth int;
          cursor_id uuid;
          child_sum numeric;
          parents uuid[];
        begin
          -- Collect the rows whose consistency may have changed.
          if tg_op in ('INSERT', 'UPDATE') then
            select * into q from public.exam_questions where id = new.id;
            if found then
              if not exists (select 1 from public.exam_sections s
                             where s.id = q.section_id and s.exam_id = q.exam_id) then
                raise exception 'question % is not in a section of its exam', q.number
                  using errcode = 'check_violation';
              end if;
              if q.parent_id is not null then
                if not exists (select 1 from public.exam_questions p
                               where p.id = q.parent_id and p.exam_id = q.exam_id
                                 and p.section_id = q.section_id) then
                  raise exception 'sub-question % must share its parent''s exam and section',
                    q.number using errcode = 'check_violation';
                end if;
              end if;
              -- Depth (and cycles) by walking up the parent chain.
              depth := 1;
              cursor_id := q.parent_id;
              while cursor_id is not null loop
                depth := depth + 1;
                if depth > 3 then
                  raise exception 'question % is nested more than 3 levels', q.number
                    using errcode = 'check_violation';
                end if;
                select parent_id into cursor_id from public.exam_questions where id = cursor_id;
              end loop;
              parents := array[q.id, q.parent_id];
            end if;
          end if;
          if tg_op in ('UPDATE', 'DELETE') then
            parents := coalesce(parents, '{}') || old.parent_id;
          end if;

          -- Every affected question that has children must equal the sum of its children.
          for q in
            select p.id, p.number, p.max_marks from public.exam_questions p
            where p.id = any(parents)
              and exists (select 1 from public.exam_questions c where c.parent_id = p.id)
          loop
            select sum(c.max_marks) into child_sum from public.exam_questions c
            where c.parent_id = q.id;
            if child_sum <> q.max_marks then
              raise exception 'sub-questions of % add up to %, expected %',
                q.number, child_sum, q.max_marks using errcode = 'check_violation';
            end if;
          end loop;
          return null;
        end;
        $$
        """
    )
    op.execute(
        "create constraint trigger exam_questions_tree after insert or update or delete "
        "on public.exam_questions deferrable initially deferred "
        "for each row execute function app.check_question_tree()"
    )

    # Structure edits only while the exam is a draft.
    op.execute(
        """
        create function app.structure_requires_draft() returns trigger
        language plpgsql set search_path = '' as $$
        declare
          v_exam uuid := case when tg_op = 'DELETE' then old.exam_id else new.exam_id end;
          v_status public.exam_status;
        begin
          select status into v_status from public.exams where id = v_exam;
          if v_status is distinct from 'draft' then
            raise exception 'exam structure can only be changed while the exam is a draft'
              using errcode = 'check_violation';
          end if;
          if tg_op = 'UPDATE' and new.exam_id <> old.exam_id then
            raise exception 'cannot move structure between exams' using errcode = 'check_violation';
          end if;
          return case when tg_op = 'DELETE' then old else new end;
        end;
        $$
        """
    )
    for table in ("exam_sections", "exam_questions"):
        op.execute(
            f"create trigger {table}_requires_draft before insert or update or delete "
            f"on public.{table} for each row execute function app.structure_requires_draft()"
        )

    # --------------------------------------------------------- marking schemes
    op.execute(
        """
        create table public.marking_schemes (
          id uuid primary key default gen_random_uuid(),
          exam_question_id uuid not null references public.exam_questions (id),
          version int not null check (version >= 1),
          model_answer text check (char_length(model_answer) <= 20000),
          rubric jsonb not null default '[]'::jsonb check (jsonb_typeof(rubric) = 'array'),
          alternative_methods jsonb not null default '[]'::jsonb
            check (jsonb_typeof(alternative_methods) = 'array'),
          evaluator_notes text check (char_length(evaluator_notes) <= 5000),
          document_path text check (char_length(document_path) <= 500),
          is_active boolean not null default true,
          created_by uuid references public.profiles (id),
          created_at timestamptz not null default now(),
          constraint marking_schemes_version_key unique (exam_question_id, version)
        )
        """
    )
    op.execute(
        "create unique index marking_schemes_one_active on public.marking_schemes "
        "(exam_question_id) where is_active"
    )
    # Versions are history: content never changes; only `is_active` may flip.
    op.execute(
        """
        create function app.marking_scheme_immutable() returns trigger
        language plpgsql set search_path = '' as $$
        begin
          if (new.exam_question_id, new.version, new.model_answer, new.rubric,
              new.alternative_methods, new.evaluator_notes, new.document_path,
              new.created_by, new.created_at)
             is distinct from
             (old.exam_question_id, old.version, old.model_answer, old.rubric,
              old.alternative_methods, old.evaluator_notes, old.document_path,
              old.created_by, old.created_at) then
            raise exception 'marking scheme versions are immutable; create a new version'
              using errcode = 'check_violation';
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger marking_schemes_immutable before update on public.marking_schemes "
        "for each row execute function app.marking_scheme_immutable()"
    )

    # Scheme versions disappear only with their question, while the exam is a draft.
    op.execute(
        """
        create function app.marking_scheme_delete_requires_draft() returns trigger
        language plpgsql set search_path = '' as $$
        begin
          if exists (select 1 from public.exam_questions q join public.exams e on e.id = q.exam_id
                     where q.id = old.exam_question_id and e.status <> 'draft') then
            raise exception 'marking schemes can only be removed while the exam is a draft'
              using errcode = 'check_violation';
          end if;
          return old;
        end;
        $$
        """
    )
    op.execute(
        "create trigger marking_schemes_delete_requires_draft before delete "
        "on public.marking_schemes for each row "
        "execute function app.marking_scheme_delete_requires_draft()"
    )

    # ------------------------------------------------------------- grants + RLS
    for fn in (
        "app.marking_scheme_delete_requires_draft()",
        "app.exam_archived_read_only()",
        "app.check_question_tree()",
        "app.structure_requires_draft()",
        "app.marking_scheme_immutable()",
    ):
        op.execute(f"revoke all on function {fn} from public")

    for table in TABLES:
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
        op.execute(
            f"create policy {table}_admin on public.{table} for all to authenticated "
            "using (app.is_admin()) with check (app.is_admin())"
        )
    op.execute("grant select, insert, update, delete on public.exams to authenticated")
    op.execute("grant select, insert, update, delete on public.exam_sections to authenticated")
    op.execute("grant select, insert, update, delete on public.exam_questions to authenticated")
    op.execute("grant select, insert, update, delete on public.marking_schemes to authenticated")


def downgrade() -> None:
    op.execute("drop table if exists public.marking_schemes")
    op.execute("drop table if exists public.exam_questions")
    op.execute("drop table if exists public.exam_sections")
    op.execute("drop table if exists public.exams")
    for fn in (
        "app.marking_scheme_delete_requires_draft()",
        "app.marking_scheme_immutable()",
        "app.structure_requires_draft()",
        "app.check_question_tree()",
        "app.exam_archived_read_only()",
    ):
        op.execute(f"drop function if exists {fn}")
