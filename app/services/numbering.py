"""Document numbers such as PO-2026-0001.

The next number is the highest number already used with the same prefix + 1,
so numbers restart each year and never repeat after a row is deleted (the old
"count of rows + 1" did both wrong). The columns are unique in the database, so
two saves racing for the same number fail loudly instead of creating a duplicate.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def next_document_number(db: AsyncSession, column, prefix: str, width: int = 4) -> str:
    used = await db.scalars(select(column).where(column.startswith(prefix, autoescape=True)))
    highest = 0
    for value in used:
        suffix = value[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return f"{prefix}{str(highest + 1).zfill(width)}"
