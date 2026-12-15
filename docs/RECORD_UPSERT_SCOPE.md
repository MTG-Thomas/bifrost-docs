# Sync configurations and custom assets

A provider workflow owns the RMM connection, client mapping and schedule. Call
`functions/record_writes.py::docs_upsert_records` once per batch of 1–100 records.
A batch can span multiple clients and both supported kinds. Docs processes up to
four items concurrently inside the same execution.

## Example

Use the installed solution ID or slug and real organization IDs. The original
caller needs provider Docs Editor or Administrator access. Docs checks the
caller's organization and type permissions on both sides of a move. Restricted
records require administrator access. No registration step is required.

```python
from bifrost import workflows

async def send_batch(acme_id, branch_id, switch_type_id):
    return await workflows.execute(
        "functions/record_writes.py::docs_upsert_records",
        solution="bifrost-docs",
        input_data={
            "source_system": "ninjaone",
            "records": [
                {
                    "source_id": "12345",
                    "organization_id": acme_id,
                    "kind": "configurations",
                    "values": {"name": "ACME-PC-01", "primary_ip": "192.0.2.42"},
                    "card": {
                        "title": "NinjaOne",
                        "icon": "Monitor",
                        "fields": {
                            "agent_version": {"display": "Agent version", "value": "8.1"},
                            "Online": True,
                            "Pending patches": 0,
                        },
                    },
                },
                {
                    "source_id": "67890",
                    "organization_id": branch_id,
                    "kind": "flexible-assets",
                    "values": {
                        "name": "Branch switch",
                        "flexible_asset_type_id": switch_type_id,
                        "traits": {"manufacturer": "Example", "model": "Switch",
                                   "port_count": 24},
                    },
                },
            ],
        },
    )
```

The SDK returns an execution ID. Check completion with `await workflows.get(execution_id)`
before submitting the next batch. Inspect the completed result even when the workflow
succeeded. It includes `processed`, `created`, `updated`, `unchanged` and `failed`
counts plus `results` in input order. Each result has an outcome and, when valid,
the source ID. Successful results have a record ID and changed field labels.
Failed results include an error. Retry interrupted items with their original IDs.
Fix invalid inputs before retrying. Never dispatch a child workflow for each device.

## Integration cards

Each synced asset can show one read-only card from its source. Use `values`
for editable device fields and `card.fields` for information you want to show
without adding fields to the asset type. Both are written together. Anyone
who can read the asset can read its card. Select public display values explicitly
and keep secrets and raw API responses out of the payload.

Use a stable field key such as `agent_version` and set `display` to the label
technicians see. A simple value uses its key as the label. Catalog search
matches source, card title, field key, display label and value. Docs builds
the searchable text during sync and filters it on the server under the
asset's access rules. The per-type browse filter still searches names.

- For a card-only refresh, send the existing source ID, organization and kind
  with `"values": {}` and the complete card. Creation still requires a name
  and any fields required by the asset type.
- Omit `card` to keep it on ordinary updates. Supply a new card to replace
  every previous card field, or send `"card": null` to remove it. Moving to
  another organization or type clears the card unless you supply it again.
- `title` defaults to the source system. `icon` accepts a built-in asset icon
  name such as `Monitor`, `ShieldCheck` or `Network`. The default is `Activity`.
  An unrecognized name displays the generic Layers icon. NinjaOne sources
  (`ninjaone` or a suffix separated by a dash or underscore) use the bundled
  NinjaOne icon. Other sources use the chosen icon.
- Use 1–32 unique labels up to 80 characters each. Values can be nonempty
  single-line text up to 1,024 characters, finite numbers or booleans.
  Skip unavailable values. Docs displays booleans as Yes or No.
- The card shows when its content last changed. Identical replays do no
  writes. Card-only changes are audited without consuming a revision.
  Restoring an asset revision leaves the current card in place.

## Identity and moves

The key is **source_system + source_id** across the installation. Use a distinct
source name per upstream instance if IDs overlap, such as `ninjaone-east` and
`ninjaone-west`. Use a stable ID prefix if the source reuses IDs across object
classes. Pass IDs as strings. Source names are normalized to lowercase.
Native Docs and IT Glue identities are reserved. Duplicate IDs in the same
batch and ambiguous legacy matches fail. Names, IPs and serial numbers do not
identify records.

Supply the current organization and kind on every sync. A new record requires a
name. A later payload can supply just changed values. An empty values object can
move an existing record. Omitted values survive ordinary updates. Use null for
nullable fields. An unchanged replay creates no timestamp, revision or audit write.

The legacy `configurations` payload maps to the Configurations asset type
(`07c81ea7-d387-5ea2-a7e8-11e74fe59ad9`). New integrations can pass
`flexible-assets`, `flexible_asset_type_id` and `traits` for every asset.
The configuration subtype is stored in `traits.configuration_type_name`.

A move retains the Docs record ID. Changing an asset type requires an active
destination type and its required fields. Compatible editable traits carry over.
Configurations and custom assets share `docs-assets`. Switching kinds updates the
existing row in place, retaining the ID, name, enabled and restricted state. Supply destination-specific fields in the payload. Fields unique
to the old schema are retained in the previous snapshot within the history limit.
Separate references and attachments are not automatically remapped.

## History and recovery

The app's create, edit, enable/disable and restore workflows and batch sync share
the history writer. History keeps the latest 50 snapshots per record and
organization. Earlier snapshots remain scoped to the previous organization,
kind and asset type. Only compatible snapshots appear in the current record's
History. Audit entries include actor, time, source and changed field names.
Direct table writes and the IT Glue migration have separate behavior.

The SDK has no cross-table transaction. A private row in `docs-record-writes`
serializes changes to each record. A pending operation and marker on the target
allow retries to finish missing history without duplicate events.
A conflicting marker requires review. After an abrupt worker termination, a
platform administrator must confirm the execution has stopped before removing
only its orphaned lock. Keep the pending operation and retry the request.

For a pilot, send a small batch twice. Verify that the second result is entirely
unchanged. Change one field and check its audit event and previous value in History.
