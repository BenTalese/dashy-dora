"""20270102_recipe_ingredient_nutrition_ignored

An ingredient can be left out of a recipe's nutrition (orange rind, a bay
leaf). ``RecipeIngredient`` gains ``nutrition_ignored``; every existing row
starts counted, as before.

Revision ID: b7e2d5a9c4f1
Revises: a4d9c2e7f1b3
Create Date: 2027-01-02 00:00:00.000000
"""
import sqlalchemy as sa
from alembic import op


revision = 'b7e2d5a9c4f1'
down_revision = 'a4d9c2e7f1b3'
branch_labels = None
depends_on = None


def upgrade():
    # A literal default: `sa.false()` makes batch mode rebuild the table on
    # SQLite, which doubles the prefix on its CHECK constraint's name.
    with op.batch_alter_table('RecipeIngredient') as batch:
        batch.add_column(sa.Column(
            'nutrition_ignored', sa.Boolean(), nullable=False, server_default='0',
        ))


def downgrade():
    with op.batch_alter_table('RecipeIngredient') as batch:
        batch.drop_column('nutrition_ignored')
