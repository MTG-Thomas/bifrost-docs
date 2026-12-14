# Proposed record write workflow

An MSP should be able to sync the same device each night without creating a duplicate, losing a technician's notes, or filling History with identical revisions. The provider's workflow owns scheduling, PSA-to-RMM organization mapping, and device field mapping. Docs owns authorization, validation, identity, and history.

## First delivery

Expose `docs_upsert_record(kind, organization_id, source_system, source_id, values)` for `configurations` and `flexible-assets`. Return the record ID, an outcome of `created`, `updated`, or `unchanged`, and the changed field names. Never return protected values. Start with configurations and verify the same write path against custom asset grants before enabling that kind.

For example, NinjaOne device 42 in client A with a new primary IP updates only that client's device. Repeating the call returns the same ID and an empty change list. Client B's device 42 is independent. A renamed device keeps its identity. A device that disappears from the feed stays in Docs.

## Write rules

1. Require Docs editor access, authorized organization, type access, and the existing restricted-record checks. Derive the actor from the authenticated context. Keep native and IT Glue source identities reserved for their existing paths. Bind integrations to authorized source namespaces. Reject missing keys and attempts to change organization, identity, access, or archive flags through values.
2. Match the exact tuple of organization, kind, source system, and source ID. Resolve legacy rows by that tuple before creating anything. Reject ambiguous matches and archived targets. Never silently claim a native or migrated row by hostname, serial number, or IP. For new rows use a deterministic ID and a create-only write. On a concurrent insert conflict re-read and reauthorize. The current SDK accepts an explicit insert ID and merges partial updates, but exposes no conditional version argument on tables.update. Serialize competing writes per identity or add a conditional write before allowing concurrent syncs.
3. Share validation and change detection with docs_update_record. On create require a name and, for custom assets, an active shared type. Validate traits against that type and reject protected fields. Preserve omitted fields, including omitted traits. Allow explicit clearing only on nullable fields. Reject implicit type changes. Include primary_ip, interfaces, purchased_at, installed_at, and is_enabled in validation, revisions, and restore. Normalize dates and interface data before comparing. Preserve false and zero.
4. Create the initial snapshot and record.created event. On change save the prior state and record.updated with actor and field names. Do nothing on an identical payload, including timestamps. Use one recoverable write operation so a retry after an audit or revision failure cannot silently succeed with missing history. Verify transaction support or implement idempotent recovery before rollout.
5. Route manual configuration and custom asset creation through the same internal writer with a server-owned native identity. Reuse it for existing edit workflows. Preserve migration ownership and existing integrations. Keep deletes, automatic retirement, device discovery, secrets, and cross-source merges outside this delivery.

## Acceptance checks

Exercise create, update, replay, concurrent first sync, restore, partial failure and retry. Verify organization isolation, restricted records, denied roles, protected traits, duplicate source identities, and the same external ID in two organizations. Compare UI and integration audit histories. Confirm the integration cannot overwrite an IT Glue row or a field it omitted.

## Maintainer decision

For already documented devices, start with an explicit conflict report and no automatic linking. A later administrator-approved mapping could link an external identity to an existing record without changing its original source. That requires a separate mapping design and review.

## Delivery sequence for [Docs #1, section 3](https://github.com/gobifrost/bifrost-docs/issues/1)

### 1. Prove safe writes

The current update path in functions/revisions.py writes a revision, updates the row and then inserts an audit event. A failure on the last step can leave a retry seeing no changes and skipping the missing audit. Before exposing the workflow, test whether the deployed platform can commit all three together and guard updates against concurrent edits. If it cannot, scope a durable operation record with idempotent effects and per-identity serialization across workers. An in-process lock cannot protect separate workers. Treat an unresolved failure as pending recovery, never as a successful unchanged result.

In parallel, define who may write each source namespace. Use the existing authenticated caller and organization grants. A caller-supplied source name alone conveys no authority. Until a source is authorized, reject its requests.

### 2. Ship configurations first

Use one internal writer from the integration workflow, manual create and existing edit path. Retain the existing update workflow's response for current clients. Keep the native identity server-generated and separate from external identities. For a new external identity, report potential native or IT Glue collisions for review before creating a duplicate. Never expose details of records the caller cannot read.

Example workflow input for a fictional authorized source:

```json
{
  "kind": "configurations",
  "organization_id": "client-a",
  "source_system": "ninjaone",
  "source_id": "42",
  "values": {
    "name": "Front desk",
    "primary_ip": "192.0.2.42",
    "is_enabled": false
  }
}
```

| Scenario | Expected result |
| --- | --- |
| First accepted write | One record, initial snapshot and one record.created event |
| Identical replay | Same ID, unchanged, empty changed list and no writes |
| Only primary_ip changes | Same ID, updated, one prior-state revision and one record.updated event |
| Two simultaneous creates | One identity, one creation event, no duplicate revision |
| Retry after failure at each write boundary | Complete missing effects exactly once or return an explicit recoverable error |
| Different client, same external ID | Independent record after authorization |
| Restore a revision predating newly tracked fields | Preserve values absent from the old snapshot |

Show the initial snapshot as creation in History. The existing history compares adjacent snapshots, so identical creation and first pre-edit snapshots must not appear as two edits. Verify restore, clear, omitted values and normalized interfaces with both manual and automated writes.

### 3. Extend to custom assets

Reuse the configuration writer after the concurrency and recovery checks pass. Require an explicit shared type ID on create. Resolve the type locally, check grants and validate required traits, dropdowns and scalar types against the active definition. Apply patches by field key. Omitted traits survive the update. Reject unknown keys, protected values and attempts to switch types. A source that provides several asset kinds must supply distinct IDs within its namespace for the same record kind.

The provider supplies the RMM connector, mapping and schedule. A pilot should replay a representative batch twice, verify zero writes on the second pass, then change one source field and verify exactly one new audit event and a restorable prior state.
