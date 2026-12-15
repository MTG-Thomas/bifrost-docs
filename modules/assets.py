"""Physical asset storage. Logical kinds remain stable for grants, links and history."""
from __future__ import annotations

from collections.abc import Mapping

from bifrost import UserError, tables

ASSETS_TABLE = "docs-assets"
CONFIGURATION_TYPE_ID = "07c81ea7-d387-5ea2-a7e8-11e74fe59ad9"
KINDS = {"configurations", "flexible-assets"}
VERSION = "assets-v1"
UPGRADES_TABLE = "docs-upgrades"
UPGRADE_ID = "eb98c6a0-ab7e-42a0-ab7c-d6a276a7d967"


def asset_where(kind: str) -> dict:
    return {"asset_kind": kind} if kind in KINDS else {}


def matches_kind(kind: str, data: Mapping) -> bool:
    return kind not in KINDS or data.get("asset_kind") == kind


def asset_fields(kind: str, data: dict) -> dict:
    if kind not in KINDS:
        return data
    row = {**data, "asset_kind": kind}
    if kind == "configurations":
        row["flexible_asset_type_id"] = CONFIGURATION_TYPE_ID
        row.setdefault("restricted", False)
    elif row.get("flexible_asset_type_id") == CONFIGURATION_TYPE_ID:
        raise UserError("The configuration type is reserved for configurations.")
    return row


async def is_ready() -> bool:
    status = await tables.get(UPGRADES_TABLE, UPGRADE_ID)
    return bool(status and status.data.get("state") == "complete" and status.data.get("upgrade") == VERSION)


async def require_ready() -> None:
    if not await is_ready():
        raise UserError("A provider administrator must finish the Bifrost Docs asset upgrade first.")
