"""
Database backend for v2 Streamlit app.
Switch between Snowflake (Streamlit in Snowflake) and SQLite (local) via environment variable.

Set USE_SQLITE=1 (or true/yes) to use local SQLite. Otherwise uses Snowflake get_active_session().
"""
import os
import re
import sqlite3

import pandas as pd

# Switch: use SQLite when running locally
_use_sqlite = os.environ.get("USE_SQLITE", "").strip().lower() in ("1", "true", "yes")

# Schema path: empty for SQLite (tables are unqualified), full path for Snowflake
SCHEMA_PATH = "" if _use_sqlite else "PLAP.PLAP_TWM_USERSPACE_BIS"

# Default SQLite path (can override with SQLITE_DB_PATH)
DEFAULT_SQLITE_DB = os.environ.get("SQLITE_DB_PATH", "bus_network_v2.db")


def _rewrite_qualify_for_sqlite(sql: str) -> str:
    """
    Rewrite Snowflake QUALIFY ROW_NUMBER() OVER (...) = 1 to SQLite-compatible subquery.
    Handles QUALIFYs inside CTEs and in the main query separately to avoid breaking CTE references.
    """
    # First, rewrite QUALIFYs inside CTEs (between WITH and the main SELECT)
    # Pattern: WITH ... AS ( ... QUALIFY ... ), ... AS ( ... QUALIFY ... ) SELECT ...
    
    # Find the main SELECT (after all CTEs)
    main_select_idx = -1
    sql_upper = sql.upper()
    
    # Check if query starts with WITH
    has_with = sql_upper.strip().startswith('WITH')
    
    if not has_with:
        # No WITH clause - the first SELECT is the main SELECT
        first_select = re.search(r'\bSELECT\b', sql_upper)
        if first_select:
            main_select_idx = first_select.start()
    else:
        # Has WITH clause - find SELECT after all CTEs are closed
        for match in re.finditer(r'\bSELECT\b', sql_upper):
            pos = match.start()
            before = sql[:pos].strip()
            # Count unclosed parentheses before this SELECT
            open_parens = before.count('(') - before.count(')')
            if open_parens == 0:  # All CTEs are closed
                main_select_idx = pos
                break
    
    def find_qualify_position(text, text_upper):
        """Find QUALIFY position, handling both space and newline before it."""
        # Try with space first
        idx = text_upper.rfind(" QUALIFY ROW_NUMBER() OVER (")
        if idx >= 0:
            return idx
        # Try with newline
        idx = text_upper.rfind("\nQUALIFY ROW_NUMBER() OVER (")
        if idx >= 0:
            return idx
        # Try without leading whitespace (at start of line/query)
        idx = text_upper.rfind("QUALIFY ROW_NUMBER() OVER (")
        if idx >= 0:
            # Make sure it's at word boundary (not part of another word)
            if idx == 0 or not text[idx-1].isalnum():
                return idx
        return -1
    
    if main_select_idx == -1:
        # No clear main SELECT found, process all QUALIFYs from the end (original behavior)
        while "QUALIFY ROW_NUMBER() OVER " in sql_upper:
            idx = find_qualify_position(sql, sql_upper)
            if idx == -1:
                break
            sql = _rewrite_single_qualify(sql, idx)
            sql_upper = sql.upper()
    else:
        # Process QUALIFYs in two phases:
        # 1. QUALIFYs inside CTEs (before main SELECT)
        # 2. QUALIFYs in main query (after main SELECT)
        
        # Phase 1: Rewrite QUALIFYs in CTEs (before main_select_idx)
        cte_part = sql[:main_select_idx]
        cte_part_upper = cte_part.upper()
        
        while "QUALIFY ROW_NUMBER() OVER " in cte_part_upper:
            idx = find_qualify_position(cte_part, cte_part_upper)
            if idx == -1:
                break
            cte_part = _rewrite_single_qualify(cte_part, idx)
            cte_part_upper = cte_part.upper()
        
        # Phase 2: Rewrite QUALIFYs in main query
        full_sql = cte_part + sql[main_select_idx:]
        full_sql_upper = full_sql.upper()
        while "QUALIFY ROW_NUMBER() OVER " in full_sql_upper:
            idx = find_qualify_position(full_sql, full_sql_upper)
            if idx == -1:
                break
            full_sql = _rewrite_single_qualify(full_sql, idx)
            full_sql_upper = full_sql.upper()
        
        sql = full_sql
    
    return sql


