"""Guarded configuration and custom asset writes shared by the app and integrations."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Any

from bifrost import UserError, tables, workflow

from functions.catalog import docs_list_organizations
from modules import docs_access, record_journal as journal, revisions
from modules.asset_traits import validate_asset

KINDS = {"configurations", "flexible-assets"}
DATES = {"installed_at", "purchased_at", "warranty_expires_at"}


def _text(value: Any, field: str, limit: int = 255) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise UserError(f"Invalid {field}")
    return value.strip()


def _source(value: str) -> str:
    source = _text(value, "source_system", 64).lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", source) or source.replace("-", "").replace("_", "") in {
        "bifrost", "itglue", "native", "manual", "docs",
    }:
        raise UserError("Use a non-reserved integration source")
    return source


async def _organization(value: str) -> str:
    org = _text(value, "organization_id")
    choices = (await docs_list_organizations())["organizations"]
    if not any(item["id"] == org for item in choices):
        raise UserError("Organization unavailable")
    return org


@workflow(name="docs_set_record_source", description="Bind or revoke a record sync source for one organization and caller.", category="Bifrost Docs")
async def docs_set_record_source(organization_id: str, source_system: str, actor_id: str, enabled: bool) -> dict[str, Any]:
    await docs_access.require_provider_admin("Managing record sources")
    org = await _organization(organization_id)
    source = _source(source_system)
    actor = _text(actor_id, "actor_id")
    if type(enabled) is not bool:
        raise UserError("enabled must be true or false")
    binding = journal.key("binding", org, source, actor)
    await tables.upsert(journal.JOURNAL, binding, {
        "purpose": "binding", "organization_id": org, "created_at": revisions._now(),
        "payload": {"source": source, "actor": actor, "enabled": enabled},
    }, scope=org)
    await tables.insert(journal.AUDIT, {
        "organization_id": org, "entity_type": "record-source", "entity_id": binding,
        "event_type": "record_source.granted" if enabled else "record_source.revoked",
        "actor": docs_access._identity()[0], "occurred_at": revisions._now(),
        "summary": f"{'Authorized' if enabled else 'Revoked'} {source} for {actor}",
        "metadata": {"source": source},
    }, scope=org)
    return {"source_system": source, "actor_id": actor, "enabled": enabled}


async def _require_binding(org: str, source: str) -> None:
    actor = docs_access._identity()[0]
    row = await tables.get(journal.JOURNAL, journal.key("binding", org, source, actor), scope=org)
    if not actor or not row or row.data.get("payload") != {"source": source, "actor": actor, "enabled": True}:
        raise UserError("This caller is not authorized for this integration source")


def _date(value: Any, field: str) -> str:
    try:
        parsed = datetime.fromisoformat(_text(value, field))
    except ValueError:
        raise UserError(f"{field} must be an ISO date or timestamp") from None
    return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc).isoformat()


def _interfaces(value: Any) -> list:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise UserError("interfaces must be a list of objects")
    try:
        raw = json.dumps(value, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError):
        raise UserError("Invalid interface data") from None
    if len(raw) > 100_000 or re.search(r'"[^"]*(?:password|secret|token|credential|api[_-]?key|totp|private[_-]?key)[^"]*":', raw, re.I):
        raise UserError("Interface data is too large or contains protected fields")
    return sorted(value, key=lambda item: json.dumps(item, sort_keys=True))


async def _clean(kind: str, org: str, existing: dict, values: dict, *, restore: bool = False) -> dict:
    if not isinstance(values, dict) or not values or set(values) - set(revisions.tracked(kind)[1]):
        raise UserError("Missing values or fields that cannot be edited")
    changes = dict(values)
    if not existing or "name" in changes:
        changes["name"] = _text(changes.get("name"), "name", 1000)
    if "is_enabled" in changes and not isinstance(changes["is_enabled"], bool):
        raise UserError("is_enabled must be true or false")
    if kind == "flexible-assets":
        return await validate_asset(org, existing, changes, restore=restore)
    for field, value in changes.items():
        if field == "is_enabled" or value is None:
            continue
        if field in DATES:
            changes[field] = _date(value, field)
        elif field == "interfaces":
            changes[field] = _interfaces(value)
        elif not isinstance(value, str) or len(value) > 100_000:
            raise UserError(f"Invalid text for {field}")
        elif field == "primary_ip":
            try:
                changes[field] = str(ip_address(value.strip()))
            except ValueError:
                raise UserError("Invalid primary IP address") from None
    return changes


async def _check_collision(org: str, table: str, record_id: str, values: dict) -> None:
    # Never adopt an existing record based on a display name or network address.
    for field in ("serial_number", "hostname"):
        if not values.get(field):
            continue
        matches = await tables.query(table, where={"organization_id": org, field: values[field]},
                                     scope=org, limit=2)
        if any(str(item.id) != record_id for item in matches.documents):
            raise UserError("Possible existing device. Review its source mapping before importing.")


async def _write(kind: str, org: str, record_id: str, values: dict, *, action: str = "edit",
                 identity: dict | None = None, native: bool = False) -> dict:
    table = revisions.tracked(kind)[0]
    source = identity["source_system"] if identity else "bifrost"
    if "flexible_asset_type_id" in values:
        _text(values["flexible_asset_type_id"], "asset type")

    async def prepare():
        if identity and not native:
            await _require_binding(org, source)
        row = await tables.get(table, record_id, scope=org)
        before = row.data if row else {}
        if row:
            if before.get("organization_id") != org or (identity and any(before.get(k) != v for k, v in identity.items())):
                raise UserError("Record identity conflict")
            if identity and before.get("archived"):
                raise UserError("Record unavailable")
            await docs_access.require_type(org, kind, before.get("flexible_asset_type_id"))
            await docs_access.require_unrestricted_or_admin(before, "This record")
        elif not identity:
            raise UserError("Record not found")
        else:
            await docs_access.require_type(org, kind, values.get("flexible_asset_type_id"))
        requested = values
        if action == "restore":
            requested = {key: val for key, val in values.items() if val != before.get(key)}
            if not requested:
                return before, {}, []
        patch = await _clean(kind, org, before, requested, restore=action == "restore")
        if not row and identity and not native and kind == "configurations":
            await _check_collision(org, table, record_id, patch)
        if row and native and revisions.changed_fields(kind, before, {**before, **patch}):
            raise UserError("This creation request already completed. Refresh before editing.")
        return before, patch, revisions.changed_fields(kind, before, {**before, **patch})

    # Identical syncs need no writes at all, including locks.
    before, patch, changed = await prepare()
    if not changed and not await journal.pending(org, kind, record_id):
        return {"record_id": record_id, "outcome": "unchanged", "changed": []}
    async with journal.exclusive(org, kind, record_id):
        before, patch, changed = await prepare()
        pending = await journal.pending(org, kind, record_id)
        if pending:
            await journal.finish(org, kind, record_id, pending, before)
        if not changed:
            return {"record_id": record_id, "outcome": "unchanged", "changed": []}
        if not before:
            action = "create"
            patch.update(identity or {}, organization_id=org, archived=False, restricted=False,
                         source_updated_at=revisions._now())
            patch.setdefault("is_enabled", True)
        elif identity:
            patch["source_updated_at"] = revisions._now()
        await journal.commit(kind, org, record_id, before, patch, changed, action, source)
        return {"record_id": record_id, "outcome": "created" if not before else "updated", "changed": changed}


@workflow(name="docs_create_record", description="Create a native configuration or custom asset with initial history.", category="Bifrost Docs")
async def docs_create_record(kind: str, organization_id: str, request_id: str, values: dict[str, Any]) -> dict[str, Any]:
    await docs_access.require_editor("Creating a record")
    if kind not in KINDS or not isinstance(values, dict):
        raise UserError("Expected a configuration or custom asset")
    org = await _organization(organization_id)
    source_id = journal.key("native", org, kind, docs_access._identity()[0], _text(request_id, "request_id"))
    return await _write(kind, org, journal.key("record", source_id), values, native=True,
                        identity={"source_system": "bifrost", "source_id": source_id})


@workflow(name="docs_upsert_record", description="Sync a configuration or custom asset by an authorized external identity.", category="Bifrost Docs")
async def docs_upsert_record(kind: str, organization_id: str, source_system: str, source_id: str,
                             values: dict[str, Any]) -> dict[str, Any]:
    await docs_access.require_editor("Syncing a record")
    if kind not in KINDS or not isinstance(values, dict):
        raise UserError("Expected a configuration or custom asset")
    org = await _organization(organization_id)
    source = _source(source_system)
    await _require_binding(org, source)
    identity = {"source_system": source, "source_id": _text(source_id, "source_id")}
    rows = await tables.query(revisions.tracked(kind)[0], scope=org,
                              where={"organization_id": org, **identity}, limit=2)
    if len(rows.documents) > 1:
        raise UserError("Ambiguous source identity. Review existing records before retrying.")
    row_id = str(rows.documents[0].id) if rows.documents else journal.key("external", org, kind, source, identity["source_id"])
    return await _write(kind, org, row_id, values, identity=identity)
