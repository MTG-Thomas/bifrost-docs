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