def _rewrite_single_qualify(sql: str, idx: int) -> str:
    """Rewrite a single QUALIFY clause at the given index."""
    # Check if this QUALIFY is inside a WITH clause (CTE) or a subquery (parentheses)
    before_qualify = sql[:idx]
    is_in_cte = before_qualify.upper().strip().startswith('WITH') or 'WITH' in before_qualify.upper()
    
    # Check if QUALIFY is inside a subquery (inside parentheses, like in LEFT JOIN)
    # Find the SELECT statement this QUALIFY belongs to
    select_pos = before_qualify.rfind('SELECT')
    if select_pos >= 0:
        # Check if this SELECT is inside parentheses (subquery)
        # Count parentheses between SELECT and QUALIFY
        paren_depth = 0
        subquery_start = -1
        i = select_pos - 1
        while i >= 0:
            if sql[i] == ')':
                paren_depth += 1
            elif sql[i] == '(':
                if paren_depth == 0:
                    # Found opening paren - check if it's a subquery context
                    # Look for JOIN, FROM, or other keywords before the paren
                    before_paren = sql[:i].rstrip()[-30:].upper()
                    if any(kw in before_paren for kw in ['JOIN', 'FROM', 'WHERE', 'AND', 'OR', 'ON']):
                        subquery_start = i
                        break
                else:
                    paren_depth -= 1
            i -= 1
    else:
        subquery_start = -1
    
    is_in_subquery = subquery_start >= 0 and not is_in_cte
    
    start_over = idx + len(" QUALIFY ROW_NUMBER() OVER (")
    depth = 1
    i = start_over
    while i < len(sql) and depth > 0:
        if sql[i] == "(":
            depth += 1
        elif sql[i] == ")":
            depth -= 1
        i += 1
    if depth != 0:
        return sql  # Malformed, return as-is
    
    over_content = sql[start_over : i - 1]
    rest = sql[i:]
    match = re.match(r"\s*=\s*1\s*", rest)
    if not match:
        return sql  # Malformed, return as-is
    
    if is_in_cte:
        # QUALIFY is inside a CTE - find the SELECT statement it belongs to
        # Look backwards from QUALIFY to find the matching SELECT
        select_pos = before_qualify.rfind('SELECT')
        if select_pos == -1:
            # Fallback to original behavior
            inner = sql[:idx] + rest[match.end():]
            wrap = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content}) AS __rn FROM ( {inner} ) ) WHERE __rn = 1"
            return wrap
        
        # Find where the SELECT statement starts (might be after AS ( in CTE definition)
        # The SELECT is the query body of the CTE
        select_stmt_start = select_pos
        # The part before SELECT stays as-is, SELECT through QUALIFY gets wrapped
        before_select = sql[:select_stmt_start]
        select_and_qualify = sql[select_stmt_start:idx]
        after_qualify = rest[match.end():]
        
        # Check if the SELECT uses SELECT * or specific columns
        # If it uses specific columns, we need to ensure OVER clause columns are included
        select_part = select_and_qualify[:select_and_qualify.upper().find('FROM')]
        if 'SELECT *' in select_part.upper():
            # SELECT * - no change needed, all columns will be available
            wrapped_select = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content}) AS __rn FROM ( {select_and_qualify} ) ) WHERE __rn = 1"
        else:
            # Specific columns - need to ensure OVER clause columns are included
            # Extract column names from OVER clause (PARTITION BY and ORDER BY)
            # Use original case from over_content, not uppercased version
            partition_by_match = re.search(r'PARTITION BY\s+(.+?)(?:\s+ORDER BY|$)', over_content, re.IGNORECASE)
            order_by_match = re.search(r'ORDER BY\s+(.+?)$', over_content, re.IGNORECASE)
            
            additional_columns = []
            if partition_by_match:
                partition_cols = [col.strip().split()[0] for col in partition_by_match.group(1).split(',')]
                additional_columns.extend(partition_cols)
            if order_by_match:
                order_cols = [col.strip().split()[0] for col in order_by_match.group(1).split(',')]
                additional_columns.extend(order_cols)
            
            # Remove duplicates and filter out keywords (case-insensitive check)
            additional_columns = list(set([col for col in additional_columns if col.upper() not in ['ASC', 'DESC', 'NULLS', 'FIRST', 'LAST']]))
            
            # Strip table aliases from column names (e.g., r.REPORT_DATE -> REPORT_DATE)
            # This is needed because after SELECT *, columns lose their alias prefix
            def strip_alias(col_expr):
                # Match alias.column pattern and return just column, preserving case
                match = re.match(r'^(\w+)\.(\w+)$', col_expr.strip())
                if match:
                    return match.group(2)  # Return just the column name
                return col_expr.strip()
            
            # Strip aliases for adding to SELECT and for OVER clause
            additional_columns_no_alias = [strip_alias(col) for col in additional_columns]
            
            # Check which additional columns are not already in SELECT (case-insensitive comparison)
            select_cols_text_upper = select_part.upper()
            missing_cols = [col for col in additional_columns_no_alias if col.upper() not in select_cols_text_upper]
            
            if missing_cols:
                # Add missing columns to SELECT (using original column names with aliases if they had them)
                # But we need to add them in a way that matches the SELECT style
                # Check if SELECT uses aliases
                has_aliases = '.' in select_part
                if has_aliases:
                    # Try to preserve alias if it was in the original
                    cols_to_add = []
                    for orig_col, no_alias_col in zip(additional_columns, additional_columns_no_alias):
                        if no_alias_col.upper() in [c.upper() for c in missing_cols]:
                            # Try to find a matching alias pattern in the SELECT
                            # For now, just use the original column name
                            cols_to_add.append(orig_col)
                    missing_cols = cols_to_add if cols_to_add else [c for c in additional_columns if strip_alias(c).upper() in [m.upper() for m in missing_cols]]
                
                # Find the position after SELECT keyword in select_part
                select_keyword_end = select_part.upper().find('SELECT') + 6
                # Find where FROM starts in the full select_and_qualify
                from_pos = select_and_qualify.upper().find('FROM')
                if from_pos > 0:
                    # Insert missing columns after SELECT
                    new_select_part = select_part[:select_keyword_end] + ' ' + ', '.join(missing_cols) + ', ' + select_part[select_keyword_end:].lstrip()
                    select_and_qualify = new_select_part + select_and_qualify[from_pos:]
                else:
                    # Fallback - just prepend columns
                    new_select_part = select_part[:select_keyword_end] + ' ' + ', '.join(missing_cols) + ', ' + select_part[select_keyword_end:].lstrip()
                    select_and_qualify = new_select_part + select_and_qualify[len(select_part):]
            
            # Strip aliases from OVER clause for use in the wrapped query
            # After SELECT *, columns don't have aliases
            def strip_aliases_from_over(over_clause):
                # Replace alias.column with just column in PARTITION BY and ORDER BY
                def replace_col(match):
                    full = match.group(0)
                    # Check if it's alias.column pattern
                    alias_col_match = re.match(r'^(\w+)\.(\w+)$', full)
                    if alias_col_match:
                        return alias_col_match.group(2)  # Return just column
                    return full
                
                # Replace in PARTITION BY
                over_clause = re.sub(r'\b\w+\.\w+\b', replace_col, over_clause)
                return over_clause
            
            over_content_no_alias = strip_aliases_from_over(over_content)
            wrapped_select = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content_no_alias}) AS __rn FROM ( {select_and_qualify} ) ) WHERE __rn = 1"
        
        return before_select + wrapped_select + after_qualify
    elif is_in_subquery:
        # QUALIFY is inside a subquery (like in LEFT JOIN) - only wrap the subquery
        # Find the SELECT statement in the subquery
        subquery_content = sql[subquery_start+1:idx]
        select_pos = subquery_content.upper().rfind('SELECT')
        if select_pos == -1:
            # Fallback - wrap from the opening paren
            inner = sql[subquery_start+1:idx] + rest[match.end():]
            # Find the closing paren for this subquery
            paren_end = idx
            depth = 1
            while paren_end < len(sql) and depth > 0:
                if sql[paren_end] == '(':
                    depth += 1
                elif sql[paren_end] == ')':
                    depth -= 1
                paren_end += 1
            if depth == 0:
                # Wrap the subquery content
                before_subquery = sql[:subquery_start+1]
                subquery_inner = sql[subquery_start+1:idx] + rest[match.end():paren_end-1]
                after_subquery = sql[paren_end-1:]
                
                # Process the subquery like a CTE
                select_part = subquery_inner[:subquery_inner.upper().find('FROM')] if 'FROM' in subquery_inner.upper() else subquery_inner
                if 'SELECT *' not in select_part.upper():
                    # Extract and add missing columns (same logic as CTE case)
                    partition_by_match = re.search(r'PARTITION BY\s+(.+?)(?:\s+ORDER BY|$)', over_content, re.IGNORECASE)
                    order_by_match = re.search(r'ORDER BY\s+(.+?)$', over_content, re.IGNORECASE)
                    
                    additional_columns = []
                    if partition_by_match:
                        partition_cols = [col.strip().split()[0] for col in partition_by_match.group(1).split(',')]
                        additional_columns.extend(partition_cols)
                    if order_by_match:
                        order_cols = [col.strip().split()[0] for col in order_by_match.group(1).split(',')]
                        additional_columns.extend(order_cols)
                    
                    additional_columns = list(set([col for col in additional_columns if col.upper() not in ['ASC', 'DESC', 'NULLS', 'FIRST', 'LAST']]))
                    
                    def strip_alias(col_expr):
                        match = re.match(r'^(\w+)\.(\w+)$', col_expr.strip())
                        if match:
                            return match.group(2)
                        return col_expr.strip()
                    
                    additional_columns_no_alias = [strip_alias(col) for col in additional_columns]
                    select_cols_text_upper = select_part.upper()
                    missing_cols = [col for col in additional_columns_no_alias if col.upper() not in select_cols_text_upper]
                    
                    if missing_cols:
                        has_aliases = '.' in select_part
                        if has_aliases:
                            cols_to_add = []
                            for orig_col, no_alias_col in zip(additional_columns, additional_columns_no_alias):
                                if no_alias_col.upper() in [c.upper() for c in missing_cols]:
                                    cols_to_add.append(orig_col)
                            missing_cols = cols_to_add if cols_to_add else [c for c in additional_columns if strip_alias(c).upper() in [m.upper() for m in missing_cols]]
                        
                        from_pos = subquery_inner.upper().find('FROM')
                        if from_pos > 0:
                            select_keyword_end = select_part.upper().find('SELECT') + 6
                            new_select_part = select_part[:select_keyword_end] + ' ' + ', '.join(missing_cols) + ', ' + select_part[select_keyword_end:].lstrip()
                            subquery_inner = new_select_part + subquery_inner[from_pos:]
                
                def strip_aliases_from_over(over_clause):
                    def replace_col(match):
                        full = match.group(0)
                        alias_col_match = re.match(r'^(\w+)\.(\w+)$', full)
                        if alias_col_match:
                            return alias_col_match.group(2)
                        return full
                    return re.sub(r'\b\w+\.\w+\b', replace_col, over_clause)
                
                over_content_no_alias = strip_aliases_from_over(over_content)
                wrapped_subquery = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content_no_alias}) AS __rn FROM ( {subquery_inner} ) ) WHERE __rn = 1"
                return before_subquery + wrapped_subquery + after_subquery
        
        # If we found SELECT in subquery, process it
        select_stmt_start = subquery_start + 1 + select_pos
        before_subquery = sql[:subquery_start+1]
        subquery_select_and_qualify = sql[select_stmt_start:idx]
        # Find where subquery ends
        paren_end = idx
        depth = 1
        while paren_end < len(sql) and depth > 0:
            if sql[paren_end] == '(':
                depth += 1
            elif sql[paren_end] == ')':
                depth -= 1
            paren_end += 1
        after_subquery = sql[paren_end-1:] if depth == 0 else rest[match.end():]
        
        # Process similar to CTE case
        select_part = subquery_select_and_qualify[:subquery_select_and_qualify.upper().find('FROM')] if 'FROM' in subquery_select_and_qualify.upper() else subquery_select_and_qualify
        if 'SELECT *' in select_part.upper():
            over_content_no_alias = strip_aliases_from_over(over_content) if 'strip_aliases_from_over' in locals() else over_content
            wrapped_subquery = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content_no_alias}) AS __rn FROM ( {subquery_select_and_qualify} ) ) WHERE __rn = 1"
        else:
            # Same logic as CTE case for adding columns
            partition_by_match = re.search(r'PARTITION BY\s+(.+?)(?:\s+ORDER BY|$)', over_content, re.IGNORECASE)
            order_by_match = re.search(r'ORDER BY\s+(.+?)$', over_content, re.IGNORECASE)
            
            additional_columns = []
            if partition_by_match:
                partition_cols = [col.strip().split()[0] for col in partition_by_match.group(1).split(',')]
                additional_columns.extend(partition_cols)
            if order_by_match:
                order_cols = [col.strip().split()[0] for col in order_by_match.group(1).split(',')]
                additional_columns.extend(order_cols)
            
            additional_columns = list(set([col for col in additional_columns if col.upper() not in ['ASC', 'DESC', 'NULLS', 'FIRST', 'LAST']]))
            
            def strip_alias(col_expr):
                match = re.match(r'^(\w+)\.(\w+)$', col_expr.strip())
                if match:
                    return match.group(2)
                return col_expr.strip()
            
            additional_columns_no_alias = [strip_alias(col) for col in additional_columns]
            select_cols_text_upper = select_part.upper()
            missing_cols = [col for col in additional_columns_no_alias if col.upper() not in select_cols_text_upper]
            
            if missing_cols:
                has_aliases = '.' in select_part
                if has_aliases:
                    cols_to_add = []
                    for orig_col, no_alias_col in zip(additional_columns, additional_columns_no_alias):
                        if no_alias_col.upper() in [c.upper() for c in missing_cols]:
                            cols_to_add.append(orig_col)
                    missing_cols = cols_to_add if cols_to_add else [c for c in additional_columns if strip_alias(c).upper() in [m.upper() for m in missing_cols]]
                
                from_pos = subquery_select_and_qualify.upper().find('FROM')
                if from_pos > 0:
                    select_keyword_end = select_part.upper().find('SELECT') + 6
                    new_select_part = select_part[:select_keyword_end] + ' ' + ', '.join(missing_cols) + ', ' + select_part[select_keyword_end:].lstrip()
                    subquery_select_and_qualify = new_select_part + subquery_select_and_qualify[from_pos:]
            
            def strip_aliases_from_over(over_clause):
                def replace_col(match):
                    full = match.group(0)
                    alias_col_match = re.match(r'^(\w+)\.(\w+)$', full)
                    if alias_col_match:
                        return alias_col_match.group(2)
                    return full
                return re.sub(r'\b\w+\.\w+\b', replace_col, over_clause)
            
            over_content_no_alias = strip_aliases_from_over(over_content)
            wrapped_subquery = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content_no_alias}) AS __rn FROM ( {subquery_select_and_qualify} ) ) WHERE __rn = 1"
        
        return before_subquery + wrapped_subquery + after_subquery
    else:
        # QUALIFY is in main query - wrap the entire query
        # But first, check if we need to add columns referenced in OVER clause
        inner = sql[:idx] + rest[match.end():]
        
        # Find the SELECT statement to check for missing columns
        select_pos = inner.upper().find('SELECT')
        if select_pos >= 0:
            from_pos = inner.upper().find('FROM', select_pos)
            if from_pos > select_pos:
                select_part = inner[select_pos:from_pos]
                
                # Check if SELECT * is used
                if 'SELECT *' not in select_part.upper():
                    # Extract columns from OVER clause (preserve original case)
                    partition_by_match = re.search(r'PARTITION BY\s+(.+?)(?:\s+ORDER BY|$)', over_content, re.IGNORECASE)
                    order_by_match = re.search(r'ORDER BY\s+(.+?)$', over_content, re.IGNORECASE)
                    
                    additional_columns = []
                    if partition_by_match:
                        partition_cols = [col.strip().split()[0] for col in partition_by_match.group(1).split(',')]
                        additional_columns.extend(partition_cols)
                    if order_by_match:
                        order_cols = [col.strip().split()[0] for col in order_by_match.group(1).split(',')]
                        additional_columns.extend(order_cols)
                    
                    # Remove duplicates and filter out keywords (case-insensitive check)
                    additional_columns = list(set([col for col in additional_columns if col.upper() not in ['ASC', 'DESC', 'NULLS', 'FIRST', 'LAST']]))
                    
                    # Strip table aliases from column names (e.g., r.REPORT_DATE -> REPORT_DATE)
                    def strip_alias(col_expr):
                        match = re.match(r'^(\w+)\.(\w+)$', col_expr.strip())
                        if match:
                            return match.group(2)
                        return col_expr.strip()
                    
                    additional_columns_no_alias = [strip_alias(col) for col in additional_columns]
                    
                    # Check which additional columns are not already in SELECT (case-insensitive comparison)
                    select_cols_text_upper = select_part.upper()
                    missing_cols = [col for col in additional_columns_no_alias if col.upper() not in select_cols_text_upper]
                    
                    if missing_cols:
                        # Add missing columns to SELECT (preserve original if it had alias)
                        has_aliases = '.' in select_part
                        if has_aliases:
                            cols_to_add = []
                            for orig_col, no_alias_col in zip(additional_columns, additional_columns_no_alias):
                                if no_alias_col.upper() in [c.upper() for c in missing_cols]:
                                    cols_to_add.append(orig_col)
                            missing_cols = cols_to_add if cols_to_add else [c for c in additional_columns if strip_alias(c).upper() in [m.upper() for m in missing_cols]]
                        
                        select_keyword_end = select_part.upper().find('SELECT') + 6
                        new_select_part = select_part[:select_keyword_end] + ' ' + ', '.join(missing_cols) + ', ' + select_part[select_keyword_end:].lstrip()
                        inner = inner[:select_pos] + new_select_part + inner[from_pos:]
            
            # Strip aliases from OVER clause for use in wrapped query
            def strip_aliases_from_over(over_clause):
                def replace_col(match):
                    full = match.group(0)
                    alias_col_match = re.match(r'^(\w+)\.(\w+)$', full)
                    if alias_col_match:
                        return alias_col_match.group(2)
                    return full
                return re.sub(r'\b\w+\.\w+\b', replace_col, over_clause)
            
            over_content_no_alias = strip_aliases_from_over(over_content)
            wrap = f"SELECT * FROM ( SELECT *, ROW_NUMBER() OVER ({over_content_no_alias}) AS __rn FROM ( {inner} ) ) WHERE __rn = 1"
        return wrap


