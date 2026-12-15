"""Mandatory, installation-wide asset cutover. Retain both source tables for recovery."""
from __future__ import annotations

from uuid import UUID, uuid5

from bifrost import UserError, context, tables, workflow, workflows

from functions import export_recovery, migration
from modules import docs_access
from modules.assets import ASSETS_TABLE, CONFIGURATION_TYPE_ID, UPGRADE_ID, UPGRADES_TABLE, VERSION, asset_fields, is_ready

SOURCES = (
    ("docs-configurations", "configurations", "Copying configurations"),
    ("docs-flexible-assets", "flexible-assets", "Copying custom assets"),
)
PAGE_SIZE = 200
TYPES = "docs-flexible-asset-types"
BUILTIN = {
    "name": "Configurations", "icon": "Server", "active": True,
    "source_system": "bifrost", "source_id": "configurations",
    "organization_id": None, "builtin_kind": "configurations",
    "fields": [
        {"key": key, "name": name, "type": field_type, "show_in_list": key in {"hostname", "primary_ip"}}
        for key, name, field_type in [
            ("configuration_type_name", "Type", "text"), ("configuration_status_name", "Status", "text"),
            ("hostname", "Hostname", "text"), ("primary_ip", "Primary IP", "text"),
            ("mac_address", "MAC address", "text"), ("manufacturer_name", "Manufacturer", "text"),
            ("model_name", "Model", "text"), ("serial_number", "Serial number", "text"),
            ("asset_tag", "Asset tag", "text"), ("purchased_at", "Purchased", "date"),
            ("installed_at", "Installed", "date"), ("warranty_expires_at", "Warranty expires", "date"),
            ("notes", "Notes", "textbox"),
        ]
    ],
}


async def _count(table: str) -> int:
    return (await tables.query(table, limit=1)).total


async def _latest() -> dict:
    result = await tables.query(UPGRADES_TABLE, where={"upgrade": VERSION},
                                order_by="attempt", order_dir="desc", limit=1)
    if not result.documents:
        return {"state": "required"}
    run = result.documents[0].data
    if run["state"] == "verified":
        run = {**run, "state": "running"}
    if run["state"] == "running" and run.get("execution_id"):
        execution = await workflows.get(run["execution_id"])
        status = getattr(execution, "status", None)
        if str(getattr(status, "value", status)).lower() in {
            "failed", "cancelled", "timeout", "timed_out", "success", "completed",
        }:
            # A hard stop can leave the final progress write behind. Never take
            # over a live worker merely because its last page was slow.
            return {**run, "state": "failed", "message": "The upgrade stopped. Retry to verify and resume."}
    return run


def _public(run: dict, can_run: bool) -> dict:
    result = {"state": run["state"], "can_run": can_run, "phase": "", "processed": 0, "total": 0}
    if can_run:
        result.update({k: run[k] for k in ("phase", "processed", "total", "message") if k in run})
    return result


async def _preflight() -> None:
    cursor = ""
    while True:
        page = await tables.query(migration.RUNS_TABLE, limit=PAGE_SIZE, after_document_id=cursor, skip_count=True)
        for row in page.documents:
            run = await migration._reconcile_worker_status(str(row.id), row.data)
            if run.get("status") in migration.ACTIVE_STATUSES:
                raise UserError("Finish or cancel the active IT Glue import before retrying the upgrade.")
            recovery = await export_recovery._reconcile_execution(str(row.id), run.get("recovery") or {})
            if recovery.get("status") in export_recovery.RECOVERY_ACTIVE:
                raise UserError("Finish or cancel IT Glue file recovery before retrying the upgrade.")
        if len(page.documents) < PAGE_SIZE:
            break
        cursor = str(page.documents[-1].id)
    pending = await tables.query("docs-record-writes", where={"kind": {"in": ["configurations", "flexible-assets"]}}, limit=1)
    if pending.documents:
        raise UserError("Resolve the outstanding asset write in docs-record-writes before retrying.")


async def _seed_type() -> None:
    row = await tables.get(TYPES, CONFIGURATION_TYPE_ID)
    if not row:
        await tables.insert(TYPES, BUILTIN, id=CONFIGURATION_TYPE_ID)
    elif row.data != BUILTIN:
        raise UserError("The built-in configuration type ID is already in use. Review it before retrying.")


