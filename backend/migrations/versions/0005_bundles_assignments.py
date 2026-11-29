"""Bundles, bundle membership, paper assignments and teacher read access.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29

docs/02-database-schema.md §4.8, §4.9 and §5. Addition recorded in ADR 0004:
`bundle_submissions` (a bundle has scripts before it has a teacher).

Guarantees:
* One live (non-revoked) assignment per script per valuation (partial unique index).
* A teacher never holds two live assignments for the same script (first and second valuers
  must differ), and an assignment can only go to an active teacher (trigger).
* A script belongs to at most one bundle per valuation type.

Teacher access (RLS), only through a live assignment:
* bundles, paper_assignments: own rows;
* submissions, submission_pages: scripts assigned to them;
* exams, exam_sections, exam_questions: exams they have an assignment in;
* marking_schemes: active versions for those exams.
Everything else stays admin-only.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create table public.bundles (
          id uuid primary key default gen_random_uuid(),
          exam_id uuid not null references public.exams (id),
          name text not null check (char_length(btrim(name)) between 1 and 100),
          teacher_id uuid references public.profiles (id),
          status public.bundle_status not null default 'open',
          due_at timestamptz,
          created_by uuid references public.profiles (id),
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now(),
          constraint bundles_name_key unique (exam_id, name),
          constraint bundles_teacher_when_assigned check (status = 'open' or teacher_id is not null)
        )
        """
    )
    op.execute("create index bundles_teacher_status_idx on public.bundles (teacher_id, status)")
    op.execute("create index bundles_exam_idx on public.bundles (exam_id)")
    op.execute(
        "create trigger bundles_set_updated_at before update on public.bundles "
        "for each row execute function app.set_updated_at()"
    )

    op.execute(
        """
        create table public.bundle_submissions (
          bundle_id uuid not null references public.bundles (id) on delete cascade,
          submission_id uuid not null references public.submissions (id),
          valuation_type public.valuation_type not null default 'first',
          added_at timestamptz not null default now(),
          primary key (bundle_id, submission_id),
          constraint bundle_submissions_one_bundle unique (submission_id, valuation_type)
        )
        """
    )

    op.execute(
        """
        create table public.paper_assignments (
          id uuid primary key default gen_random_uuid(),
          submission_id uuid not null references public.submissions (id),
          bundle_id uuid not null references public.bundles (id),
          teacher_id uuid not null references public.profiles (id),
          valuation_type public.valuation_type not null default 'first',
          valuation_round smallint not null default 1 check (valuation_round >= 1),
          status public.assignment_status not null default 'assigned',
          assigned_by uuid references public.profiles (id),
          assigned_at timestamptz not null default now(),
          revoked_at timestamptz,
          revoke_reason text check (char_length(revoke_reason) <= 500),
          constraint paper_assignments_revoked_consistent check (
            (status = 'revoked') = (revoked_at is not null)
          )
        )
        """
    )
    op.execute(
        "create unique index paper_assignments_one_live on public.paper_assignments "
        "(submission_id, valuation_type, valuation_round) where status <> 'revoked'"
    )
    op.execute(
        "create index paper_assignments_teacher_status_idx "
        "on public.paper_assignments (teacher_id, status)"
    )
    op.execute("create index paper_assignments_bundle_idx on public.paper_assignments (bundle_id)")
    op.execute(
        "create index paper_assignments_submission_idx on public.paper_assignments (submission_id)"
    )
    op.execute(
        """
        create function app.check_assignment() returns trigger
        language plpgsql security definer set search_path = '' as $$
        begin
          if new.status <> 'revoked' then
            if not exists (select 1 from public.profiles p
                           where p.id = new.teacher_id and p.role = 'teacher' and p.is_active) then
              raise exception 'scripts can only be assigned to active teachers'
                using errcode = 'check_violation';
            end if;
            if exists (select 1 from public.paper_assignments a
                       where a.submission_id = new.submission_id
                         and a.teacher_id = new.teacher_id
                         and a.status <> 'revoked' and a.id <> new.id) then
              raise exception 'this teacher already holds a valuation of this script'
                using errcode = 'unique_violation';
            end if;
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger paper_assignments_check before insert or update "
        "on public.paper_assignments for each row execute function app.check_assignment()"
    )

    # --------------------------------------------------------------- RLS helpers
    op.execute(
        """
        create function app.teacher_can_access_submission(sub uuid) returns boolean
        language sql stable security definer set search_path = '' as $$
          select exists (
            select 1 from public.paper_assignments a
            join public.profiles p on p.id = a.teacher_id and p.is_active
            where a.submission_id = sub and a.teacher_id = auth.uid() and a.status <> 'revoked'
          )
        $$
        """
    )
    op.execute(
        """
        create function app.teacher_assigned_to_exam(exam uuid) returns boolean
        language sql stable security definer set search_path = '' as $$
          select exists (
            select 1 from public.paper_assignments a
            join public.submissions s on s.id = a.submission_id
            join public.profiles p on p.id = a.teacher_id and p.is_active
            where s.exam_id = exam and a.teacher_id = auth.uid() and a.status <> 'revoked'
          )
        $$
        """
    )

    for fn in (
        "app.check_assignment()",
        "app.teacher_can_access_submission(uuid)",
        "app.teacher_assigned_to_exam(uuid)",
    ):
        op.execute(f"revoke all on function {fn} from public")
    op.execute("grant execute on function app.teacher_can_access_submission(uuid) to authenticated")
    op.execute("grant execute on function app.teacher_assigned_to_exam(uuid) to authenticated")

    for table in ("bundles", "bundle_submissions", "paper_assignments"):
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")
        op.execute(
            f"create policy {table}_admin on public.{table} for all to authenticated "
            "using (app.is_admin()) with check (app.is_admin())"
        )
    op.execute("grant select, insert, update, delete on public.bundles to authenticated")
    op.execute("grant select, insert, delete on public.bundle_submissions to authenticated")
    op.execute("grant select, insert, update on public.paper_assignments to authenticated")

    # ------------------------------------------------------- teacher read policies
    teacher_policies = {
        "bundles": "teacher_id = auth.uid() and app.current_user_role() = 'teacher'",
        "bundle_submissions": (
            "exists (select 1 from public.bundles b where b.id = bundle_id "
            "and b.teacher_id = auth.uid()) and app.current_user_role() = 'teacher'"
        ),
        "paper_assignments": "teacher_id = auth.uid() and app.current_user_role() = 'teacher'",
        "submissions": "app.teacher_can_access_submission(id)",
        "submission_pages": "app.teacher_can_access_submission(submission_id)",
        "exams": "app.teacher_assigned_to_exam(id)",
        "exam_sections": "app.teacher_assigned_to_exam(exam_id)",
        "exam_questions": "app.teacher_assigned_to_exam(exam_id)",
        "marking_schemes": (
            "is_active and exists (select 1 from public.exam_questions q "
            "where q.id = exam_question_id and app.teacher_assigned_to_exam(q.exam_id))"
        ),
    }
    for table, condition in teacher_policies.items():
        op.execute(
            f"create policy {table}_teacher_read on public.{table} for select to authenticated "
            f"using ({condition})"
        )


def downgrade() -> None:
    for table in (
        "bundles",
        "bundle_submissions",
        "paper_assignments",
        "submissions",
        "submission_pages",
        "exams",
        "exam_sections",
        "exam_questions",
        "marking_schemes",
    ):
        op.execute(f"drop policy if exists {table}_teacher_read on public.{table}")
    op.execute("drop table if exists public.paper_assignments")
    op.execute("drop table if exists public.bundle_submissions")
    op.execute("drop table if exists public.bundles")
    op.execute("drop function if exists app.teacher_assigned_to_exam(uuid)")
    op.execute("drop function if exists app.teacher_can_access_submission(uuid)")
    op.execute("drop function if exists app.check_assignment()")
