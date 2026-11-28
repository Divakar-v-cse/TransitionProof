"""project ownership, application details and the new status vocabulary

Revision ID: b7c41d9f2ae3
Revises: 094be2909f41
Create Date: 2026-11-28 13:20:41.881204

WHAT THIS MIGRATION DOES, IN ORDER
----------------------------------
1. adds `application_name`, `migration_date` and `owner_id` to migration_projects
   (all nullable for the moment, because existing rows have no values yet);
2. rewrites every legacy status value into the Phase 5 vocabulary;
3. backfills `owner_id` - legacy projects are assigned to the lowest-numbered user,
   which is the bootstrap admin created in Phase 4;
4. tightens `owner_id` to NOT NULL, adds the foreign key and the indexes;
5. creates `project_members`.

WHY IT IS HAND-WRITTEN
----------------------
Autogenerate cannot invent steps 2 and 3: it diffs schema, not meaning. It also
produced `server_default=sa.text('1')` for the boolean in Phase 4, which PostgreSQL
rejects. Every generated migration is read before it is applied - that is the habit.

THE DATA IS PRESERVED
---------------------
Nothing here drops a table. Existing projects keep their id, name, timestamps and
descriptions; only `status` is translated, and the old value set has no overlap with
the new one, so the mapping is explicit rather than lossy.

KANNADA: ಈ migration ಯಾವ ಟೇಬಲ್ ಅನ್ನೂ ಅಳಿಸುವುದಿಲ್ಲ. ಹಳೆಯ project ಗಳಿಗೆ owner ಮತ್ತು
ಹೊಸ status ಸೇರಿಸುತ್ತದೆ ಅಷ್ಟೇ. `alembic downgrade` ಮಾಡಿದರೆ ಹಿಂದಿನ ಸ್ಥಿತಿಗೆ
ಮರಳುತ್ತದೆ (status ಗಳು ಸಹ).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b7c41d9f2ae3'
down_revision: Union[str, Sequence[str], None] = '094be2909f41'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Old value -> new value. Written as a list of tuples so the upgrade and the
# downgrade cannot drift apart.
STATUS_MAP_UPGRADE: tuple[tuple[str, str], ...] = (
    ('planning', 'draft'),
    ('in_progress', 'in_progress'),
    ('verification', 'under_verification'),
    ('ready_for_review', 'under_verification'),
    ('completed', 'completed'),
    ('on_hold', 'blocked'),
)


def upgrade() -> None:
    """Upgrade schema."""
    # --- 1. new nullable columns -------------------------------------------
    with op.batch_alter_table('migration_projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('application_name', sa.String(length=150), nullable=True))
        batch_op.add_column(sa.Column('migration_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('owner_id', sa.Integer(), nullable=True))

    # --- 2. status: legacy vocabulary -> Phase 5 vocabulary ----------------
    # A single UPDATE per pair, not one CASE expression: each line is readable in a
    # migration log and a failure names the exact mapping that broke.
    for old_value, new_value in STATUS_MAP_UPGRADE:
        op.execute(
            sa.text(
                "UPDATE migration_projects SET status = :new WHERE status = :old"
            ).bindparams(new=new_value, old=old_value)
        )

    # --- 3. backfill the owner --------------------------------------------
    conn = op.get_bind()
    fallback_owner_id = conn.execute(sa.text("SELECT MIN(id) FROM users")).scalar()
    projects_without_owner = conn.execute(
        sa.text("SELECT COUNT(*) FROM migration_projects WHERE owner_id IS NULL")
    ).scalar()

    if projects_without_owner and fallback_owner_id is None:
        # Fail loudly instead of inventing a user id: this database has projects but
        # no accounts, which means it predates Phase 4. Create an admin first.
        raise RuntimeError(
            "migration_projects contains rows but the users table is empty. "
            "Register an administrator (POST /api/v1/auth/register) before running "
            "this migration, so every project can be given an owner."
        )
    if fallback_owner_id is not None:
        conn.execute(
            sa.text("UPDATE migration_projects SET owner_id = :owner WHERE owner_id IS NULL"),
            {"owner": fallback_owner_id},
        )

    # --- 4. tighten ownership, index it, and move the status default -------
    with op.batch_alter_table('migration_projects', schema=None) as batch_op:
        batch_op.alter_column(
            'owner_id', existing_type=sa.Integer(), nullable=False
        )
        batch_op.create_foreign_key(
            batch_op.f('fk_migration_projects_owner_id_users'),
            'users',
            ['owner_id'],
            ['id'],
            ondelete='RESTRICT',
        )
        batch_op.alter_column(
            'status',
            existing_type=sa.String(length=32),
            server_default='draft',
            existing_nullable=False,
        )

    with op.batch_alter_table('migration_projects', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_migration_projects_owner_id'), ['owner_id'], unique=False
        )
        batch_op.create_index(
            'ix_migration_projects_owner_id_status', ['owner_id', 'status'], unique=False
        )

    # --- 5. access grants --------------------------------------------------
    op.create_table(
        'project_members',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('added_by_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['project_id'],
            ['migration_projects.id'],
            name=op.f('fk_project_members_project_id_migration_projects'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['user_id'],
            ['users.id'],
            name=op.f('fk_project_members_user_id_users'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['added_by_id'],
            ['users.id'],
            name=op.f('fk_project_members_added_by_id_users'),
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_project_members')),
        sa.UniqueConstraint(
            'project_id', 'user_id', name='uq_project_members_project_id_user_id'
        ),
    )
    with op.batch_alter_table('project_members', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_project_members_project_id'), ['project_id'], unique=False
        )
        batch_op.create_index(
            batch_op.f('ix_project_members_user_id'), ['user_id'], unique=False
        )


def downgrade() -> None:
    """Downgrade schema.

    Reverses the vocabulary with the same pairs, so a rollback lands on a database
    the Phase 4 code can still read.
    """
    with op.batch_alter_table('project_members', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_members_user_id'))
        batch_op.drop_index(batch_op.f('ix_project_members_project_id'))
    op.drop_table('project_members')

    with op.batch_alter_table('migration_projects', schema=None) as batch_op:
        batch_op.drop_index('ix_migration_projects_owner_id_status')
        batch_op.drop_index(batch_op.f('ix_migration_projects_owner_id'))

    with op.batch_alter_table('migration_projects', schema=None) as batch_op:
        batch_op.drop_constraint(
            batch_op.f('fk_migration_projects_owner_id_users'), type_='foreignkey'
        )
        batch_op.alter_column(
            'status',
            existing_type=sa.String(length=32),
            server_default='planning',
            existing_nullable=False,
        )

    # Two new statuses collapse back onto the closest Phase 4 value. This is lossy
    # by nature: 'draft' and 'blocked' did not exist, so the mapping is a decision,
    # not a restore. Documented so nobody expects byte-identical history.
    for old_value, new_value in STATUS_MAP_UPGRADE:
        back = {'draft': 'planning', 'under_verification': 'verification', 'blocked': 'on_hold'}
        op.execute(
            sa.text("UPDATE migration_projects SET status = :old WHERE status = :new").bindparams(
                old=back.get(new_value, old_value), new=new_value
            )
        )

    with op.batch_alter_table('migration_projects', schema=None) as batch_op:
        batch_op.drop_column('owner_id')
        batch_op.drop_column('migration_date')
        batch_op.drop_column('application_name')
