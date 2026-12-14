# Sync configurations and custom assets

An MSP should be able to sync the same device each night without creating a duplicate, losing a technician's notes, or filling History with identical revisions. The provider's workflow owns scheduling, PSA-to-RMM organization mapping, and device field mapping. Docs owns authorization, validation, identity, and history.

## Setup

A provider Docs administrator runs `docs_set_record_source` with the customer’s Bifrost `organization_id`, a source name such as `ninjaone`, the original authenticated workflow caller’s `actor_id` and `enabled: true`. Use the same arguments with `enabled: false` to revoke access. Each binding covers one organization, source and caller. The caller must also have Docs Editor or Administrator access, organization access and the applicable type grant. Restricted records require administrator access.

Call `docs_upsert_record` with the following arguments, replacing the example organization with the actual organization ID.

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

The response includes `record_id`, `outcome` (created, updated or unchanged) and `changed` (field labels). Keep the external ID stable through renames. The lookup uses organization, record kind, source and external ID together. A new configuration matching an existing hostname or serial number stops for manual review. Ambiguous source matches and archived records also stop. Native and IT Glue identities are reserved. Missing devices are left alone.

## Custom assets

For `kind: flexible-assets`, use the ID of an active shared definition on creation. For example, a definition with the keys below could receive this `values` object.

```json
{
  "name": "East switch",
  "flexible_asset_type_id": "<shared type ID>",
  "traits": {"model": "Example", "ports": 24}
}
```

A later call can send just `{"traits":{"ports":48}}`. Omitted traits and technician notes survive. Use null to clear a nullable value. Required fields, dropdown choices and field types are validated. The workflow rejects protected fields and type changes. Use a distinct source ID for each custom asset in a client’s feed.

## History and recovery

The app uses `docs_create_record` with a stable request ID per draft. The server derives the native record ID. The app's creation, editing, enable/disable and restore workflows use the same history writer as external sync. History retains up to 50 snapshots per record. Audit events include actor, time, source and changed field names. The record name appears in the summary. Field values stay out of the audit metadata. This coverage does not extend to direct table writes, deletion or the separate migration pipeline.

The SDK has no transaction across the three tables. A private `docs-record-writes` row serializes writers per record. A pending operation records the revision and event before the mutation. A marker on the target row identifies a committed write. Retrying the same request completes any missing history with stable IDs. A conflicting marker requires administrator review.

After an abrupt worker termination, a lock may remain. A platform administrator must verify that the owning execution has stopped before removing only the matching lock row. Keep the pending operation and binding rows intact and retry the original call. Locks never expire automatically.

## Pilot checks

| Scenario | Expected result |
| --- | --- |
| First accepted write | One record, initial snapshot and one record.created event |
| Identical replay | Same ID, unchanged, empty changed list and no writes |
| Only primary_ip changes | Same ID, updated, one prior-state revision and one record.updated event |
| Two simultaneous creates | One identity, one creation event, no duplicate revision |
| Retry after failure at each write boundary | Complete missing effects exactly once or return an explicit recoverable error |
| Different client, same external ID | Independent record after authorization |
| Restore a revision predating newly tracked fields | Preserve values absent from the old snapshot |

Run the provider's mapping against a small test organization twice. Confirm the second pass creates no history or audit events. Change one field, check the audit entry and restore the previous version in History. The connector, organization mapping and schedule belong to the provider.
