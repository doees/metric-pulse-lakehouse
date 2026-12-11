"""AST-based SQL security guardrails using sqlglot (read-only + table whitelist + LIMIT enforcement)."""

from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from src.semantic_layer import ALLOWED_TABLES

BANNED_FUNCTIONS = {
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_text",
    "read_blob",
    "glob",
    "getenv",
    "system",
    "http_get",
    "http_post",
    "duckdb_secrets",
    "duckdb_settings",
    "pragma_version",
    "current_setting",
}

FORBIDDEN_EXPRESSION_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Copy,
    exp.Pragma,
    exp.Attach,
    exp.Detach,
    exp.Use,
    exp.Set,
    exp.Merge,
    exp.TruncateTable,
)

FORBIDDEN_KEYWORD_RE = re.compile(
    r"\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|COPY|ATTACH|DETACH|PRAGMA|TRUNCATE|CALL|EXPORT|IMPORT|INSTALL|LOAD)\b",
    re.IGNORECASE,
)

DEFAULT_LIMIT = 200
MAX_LIMIT = 500


@dataclass(frozen=True)
class GuardrailResult:
    """Validation outcome produced by AST inspection."""

    allowed: bool
    reason: str
    sanitized_sql: str | None
    referenced_tables: list[str]


def validate_and_rewrite_sql(raw_sql: str, default_limit: int = DEFAULT_LIMIT) -> GuardrailResult:
    """Validate SQL AST for strict read-only execution against whitelisted Silver/Gold tables."""
    sql = (raw_sql or "").strip()
    if not sql:
        return GuardrailResult(False, "Empty SQL query.", None, [])

    # Reject inline SQL comments used to hide injected payloads
    if "--" in sql or "/*" in sql or "*/" in sql:
        return GuardrailResult(False, "SQL comments are blocked by security policy.", None, [])

    # Strip single trailing semicolon safely
    if sql.endswith(";"):
        sql = sql[:-1].strip()

    # Reject stacked multi-statements
    if ";" in sql:
        return GuardrailResult(False, "Stacked multi-statement SQL is blocked.", None, [])

    if FORBIDDEN_KEYWORD_RE.search(sql):
        return GuardrailResult(False, "Forbidden mutation or DDL keyword detected.", None, [])

    try:
        parsed_list = sqlglot.parse(sql, read="duckdb")
    except Exception as exc:
        return GuardrailResult(False, f"SQL syntax parse error: {exc}", None, [])

    if len(parsed_list) != 1 or parsed_list[0] is None:
        return GuardrailResult(False, "Only a single SELECT statement is permitted.", None, [])

    tree = parsed_list[0]

    # Top-level statement must be SELECT (or UNION/INTERSECT/EXCEPT over SELECTs)
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        return GuardrailResult(
            False,
            f"Unsupported top-level SQL operation '{type(tree).__name__}'. Only SELECT is allowed.",
            None,
            [],
        )

    # Walk full AST for any embedded mutation/DDL/command nodes
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_EXPRESSION_TYPES):
            return GuardrailResult(
                False,
                f"Forbidden SQL AST node '{type(node).__name__}' detected.",
                None,
                [],
            )
        if isinstance(node, (exp.Anonymous, exp.Func)):
            fn_name = (node.name or node.sql_name() or "").lower()
            if fn_name in BANNED_FUNCTIONS:
                return GuardrailResult(
                    False,
                    f"Blocked unsafe DuckDB function '{fn_name}'.",
                    None,
                    [],
                )

    # Collect CTE names so they are not confused with physical table names
    cte_names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())

    # Validate every physical table reference against ALLOWED_TABLES
    referenced_tables: list[str] = []
    for tbl in tree.find_all(exp.Table):
        db_part = (tbl.db or "").lower()
        t_name = (tbl.name or "").lower()
        if db_part:
            return GuardrailResult(
                False,
                f"Cross-database or system schema access '{db_part}.{t_name}' is blocked.",
                None,
                [],
            )
        if t_name in cte_names:
            continue
        if t_name not in ALLOWED_TABLES:
            return GuardrailResult(
                False,
                f"Table '{t_name}' is outside the whitelisted Silver/Gold lakehouse catalog.",
                None,
                [],
            )
        if t_name not in referenced_tables:
            referenced_tables.append(t_name)

    if not referenced_tables:
        return GuardrailResult(
            False,
            "Query must reference at least one whitelisted Silver/Gold table.",
            None,
            [],
        )

    # Enforce bounded LIMIT clause on top-level query
    limit_node = tree.args.get("limit")
    if limit_node is None:
        tree = tree.limit(default_limit)
    else:
        expr = limit_node.expression
        if isinstance(expr, exp.Literal) and expr.is_int:
            val = int(expr.this)
            if val > MAX_LIMIT or val <= 0:
                tree = tree.limit(MAX_LIMIT)

    sanitized = tree.sql(dialect="duckdb")
    return GuardrailResult(True, "Approved read-only SELECT query.", sanitized, referenced_tables)
