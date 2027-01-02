"""20270102_ingredient_order_and_indexes

``RecipeIngredient`` gains ``sequence``: the order was only ever the order rows
happened to come back in, which Postgres doesn't promise. Existing rows keep
the order they were inserted in.

``MealPlanReconcileReceipt`` gains ``drained_servings``: how many portions the
automatic drain really took, so undoing it can't hand back more.

Two foreign keys also get the covering index every other one has.

Revision ID: c4a8f2d6b1e3
Revises: b7e2d5a9c4f1
Create Date: 2027-01-02 12:00:00.000000
"""
import sqlalchemy as sa
from alembic import op


revision = 'c4a8f2d6b1e3'
down_revision = 'b7e2d5a9c4f1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('RecipeIngredient') as batch:
        batch.add_column(sa.Column('sequence', sa.Integer(), nullable=False, server_default='0'))
    # The physical row position is the only record of the order so far.
    position = 'rowid' if op.get_bind().dialect.name == 'sqlite' else 'ctid'
    op.execute(
        'UPDATE "RecipeIngredient" SET sequence = ('
        'SELECT COUNT(*) FROM "RecipeIngredient" AS earlier '
        'WHERE earlier.recipe_id = "RecipeIngredient".recipe_id '
        f'AND earlier.{position} < "RecipeIngredient".{position})'
    )
    with op.batch_alter_table('MealPlanReconcileReceipt') as batch:
        batch.add_column(sa.Column('drained_servings', sa.Integer(), nullable=True))
    op.create_index('ix_StockItem_nutrition_food_id', 'StockItem', ['nutrition_food_id'])
    op.create_index('ix_ShoppingListLine_planned_store_id', 'ShoppingListLine', ['planned_store_id'])


def downgrade():
    op.drop_index('ix_ShoppingListLine_planned_store_id', table_name='ShoppingListLine')
    op.drop_index('ix_StockItem_nutrition_food_id', table_name='StockItem')
    with op.batch_alter_table('MealPlanReconcileReceipt') as batch:
        batch.drop_column('drained_servings')
    with op.batch_alter_table('RecipeIngredient') as batch:
        batch.drop_column('sequence')
