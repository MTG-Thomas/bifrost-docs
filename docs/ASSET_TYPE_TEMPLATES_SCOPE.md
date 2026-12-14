# Shared asset templates and JSON exchange

Proposal for [Docs #1, section 2](https://github.com/gobifrost/bifrost-docs/issues/1). An administrator should be able to start from a firewall definition, customize it once, and share the definition with another installation without copying any client records.

## First delivery

In Settings → Custom asset types, keep blank creation and add **From template** and **Import JSON**. Add **Export JSON** to each eligible type. Use the existing provider Docs administrator and platform administrator permissions. Show that saving creates a shared definition for all organizations. Leave individual asset records and type grants unchanged.

1. Select a bundled template or choose a local JSON file. Show the type name, field order, required flags, dropdown choices and any validation errors before saving.
2. Open a copy in the existing AssetTypeEditor. Allow edits and a local active/inactive choice. Cancel makes no writes.
3. Save through the existing shared creation path with a new native identity. If a trimmed, case-insensitive name matches an active or inactive type, require a different name. Check across the entire library, including rows beyond the first page. Never overwrite an IT Glue definition or remap existing assets.
4. Export one definition per file. Show the exact portable content for review, including default values and dropdowns that might contain customer-specific text.

## Proposed v1 file

Use the same parser and validation for bundled examples and imported files. The version identifies the file format. The field keys are the stable names used by integrations.

```json
{
  "schema_version": 1,
  "name": "Firewall",
  "icon": "Shield",
  "fields": [
    {
      "key": "deployment_mode",
      "name": "Deployment mode",
      "type": "select",
      "required": true,
      "show_in_list": true,
      "default_value": null,
      "options": ["Standalone", "High availability"]
    }
  ]
}
```

Allow the editor's supported native field definitions, including section headers. Upload fields carry no files or file references. Preserve field and dropdown order. Reject invalid keys, duplicate keys, invalid defaults, empty or duplicate dropdown choices, unknown properties, unsupported versions and malformed or oversized input. Proposed limits are 1 MiB per file and 250 fields. Return errors with field names or positions.

Build exports from an explicit list of portable properties. Exclude IDs, organization, access grants, active state, source metadata, raw payloads and asset values. Block import or export of protected, unknown or unsupported source-only fields with an explanation. Avoid silently losing fields or exporting the editor's preserved raw source objects.

## Delivery and acceptance

- Docs owns the format, fixtures, picker, validation and round-trip tests. Start with a synthetic test fixture while awaiting the [contributor's offer](https://github.com/gobifrost/bifrost-docs/issues/1) of firewall and switch content. Review examples for fictional values and stable keys before bundling.
- Verify draft edits do not change the bundled template, export and reimport preserve supported definitions, and a second installation creates an independent shared type. Test invalid files, duplicate names, cancelled previews, denied roles and imported definitions with protected fields.
- Defer bulk packs, remote catalogs, automatic template updates, merging into existing types and migrations of existing asset values.