def _rewrite_cast_for_sqlite(sql: str) -> str:
    """Rewrite Snowflake ::VARCHAR / ::TEXT to SQLite CAST(... AS TEXT)."""
    # Match word (column name) followed by ::VARCHAR or ::TEXT
    sql = re.sub(r"(\w+)::VARCHAR", r"CAST(\1 AS TEXT)", sql, flags=re.IGNORECASE)
    sql = re.sub(r"(\w+)::TEXT", r"CAST(\1 AS TEXT)", sql, flags=re.IGNORECASE)
    return sql


def _rewrite_timestamp_for_sqlite(sql: str) -> str:
    """Rewrite Snowflake CURRENT_TIMESTAMP() to SQLite CURRENT_TIMESTAMP (no parentheses)."""
    # Match CURRENT_TIMESTAMP() with optional whitespace
    sql = re.sub(r"CURRENT_TIMESTAMP\s*\(\s*\)", "CURRENT_TIMESTAMP", sql, flags=re.IGNORECASE)
    return sql


def _rewrite_split_part_for_sqlite(sql: str) -> str:
    """
    Rewrite Snowflake SPLIT_PART(column, delimiter, part_number) to SQLite-compatible syntax.
    
    For part_number = 1 (first part), converts to:
    SUBSTR(column || delimiter, 1, INSTR(column || delimiter, delimiter) - 1)
    
    This handles the common case of extracting the first part before a delimiter.
    """
    def replace_split_part(match):
        column = match.group(1)
        delimiter = match.group(2)
        part_num = int(match.group(3)) if match.group(3) else 1
        
        if part_num == 1:
            # First part: extract substring before first delimiter
            # SUBSTR(column || delimiter, 1, INSTR(column || delimiter, delimiter) - 1)
            return f"SUBSTR({column} || {delimiter}, 1, INSTR({column} || {delimiter}, {delimiter}) - 1)"
        else:
            # For other parts, we'd need more complex logic, but for now just handle part 1
            # If part_num > 1, we'd need to find the nth occurrence, which is more complex
            # For now, return the original if it's not part 1
            return match.group(0)
    
    # Match SPLIT_PART(column, 'delimiter', part_number)
    # Pattern: SPLIT_PART(identifier, quoted_string, number)
    sql = re.sub(
        r"SPLIT_PART\s*\(\s*([A-Za-z_][A-Za-z0-9_.]*)\s*,\s*('.*?')\s*,\s*(\d+)\s*\)",
        replace_split_part,
        sql,
        flags=re.IGNORECASE
    )
    return sql


