"""Backend SQL Server du projet.

Sous-classe le backend ``mssql`` de mssql-django pour embarquer les correctifs
de schéma nécessaires aux migrations.
"""

from mssql.base import DatabaseWrapper as MSSQLDatabaseWrapper

from .schema import DatabaseSchemaEditor


class DatabaseWrapper(MSSQLDatabaseWrapper):
    SchemaEditorClass = DatabaseSchemaEditor
