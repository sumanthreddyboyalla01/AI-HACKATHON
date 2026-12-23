"""Allow checkout to lock catalog rows without granting catalog writes."""

from alembic import op

revision = "f6c2d4e8a109"
down_revision = "e5b1c3d7f905"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION public.lock_checkout_restaurant(target text)
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $body$
        BEGIN
            PERFORM id FROM public.restaurants WHERE id = target FOR SHARE;
        END;
        $body$
    """)
    op.execute(
        "REVOKE ALL ON FUNCTION public.lock_checkout_restaurant(text) FROM PUBLIC"
    )
    op.execute("""
        CREATE FUNCTION public.lock_checkout_dishes(targets text[])
        RETURNS void LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $body$
        BEGIN
            PERFORM id FROM public.dishes WHERE id = ANY(targets) ORDER BY id FOR SHARE;
        END;
        $body$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.lock_checkout_dishes(text[]) FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION public.lock_checkout_dishes(text[])")
    op.execute("DROP FUNCTION public.lock_checkout_restaurant(text)")
