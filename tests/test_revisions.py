"""Revision history: edits keep the previous values; restore brings them back."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from functions import revisions as revision_workflows
from modules import docs_access, revisions, asset_traits, record_journal as journal
from functions import record_writes as writes


class RecordTables:
    def __init__(self, rows):
        self.rows = rows
        self.writes = 0
        self.fail_audit = False

    @property
    def audits(self):
        return [data for (table, _), data in self.rows.items() if table == journal.AUDIT]

    async def query(self, table, where, limit, **_):
        rows = [SimpleNamespace(id=k, data=dict(data)) for (t, k), data in self.rows.items()
                if t == table and all(data.get(f) == v for f, v in where.items())]
        return SimpleNamespace(documents=rows[:limit])

    async def upsert(self, table, row_id, data, **_):
        self.writes += 1
        if table == revisions.REVISIONS_TABLE:
            return await self.history.insert(table, data, id=row_id)
        if table == journal.AUDIT and self.fail_audit:
            raise RuntimeError("audit offline")
        self.rows[table, row_id] = dict(data)
        return await self.get(table, row_id)

    async def delete_document(self, table, row_id, **_):
        self.writes += 1
        del self.rows[table, row_id]

    async def get(self, table, row_id, **_):
        data = self.rows.get((table, row_id))
        return SimpleNamespace(id=row_id, data=dict(data)) if data is not None else None

    async def update(self, table, row_id, changes, **_):
        self.writes += 1
        self.rows[(table, row_id)].update(changes)
        return await self.get(table, row_id)

    async def insert(self, table, data, id=None, **_):
        await asyncio.sleep(0)
        row_id = id or str(self.writes)
        if (table, row_id) in self.rows:
            raise RuntimeError("duplicate")
        return await self.upsert(table, row_id, data)


@pytest.fixture
def env(monkeypatch, revision_store):
    rows = {
        ("docs-configurations", "cfg-1"): {"organization_id": "org-a", "name": "Firewall", "hostname": "fw-01", "restricted": False},
        ("docs-documents", "doc-1"): {"organization_id": "org-a", "name": "Runbook", "content": "Original", "restricted": False,
                                      "version_label": "2.0", "owner": "Operations", "last_reviewed_at": "2026-01-01", "next_review_at": "2026-07-01"},
        ("docs-passwords", "pw-1"): {"organization_id": "org-a", "name": "Admin", "restricted": False, "secret_ciphertext": "OLD", "secret_nonce": "N1", "has_password": True},
        ("docs-configurations", "cfg-b"): {"organization_id": "org-b", "name": "Other", "restricted": False},
    }
    store = RecordTables(rows)
    ctx = SimpleNamespace(org_id="org-a", user_id="user-1", name="Pat", is_platform_admin=False, organization=SimpleNamespace(is_provider=False))
    store.history = revision_store

    async def organizations():
        return {"organizations": [{"id": ctx.org_id}]}

    monkeypatch.setattr(writes, "docs_list_organizations", organizations)
    for module in (writes, journal, asset_traits, revision_workflows):
        monkeypatch.setattr(module, "tables", store)
    monkeypatch.setattr(journal, "context", ctx)
    monkeypatch.setattr(revision_workflows, "context", ctx)
    monkeypatch.setattr(revisions, "context", ctx)
    monkeypatch.setattr(docs_access, "context", ctx)
    return SimpleNamespace(store=store, revisions=revision_store, ctx=ctx)


def test_edit_keeps_a_revision_and_restore_brings_it_back(env) -> None:
    result = asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"hostname": "fw-02"}))
    assert result["changed"] == ["Hostname"]
    assert env.store.rows[("docs-configurations", "cfg-1")]["hostname"] == "fw-02"

    listed = asyncio.run(revision_workflows.docs_list_revisions("configurations", "cfg-1"))
    [revision] = listed["revisions"]
    assert revision["changed"] == ["Hostname"] and revision["values"]["hostname"] == "fw-01" and revision["actor_name"] == "Pat"

    asyncio.run(revision_workflows.docs_restore_revision(revision["id"]))
    assert env.store.rows[("docs-configurations", "cfg-1")]["hostname"] == "fw-01"
    actions = [row["action"] for row in env.revisions.rows.values()]
    assert sorted(actions) == ["edit", "restore"]  # the restore itself can be undone
    assert [audit["event_type"] for audit in env.store.audits] == ["record.updated", "record.restored"]


def test_unchanged_saves_and_unknown_fields_are_rejected_or_skipped(env) -> None:
    assert asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"hostname": "fw-01"}))["changed"] == []
    assert env.revisions.rows == {}
    with pytest.raises(docs_access.UserError, match="cannot be edited"):
        asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"organization_id": "org-b"}))
    with pytest.raises(docs_access.UserError, match="cannot be edited"):
        asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"restricted": False}))


def test_readers_view_but_cannot_edit_or_restore(env, docs_roles) -> None:
    asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"hostname": "fw-02"}))
    revision_id = next(iter(env.revisions.rows))
    docs_roles.members = {"role-admin": set(), "role-editor": set(), "role-reader": {"user-1"}}
    assert asyncio.run(revision_workflows.docs_list_revisions("configurations", "cfg-1"))["revisions"]
    with pytest.raises(docs_access.UserError, match="Editor"):
        asyncio.run(revision_workflows.docs_restore_revision(revision_id))
    with pytest.raises(docs_access.UserError, match="Editor"):
        asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"hostname": "fw-03"}))


def test_other_organizations_records_are_not_found(env) -> None:
    with pytest.raises(docs_access.UserError, match="not found"):
        asyncio.run(revision_workflows.docs_list_revisions("configurations", "cfg-b"))
    with pytest.raises(docs_access.UserError, match="not found"):
        asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-b", {"name": "Mine"}))


def test_password_revisions_hide_secrets_but_restore_them(env) -> None:
    before = env.store.rows[("docs-passwords", "pw-1")]
    asyncio.run(revisions.record("passwords", "pw-1", "org-a", dict(before)))
    env.store.rows[("docs-passwords", "pw-1")].update(secret_ciphertext="NEW", secret_nonce="N2")
    listed = asyncio.run(revision_workflows.docs_list_revisions("passwords", "pw-1"))
    [revision] = listed["revisions"]
    assert revision["changed"] == ["Password value"]
    assert "secret_ciphertext" not in revision["values"] and "secret_ciphertext" not in listed["current"]
    asyncio.run(revision_workflows.docs_restore_revision(revision["id"]))
    assert env.store.rows[("docs-passwords", "pw-1")]["secret_ciphertext"] == "OLD"


def test_document_metadata_is_visible_in_history_and_restored(env) -> None:
    before = dict(env.store.rows[("docs-documents", "doc-1")])
    asyncio.run(revisions.record("documents", "doc-1", "org-a", before))
    env.store.rows[("docs-documents", "doc-1")].update(owner=None, next_review_at="2027-01-01")

    listed = asyncio.run(revision_workflows.docs_list_revisions("documents", "doc-1"))
    [revision] = listed["revisions"]
    assert revision["changed"] == ["Owner", "Next review"]
    assert revision["values"]["owner"] == "Operations"

    asyncio.run(revision_workflows.docs_restore_revision(revision["id"]))
    restored = env.store.rows[("docs-documents", "doc-1")]
    assert restored["owner"] == "Operations"
    assert restored["next_review_at"] == "2026-07-01"


def test_document_restore_revalidates_metadata_from_revision_storage(env) -> None:
    before = dict(env.store.rows[("docs-documents", "doc-1")])
    asyncio.run(revisions.record("documents", "doc-1", "org-a", before))
    revision_id, revision = next(iter(env.revisions.rows.items()))
    revision["values"]["last_reviewed_at"] = "January 1, 2026"
    env.store.rows[("docs-documents", "doc-1")]["last_reviewed_at"] = "2027-01-01"

    with pytest.raises(docs_access.UserError, match="YYYY-MM-DD"):
        asyncio.run(revision_workflows.docs_restore_revision(revision_id))

    assert env.store.rows[("docs-documents", "doc-1")]["last_reviewed_at"] == "2027-01-01"


def test_history_is_capped_per_record(env) -> None:
    for index in range(revisions.KEEP_PER_RECORD + 5):
        asyncio.run(revision_workflows.docs_update_record("configurations", "cfg-1", {"hostname": f"fw-{index:03d}"}))
    assert len(env.revisions.rows) == revisions.KEEP_PER_RECORD


def bind(env, enabled=True):
    env.ctx.organization.is_provider = True
    try:
        asyncio.run(writes.docs_set_record_source(env.ctx.org_id, "rmm", "user-1", enabled))
    finally:
        env.ctx.organization.is_provider = False


def sync(values, kind="configurations", org="org-a", source="rmm"):
    return asyncio.run(writes.docs_upsert_record(kind, org, source, "42", values))


def test_external_authorization_and_org_isolation(env):
    with pytest.raises(docs_access.UserError, match="provider"):
        asyncio.run(writes.docs_set_record_source("org-a", "rmm", "user-1", True))
    with pytest.raises(docs_access.UserError, match="authorized"):
        sync({"name": "Device"})
    bind(env)
    for source in ("it-glue", "bifrost", "ITGlue", "manual"):
        with pytest.raises(docs_access.UserError, match="reserved"):
            sync({"name": "Device"}, source=source)
    with pytest.raises(docs_access.UserError, match="unavailable"):
        sync({"name": "Device"}, org="org-b")
    a = sync({"name": "Device"})
    bind(env, False)
    with pytest.raises(docs_access.UserError, match="authorized"):
        sync({"name": "Changed"})
    env.ctx.org_id = "org-b"
    bind(env)
    b = sync({"name": "Device"}, org="org-b")
    assert a["record_id"] != b["record_id"]


def test_concurrent_creation_replay_and_partial_update(env):
    bind(env)
    values = {"name": "Device", "hostname": "desk", "is_enabled": False, "notes": "Private notes",
              "installed_at": "2026-01-01", "interfaces": [{"n": 1}, {"n": 0}]}

    async def together():
        return await asyncio.gather(*(writes.docs_upsert_record("configurations", "org-a", "rmm", "42", values)
                                      for _ in range(2)))

    first, second = asyncio.run(together())
    assert first["record_id"] == second["record_id"]
    assert sorted([first["outcome"], second["outcome"]]) == ["created", "unchanged"]
    assert len(env.revisions.rows) == 1
    count = env.store.writes
    assert sync({**values, "installed_at": "2025-12-31T19:00:00-05:00",
                 "interfaces": list(reversed(values["interfaces"]))})["outcome"] == "unchanged"
    assert env.store.writes == count
    assert sync({"primary_ip": "192.0.2.33"})["changed"] == ["Primary IP"]
    row = env.store.rows["docs-configurations", first["record_id"]]
    assert row["notes"] == "Private notes" and row["is_enabled"] is False
    assert [a["event_type"] for a in env.store.audits] == ["record_source.granted", "record.created", "record.updated"]
    assert env.store.audits[-1]["metadata"] == {"fields": ["Primary IP"], "source": "rmm"}
    assert "Private notes" not in str(env.store.audits)
    assert sync({"primary_ip": None})["outcome"] == "updated"
    assert row["primary_ip"] is None


def test_failed_audit_replays_once(env):
    bind(env)
    env.store.fail_audit = True
    with pytest.raises(RuntimeError, match="offline"):
        sync({"name": "Device"})
    assert len(env.revisions.rows) == 1
    env.store.fail_audit = False
    assert sync({"name": "Device"})["outcome"] == "unchanged"
    assert len(env.revisions.rows) == 1
    assert [a["event_type"] for a in env.store.audits] == ["record_source.granted", "record.created"]
    assert not any(v.get("purpose") in ("lock", "pending") for v in env.store.rows.values())


def test_collision_ambiguous_legacy_and_archived(env):
    bind(env)
    with pytest.raises(docs_access.UserError, match="Possible existing"):
        sync({"name": "Device", "hostname": "fw-01"})
    row = env.store.rows["docs-configurations", "cfg-1"]
    row.update(source_system="rmm", source_id="42")
    assert sync({"name": "Device"})["record_id"] == "cfg-1"
    row["archived"] = True
    with pytest.raises(docs_access.UserError, match="unavailable"):
        sync({"name": "Changed"})
    env.store.rows["docs-configurations", "duplicate"] = dict(row)
    with pytest.raises(docs_access.UserError, match="Ambiguous"):
        sync({"name": "Changed"})


def test_manual_create_replay_and_identity(env):
    def create(name):
        return asyncio.run(writes.docs_create_record("configurations", "org-a", "request-1", {"name": name}))

    created = create("Device")
    assert create("Device")["outcome"] == "unchanged"
    with pytest.raises(docs_access.UserError, match="already completed"):
        create("Changed")
    assert env.store.rows["docs-configurations", created["record_id"]]["source_system"] == "bifrost"
    assert env.store.audits[0]["metadata"]["source"] == "bifrost"
    assert len(env.revisions.rows) == 1


def test_custom_asset_history_preserves_hidden_and_restores_optional_fields(env):
    bind(env)
    kind = "flexible-assets"
    env.store.rows[asset_traits.TYPES_TABLE, "type-a"] = {"active": True, "fields": [
        {"key": "model", "name": "Model", "type": "text", "required": True},
        {"key": "ports", "name": "Ports", "type": "number"},
        {"key": "secret", "name": "Secret", "type": "password"},
    ]}
    values = {"name": "Switch", "flexible_asset_type_id": "type-a"}
    with pytest.raises(docs_access.UserError, match="required"):
        sync(values, kind)
    result = sync({**values, "traits": {"model": "ABC"}}, kind)
    rid = result["record_id"]
    row = env.store.rows["docs-flexible-assets", rid]
    row["traits"]["secret"] = "hidden"
    sync({"traits": {"ports": 0}}, kind)
    assert row["traits"] == {"model": "ABC", "ports": 0, "secret": "hidden"}
    history = asyncio.run(revision_workflows.docs_list_revisions(kind, rid))
    assert "hidden" not in str(history)
    assert env.store.audits[-1]["metadata"]["fields"] == ["traits.ports"]
    assert not any("hidden" in str(r) for r in env.revisions.rows.values() if r["action"] != "create")
    created = next(r for r in history["revisions"] if r["action"] == "create")
    asyncio.run(revision_workflows.docs_restore_revision(created["id"]))
    assert row["traits"] == {"model": "ABC", "secret": "hidden"}
    with pytest.raises(docs_access.UserError, match="protected"):
        sync({"traits": {"secret": "replacement"}}, kind)


def test_sync_rechecks_permissions_and_restrictions(env, docs_roles, docs_grants):
    bind(env)
    rid = sync({"name": "Device"})["record_id"]
    docs_roles.members["role-admin"] = set()
    env.store.rows["docs-configurations", rid]["restricted"] = True
    with pytest.raises(docs_access.UserError):
        sync({"name": "Changed"})
    env.store.rows["docs-configurations", rid]["restricted"] = False
    docs_grants.type_keys = ["documents"]
    with pytest.raises(docs_access.UserError, match="access"):
        sync({"name": "Changed"})
    assert env.store.rows["docs-configurations", rid]["name"] == "Device"


@pytest.mark.parametrize("boundary", ["record", "revision", "audit_ack", "cleanup"])
def test_interrupted_write_retry(env, monkeypatch, boundary):
    bind(env)
    rid = sync({"name": "Device"})["record_id"]
    method = {"record": "update", "revision": "upsert", "audit_ack": "upsert", "cleanup": "delete_document"}[boundary]
    original = getattr(env.store, method)

    async def interrupted(table, row_id, *args, **kwargs):
        if boundary == "record" or (boundary == "revision" and table == revisions.REVISIONS_TABLE):
            raise RuntimeError("interrupted")
        result = await original(table, row_id, *args, **kwargs)
        if (boundary == "audit_ack" and table == journal.AUDIT) or (
            boundary == "cleanup" and row_id == journal.key("pending", "org-a", "configurations", rid)
        ):
            raise RuntimeError("interrupted")
        return result

    monkeypatch.setattr(env.store, method, interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        sync({"name": "Changed"})
    monkeypatch.setattr(env.store, method, original)
    sync({"name": "Changed"})
    assert len(env.revisions.rows) == 2
    assert [a["event_type"] for a in env.store.audits].count("record.updated") == 1
    assert env.store.rows["docs-configurations", rid]["name"] == "Changed"
