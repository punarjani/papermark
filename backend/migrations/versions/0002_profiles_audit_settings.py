"""Profiles, audit log, application settings, RLS helpers and policies.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29

Implements docs/02-database-schema.md §4.1, §4.14, §4.17 and §5 for Phase 1.

Access model (defense in depth, docs/06 §3):
* Every table has RLS enabled AND forced. Nothing is granted to `anon`.
* The backend runs user-scoped requests as role `authenticated` with the caller's JWT claims
  (`request.jwt.claims`), so these policies apply to the backend's own queries.
* `audit_logs` has no INSERT grant: rows are written only through `app.write_audit()`,
  a SECURITY DEFINER function in the private `app` schema (not exposed by the Data API),
  which takes the actor from the JWT for `authenticated` callers so it cannot be spoofed.
* Teachers may change only their own `full_name` and `phone`; a trigger rejects changes to
  role, activation, email, department or employee code by anyone but an admin.

Requires Supabase's `auth.users`, `auth.uid()` and the `anon`/`authenticated` roles. Test
databases get stand-ins from backend/tests/support/supabase_stubs.sql.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        do $$
        begin
          if to_regclass('auth.users') is null
             or to_regprocedure('auth.uid()') is null
             or not exists (select 1 from pg_roles where rolname = 'authenticated') then
            raise exception 'Supabase auth schema/roles missing. For a plain PostgreSQL test '
                            'database apply backend/tests/support/supabase_stubs.sql first.';
          end if;
        end
        $$
        """
    )

    # ---------------------------------------------------------------- profiles
    op.execute(
        """
        create table public.profiles (
          id uuid primary key references auth.users (id) on delete cascade,
          email text not null check (char_length(email) between 3 and 320),
          full_name text not null check (char_length(btrim(full_name)) between 1 and 200),
          role public.user_role not null default 'teacher',
          employee_code text unique check (char_length(employee_code) <= 50),
          department text check (char_length(department) <= 120),
          phone text check (char_length(phone) <= 30),
          is_active boolean not null default true,
          last_login_at timestamptz,
          created_at timestamptz not null default now(),
          updated_at timestamptz not null default now()
        )
        """
    )
    op.execute("create unique index profiles_email_lower_key on public.profiles (lower(email))")
    op.execute("create index profiles_role_active_idx on public.profiles (role) where is_active")
    op.execute(
        "create trigger profiles_set_updated_at before update on public.profiles "
        "for each row execute function app.set_updated_at()"
    )

    # ------------------------------------------------------------- audit_logs
    op.execute(
        """
        create table public.audit_logs (
          id uuid primary key default gen_random_uuid(),
          occurred_at timestamptz not null default now(),
          actor_id uuid references public.profiles (id),
          actor_role public.user_role,
          action text not null check (char_length(action) between 1 and 100),
          entity_type text not null check (char_length(entity_type) between 1 and 100),
          entity_id uuid,
          exam_id uuid,
          before jsonb,
          after jsonb,
          ip_address inet,
          user_agent text check (char_length(user_agent) <= 500),
          request_id text check (char_length(request_id) <= 100)
        )
        """
    )
    op.execute("create index audit_logs_entity_idx on public.audit_logs (entity_type, entity_id)")
    op.execute(
        "create index audit_logs_actor_idx on public.audit_logs (actor_id, occurred_at desc)"
    )
    op.execute("create index audit_logs_exam_idx on public.audit_logs (exam_id, occurred_at desc)")
    op.execute(
        "create index audit_logs_occurred_brin on public.audit_logs using brin (occurred_at)"
    )
    op.execute(
        "create trigger audit_logs_append_only before update or delete on public.audit_logs "
        "for each row execute function app.forbid_mutation()"
    )
    op.execute(
        "create trigger audit_logs_no_truncate before truncate on public.audit_logs "
        "for each statement execute function app.forbid_mutation()"
    )

    # ----------------------------------------------------------- app_settings
    op.execute(
        """
        create table public.app_settings (
          key text primary key check (key ~ '^[a-z0-9_]+(\\.[a-z0-9_]+)*$'),
          value jsonb not null,
          updated_by uuid references public.profiles (id),
          updated_at timestamptz not null default now()
        )
        """
    )
    op.execute(
        "create trigger app_settings_set_updated_at before update on public.app_settings "
        "for each row execute function app.set_updated_at()"
    )

    # ------------------------------------------------------------ RLS helpers
    # SECURITY DEFINER + empty search_path: they read profiles without recursing into RLS.
    op.execute(
        """
        create function app.current_user_role() returns public.user_role
        language sql stable security definer set search_path = '' as $$
          select p.role from public.profiles p where p.id = auth.uid() and p.is_active
        $$
        """
    )
    op.execute(
        """
        create function app.is_admin() returns boolean
        language sql stable security definer set search_path = '' as $$
          select coalesce(app.current_user_role() = 'admin'::public.user_role, false)
        $$
        """
    )

    # Who is really calling? Inside a SECURITY DEFINER function `current_user` is the owner,
    # so callers are identified by the `role` setting (SET [LOCAL] ROLE, as used by both the
    # backend's user-scoped transactions and Supabase's Data API) and by the login role.
    op.execute(
        """
        create function app.caller_is_untrusted() returns boolean
        language sql stable set search_path = '' as $$
          select coalesce(current_setting('role', true), 'none') in ('anon', 'authenticated')
              or session_user::text in ('anon', 'authenticated', 'authenticator')
        $$
        """
    )

    # Teachers (and any non-admin) may only touch full_name / phone on their own row.
    # Privileged backend connections (not anon/authenticated) are trusted service code.
    op.execute(
        """
        create function app.guard_profile_update() returns trigger
        language plpgsql security definer set search_path = '' as $$
        begin
          if app.caller_is_untrusted() and not app.is_admin() then
            if new.id is distinct from old.id
               or new.email is distinct from old.email
               or new.role is distinct from old.role
               or new.is_active is distinct from old.is_active
               or new.department is distinct from old.department
               or new.employee_code is distinct from old.employee_code
               or new.last_login_at is distinct from old.last_login_at then
              raise exception 'only an administrator may change these profile fields'
                using errcode = 'insufficient_privilege';
            end if;
          end if;
          return new;
        end;
        $$
        """
    )
    op.execute(
        "create trigger profiles_guard_update before update on public.profiles "
        "for each row execute function app.guard_profile_update()"
    )

    # Append-only audit writer. The actor of an `authenticated` caller always comes from the
    # JWT; only privileged service code (background jobs, bootstrap) may pass p_actor.
    op.execute(
        """
        create function app.write_audit(
          p_action text,
          p_entity_type text,
          p_entity_id uuid default null,
          p_exam_id uuid default null,
          p_before jsonb default null,
          p_after jsonb default null,
          p_ip inet default null,
          p_user_agent text default null,
          p_request_id text default null,
          p_actor uuid default null
        ) returns uuid
        language plpgsql security definer set search_path = '' as $$
        declare
          v_actor uuid;
          v_role public.user_role;
          v_id uuid;
        begin
          if app.caller_is_untrusted() then
            v_actor := auth.uid();
            if v_actor is null then
              raise exception 'audit write requires an authenticated user'
                using errcode = 'insufficient_privilege';
            end if;
          else
            v_actor := coalesce(p_actor, auth.uid());
          end if;
          if v_actor is not null then
            select p.role into v_role from public.profiles p where p.id = v_actor;
          end if;
          insert into public.audit_logs (actor_id, actor_role, action, entity_type, entity_id,
                                         exam_id, before, after, ip_address, user_agent,
                                         request_id)
          values (v_actor, v_role, p_action, p_entity_type, p_entity_id, p_exam_id, p_before,
                  p_after, p_ip, left(p_user_agent, 500), left(p_request_id, 100))
          returning id into v_id;
          return v_id;
        end;
        $$
        """
    )

    # ------------------------------------------------------------------- grants
    op.execute("grant usage on schema app to authenticated")
    for fn in (
        "app.caller_is_untrusted()",
        "app.current_user_role()",
        "app.is_admin()",
        "app.guard_profile_update()",
        "app.write_audit(text, text, uuid, uuid, jsonb, jsonb, inet, text, text, uuid)",
    ):
        op.execute(f"revoke all on function {fn} from public")
    op.execute("grant execute on function app.caller_is_untrusted() to authenticated")
    op.execute("grant execute on function app.current_user_role() to authenticated")
    op.execute("grant execute on function app.is_admin() to authenticated")
    op.execute(
        "grant execute on function "
        "app.write_audit(text, text, uuid, uuid, jsonb, jsonb, inet, text, text, uuid) "
        "to authenticated"
    )

    for table in ("profiles", "audit_logs", "app_settings"):
        # Start from nothing: Supabase default privileges may grant TRUNCATE etc.
        op.execute(f"revoke all on table public.{table} from public, anon, authenticated")
        op.execute(f"alter table public.{table} enable row level security")
        op.execute(f"alter table public.{table} force row level security")

    op.execute("grant select on public.profiles to authenticated")
    op.execute(
        "grant insert (id, email, full_name, role, employee_code, department, phone, is_active) "
        "on public.profiles to authenticated"
    )
    op.execute(
        "grant update (full_name, phone, role, employee_code, department, is_active) "
        "on public.profiles to authenticated"
    )
    op.execute("grant select on public.audit_logs to authenticated")
    op.execute("grant select, insert, update on public.app_settings to authenticated")

    # ----------------------------------------------------------------- policies
    op.execute(
        """
        create policy profiles_select on public.profiles for select to authenticated
          using (id = auth.uid() or app.is_admin())
        """
    )
    op.execute(
        """
        create policy profiles_insert on public.profiles for insert to authenticated
          with check (app.is_admin())
        """
    )
    op.execute(
        """
        create policy profiles_update on public.profiles for update to authenticated
          using (id = auth.uid() or app.is_admin())
          with check (id = auth.uid() or app.is_admin())
        """
    )
    op.execute(
        """
        create policy audit_logs_select on public.audit_logs for select to authenticated
          using (app.is_admin())
        """
    )
    op.execute(
        """
        create policy app_settings_admin on public.app_settings for all to authenticated
          using (app.is_admin()) with check (app.is_admin())
        """
    )


def downgrade() -> None:
    op.execute("drop table if exists public.app_settings")
    # audit_logs is append-only; dropping the table is the only way down (test databases).
    op.execute("drop table if exists public.audit_logs")
    op.execute("drop table if exists public.profiles")
    op.execute(
        "drop function if exists "
        "app.write_audit(text, text, uuid, uuid, jsonb, jsonb, inet, text, text, uuid)"
    )
    op.execute("drop function if exists app.guard_profile_update()")
    op.execute("drop function if exists app.is_admin()")
    op.execute("drop function if exists app.current_user_role()")
    op.execute("drop function if exists app.caller_is_untrusted()")
    op.execute("revoke usage on schema app from authenticated")