async def _transfer(table: str, kind: str, *, verify: bool):
    cursor = ""
    while True:
        page = await tables.query(table, limit=PAGE_SIZE, after_document_id=cursor, skip_count=True)
        if not page.documents:
            break
        expected = {}
        for row in page.documents:
            if not row.data.get("organization_id"):
                raise UserError(f"Missing organization in {table} on record {row.id}. Review the source record.")
            converted = asset_fields(kind, row.data)
            if any(converted[key] != value for key, value in row.data.items()):
                raise UserError(f"Conflicting asset type in {table} on record {row.id}. Review the source record.")
            expected[str(row.id)] = converted
        existing = await tables.query(ASSETS_TABLE, document_ids=list(expected), limit=PAGE_SIZE, skip_count=True)
        for row in existing.documents:
            if expected.pop(str(row.id)) != row.data:
                raise UserError(f"Conflicting data for asset {row.id}. Review both copies before retrying.")
        if expected:
            if verify:
                raise UserError("Some assets are missing. Retry to copy and verify them.")
            await tables.insert_batch(ASSETS_TABLE, [{"id": key, "data": data} for key, data in expected.items()])
        yield len(page.documents)
        if len(page.documents) < PAGE_SIZE:
            break
        cursor = str(page.documents[-1].id)


async def _run(previous: dict) -> dict:
    # Create-only deterministic attempt IDs let simultaneous clicks converge.
    number = int(previous.get("attempt", 0)) + 1
    run_id = str(uuid5(UUID(UPGRADE_ID), str(number)))
    run = {"upgrade": VERSION, "attempt": f"{number:012d}", "state": "running",
           "execution_id": str(context.execution_id), "phase": "Checking records", "processed": 0, "total": 0}
    try:
        await tables.insert(UPGRADES_TABLE, run, id=run_id)
    except Exception:
        other = await tables.get(UPGRADES_TABLE, run_id)
        if other is None:
            raise
        return _public(await _latest(), True)

    async def progress(**patch):
        run.update(patch)
        await tables.update(UPGRADES_TABLE, run_id, patch)

    try:
        await _preflight()
        await _seed_type()
        count = sum([await _count(table) for table, _, _ in SOURCES])
        await progress(total=count * 2)
        for verify in (False, True):
            for table, kind, phase in SOURCES:
                await progress(phase="Verifying records" if verify else phase)
                async for size in _transfer(table, kind, verify=verify):
                    await progress(processed=run["processed"] + size)
        await _preflight()
        if run["processed"] != run["total"] or await _count(ASSETS_TABLE) != count:
            raise UserError("Asset counts changed during the upgrade. Review the source tables and retry.")
        await progress(state="verified", phase="Verified")
        # This one marker opens both the workflow gate and direct table policies.
        await tables.insert(UPGRADES_TABLE, {**run, "state": "complete", "phase": "Verified"}, id=UPGRADE_ID)
    except Exception as exc:
        message = str(exc) if isinstance(exc, UserError) else "The upgrade stopped. Check the execution and retry."
        await progress(state="failed", message=message)
        raise
    return _public({**run, "state": "complete", "phase": "Verified"}, True)


@workflow(name="docs_upgrade_status", description="Check Docs readiness and show upgrade progress to provider administrators.", category="Bifrost Docs")
async def docs_upgrade_status() -> dict:
    await docs_access.require_docs_user()
    if await is_ready():
        return _public({"state": "complete"}, False)
    if not docs_access.caller_is_provider() or not await docs_access.caller_is_docs_admin():
        return _public({"state": "required"}, False)
    run = await _latest()
    if run["state"] == "required":
        run["total"] = sum([await _count(table) for table, _, _ in SOURCES])
        if not run["total"] and not await _count(ASSETS_TABLE):
            return await _run(run)
    return _public(run, True)


@workflow(name="docs_run_upgrade", description="Copy and verify legacy configurations and custom assets for this Docs installation.", category="Bifrost Docs")
async def docs_run_upgrade() -> dict:
    await docs_access.require_provider_admin("Upgrading Docs")
    if await is_ready():
        return _public({"state": "complete"}, True)
    previous = await _latest()
    if previous["state"] in {"running", "complete"}:
        return _public(previous, True)
    return await _run(previous)