def _prepare_sql_for_sqlite(sql: str) -> str:
    """
    Strip schema prefix (.TABLE), rewrite QUALIFY and :: cast for SQLite.
    Only removes schema prefixes (like SCHEMA.TABLE), not table alias references (like r1.COLUMN).
    """
    # Strategy: Remove dots that are part of schema prefixes, but preserve alias.column patterns
    # Schema prefixes appear as: SCHEMA.TABLE or SCHEMA.SCHEMA.TABLE or .TABLE (when SCHEMA_PATH is empty)
    # Table aliases appear as: alias.COLUMN where alias is typically lowercase/short
    
    # Pattern 1: Match ".TABLE" when it appears after SQL keywords (FROM, JOIN, etc.)
    # This handles the case when SCHEMA_PATH is empty in f-strings: {SCHEMA_PATH}.TABLE -> .TABLE
    sql = re.sub(r"(?i)\b(FROM|JOIN|INTO|UPDATE|DELETE FROM)\s+\.([A-Z][A-Z0-9_]*)", r"\1 \2", sql)
    
    # Pattern 2: Match multi-level schema prefixes like "SCHEMA.SCHEMA.TABLE" -> "TABLE"
    # This matches one or more uppercase identifiers with dots, ending with a table name
    # We need to be careful not to match alias.column patterns
    # Match: (uppercase_identifier.)+ uppercase_table_name, but only in table contexts
    # Use word boundary to avoid matching in the middle of identifiers
    sql = re.sub(r"(?i)\b(FROM|JOIN|INTO|UPDATE|DELETE FROM)\s+([A-Z][A-Z0-9_]*\.)+([A-Z][A-Z0-9_]*)", r"\1 \3", sql)
    
    # Pattern 3: Also handle schema prefixes that appear without keywords (in SELECT lists, etc.)
    # But only if they look like schema names (multiple uppercase parts with dots)
    # Match patterns like "SCHEMA.SCHEMA.TABLE" but not "alias.COLUMN"
    # We check if there are multiple uppercase parts separated by dots
    def replace_schema_prefix(match):
        full_match = match.group(0)
        # If it has multiple dots and all parts are uppercase, it's likely a schema prefix
        parts = full_match.split('.')
        if len(parts) > 2 and all(p and p[0].isupper() for p in parts):
            # Return just the last part (table name)
            return parts[-1]
        return full_match
    
    # Match uppercase identifiers with dots, but be conservative
    # Only match if it's clearly a schema prefix (appears in certain contexts)
    sql = re.sub(r"\b([A-Z][A-Z0-9_]*\.)+([A-Z][A-Z0-9_]*)", replace_schema_prefix, sql)
    
    sql = _rewrite_cast_for_sqlite(sql)
    sql = _rewrite_timestamp_for_sqlite(sql)
    sql = _rewrite_split_part_for_sqlite(sql)
    sql = _rewrite_qualify_for_sqlite(sql)
    return sql


