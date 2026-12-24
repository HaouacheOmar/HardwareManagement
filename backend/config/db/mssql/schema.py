"""Correctifs du schéma SQL Server pour mssql-django 2.0.0.

SQL Server refuse d'altérer une colonne lorsqu'une contrainte ou un index en
dépend. Lorsqu'une clé primaire change de type (par exemple AutoField vers
BigAutoField), mssql-django altère les colonnes filles des relations, mais ne
supprime pas leur contrainte UNIQUE (cas des OneToOneField). On retire ces
contraintes avant l'altération puis on les recrée.
"""

from django.db.backends.base.schema import _related_non_m2m_objects
from mssql.schema import DatabaseSchemaEditor as MSSQLDatabaseSchemaEditor


class DatabaseSchemaEditor(MSSQLDatabaseSchemaEditor):
    def _alter_field(
        self,
        model,
        old_field,
        new_field,
        old_type,
        new_type,
        old_db_params,
        new_db_params,
        strict=False,
    ):
        related_objects = []
        if old_field.primary_key and new_field.primary_key and old_type != new_type:
            related_objects.extend(_related_non_m2m_objects(old_field, new_field))
        if self._field_became_primary_key(old_field, new_field):
            related_objects.extend(_related_non_m2m_objects(old_field, new_field))

        dropped_uniques = []
        for _old_rel, new_rel in related_objects:
            rel_field = new_rel.field
            if rel_field.unique and not rel_field.primary_key:
                self._delete_unique_constraint_for_columns(
                    new_rel.related_model, [rel_field.column]
                )
                dropped_uniques.append((new_rel.related_model, rel_field))

        super()._alter_field(
            model,
            old_field,
            new_field,
            old_type,
            new_type,
            old_db_params,
            new_db_params,
            strict=strict,
        )

        for related_model, rel_field in dropped_uniques:
            if rel_field.null:
                self.execute(
                    self._create_index_sql(
                        related_model,
                        [rel_field],
                        sql=self.sql_create_unique_null,
                        suffix="_uniq",
                    )
                )
            else:
                self.execute(self._create_unique_sql(related_model, [rel_field]))