class _SqliteSession:
    """Session-like object that runs SQL against SQLite and returns Snowflake-compatible results."""

    def __init__(self, db_path: str):
        self._db_path = db_path

    def _conn(self):
        return sqlite3.connect(self._db_path)

    def sql(self, query: str):
        return _SqliteResult(self, query)


class _SqliteResult:
    def __init__(self, session: _SqliteSession, query: str):
        self._session = session
        self._query = query

    def _is_write_operation(self, query: str) -> bool:
        """Check if query is a write operation (INSERT, UPDATE, DELETE)."""
        # Remove multi-line comments first
        import re
        query_no_ml_comments = re.sub(r'/\*.*?\*/', '', query, flags=re.DOTALL)
        
        # Remove single-line comments and whitespace to find the first SQL keyword
        lines = query_no_ml_comments.split('\n')
        cleaned_lines = []
        for line in lines:
            # Remove single-line comments
            if '--' in line:
                line = line[:line.index('--')]
            cleaned_lines.append(line.strip())
        
        query_upper = ' '.join(cleaned_lines).strip().upper()
        # Find first SQL keyword (skip empty lines and comments)
        words = query_upper.split()
        if not words:
            return False
        
        first_keyword = words[0]
        return first_keyword in ['INSERT', 'UPDATE', 'DELETE', 'CREATE', 'DROP', 'ALTER']

    def to_pandas(self) -> pd.DataFrame:
        conn = self._session._conn()
        try:
            q = _prepare_sql_for_sqlite(self._query)
            return pd.read_sql_query(q, conn)
        finally:
            conn.close()

    def collect(self):
        conn = self._session._conn()
        try:
            q = _prepare_sql_for_sqlite(self._query)
            is_write = self._is_write_operation(self._query)  # Check original query
            conn.row_factory = sqlite3.Row
            cur = conn.execute(q)
            rows = cur.fetchall()
            
            # Commit if this is a write operation
            if is_write:
                conn.commit()
            
            return [dict(r) for r in rows]
        except Exception as e:
            # Rollback on error for write operations
            if self._is_write_operation(self._query):
                conn.rollback()
            raise
        finally:
            conn.close()
    
    def execute(self):
        """Execute a write operation and commit. Returns number of rows affected."""
        conn = self._session._conn()
        try:
            q = _prepare_sql_for_sqlite(self._query)
            cur = conn.execute(q)
            rows_affected = cur.rowcount
            conn.commit()
            return rows_affected
        except Exception as e:
            conn.rollback()
            raise
        finally:
            conn.close()


def _get_snowflake_session():
    from snowflake.snowpark.context import get_active_session
    return get_active_session()


if _use_sqlite:
    session = _SqliteSession(DEFAULT_SQLITE_DB)
else:
    session = _get_snowflake_session()


def use_sqlite() -> bool:
    return _use_sqlite


def get_sqlite_path() -> str:
    return DEFAULT_SQLITE_DB


def get_max_version_bus_stop(stop_code) -> int:
    """Return current max VERSION_NUM for a bus stop (0 if none). Works with both Snowflake and SQLite."""
    schema = SCHEMA_PATH
    prefix = f"{schema}." if schema else ""
    q = f"SELECT COALESCE(MAX(VERSION_NUM), 0) AS M FROM {prefix}BUS_STOPS_HISTORY WHERE BUS_STOP_CODE = {stop_code}"
    row = session.sql(q).collect()
    return int(row[0]["M"]) if row else 0


def get_max_version_link(start_code, end_code) -> int:
    """Return current max VERSION_NUM for a link (0 if none). Works with both Snowflake and SQLite."""
    schema = SCHEMA_PATH
    prefix = f"{schema}." if schema else ""
    q = f"SELECT COALESCE(MAX(VERSION_NUM), 0) AS M FROM {prefix}BUS_STOP_LINKS_HISTORY WHERE START_BUS_STOP_CODE = {start_code} AND END_BUS_STOP_CODE = {end_code}"
    row = session.sql(q).collect()
    return int(row[0]["M"]) if row else 0
