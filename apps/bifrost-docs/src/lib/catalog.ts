export type CatalogKind =
  | "documents"
  | "passwords"
  | "configurations"
  | "locations"
  | "domains"
  | "ssl-certificates"
  | "flexible-asset-types"
  | "flexible-assets"
  | "document-folders"
  | "password-folders";

export type CatalogEntry = {
  kind: CatalogKind;
  label: string;
  singular: string;
  table: string;
  description: string;
  searchField: string;
  searchLabel: string;
  sourceUrl?: boolean;
  folder?: boolean;
};

/** The unified asset table retains the existing logical catalog kinds and URLs. */
export type AssetKind = "configurations" | "flexible-assets";

export function assetKindForCatalogKind(kind: CatalogKind): AssetKind | null {
  return kind === "configurations" || kind === "flexible-assets" ? kind : null;
}

/** Apply this to every docs-assets list/count query to prevent cross-kind leakage. */
export function catalogQueryWhere(entry: Pick<CatalogEntry, "kind">): Record<string, AssetKind> {
  const assetKind = assetKindForCatalogKind(entry.kind);
  return assetKind ? { asset_kind: assetKind } : {};
}

/** Built-in definitions are operational metadata, never user-managed custom types. */
export function isBuiltInAssetType(row: Record<string, unknown> | undefined | null): boolean {
  return typeof row?.builtin_kind === "string" && row.builtin_kind.trim().length > 0;
}

export const catalogEntries: CatalogEntry[] = [
  { kind: "documents", label: "Documents", singular: "Document", table: "docs-documents", description: "Runbooks, guides, and organization documentation.", searchField: "name", searchLabel: "document name", sourceUrl: true },
  { kind: "passwords", label: "Passwords", singular: "Password", table: "docs-passwords", description: "Credentials, one-time codes, and sign-in links.", searchField: "name", searchLabel: "record name", sourceUrl: true },
  { kind: "configurations", label: "Configurations", singular: "Configuration", table: "docs-assets", description: "Devices, servers, and network equipment.", searchField: "name", searchLabel: "configuration name" },
  { kind: "locations", label: "Locations", singular: "Location", table: "docs-locations", description: "Offices, sites, and other places you support.", searchField: "name", searchLabel: "location name" },
  { kind: "domains", label: "Domains", singular: "Domain", table: "docs-domains", description: "Registered domains, registrars, and renewal dates.", searchField: "name", searchLabel: "domain name", sourceUrl: true },
  { kind: "ssl-certificates", label: "SSL certificates", singular: "SSL certificate", table: "docs-ssl-certificates", description: "Certificates, the hosts they protect, and when they expire.", searchField: "name", searchLabel: "certificate name", sourceUrl: true },
  { kind: "flexible-asset-types", label: "Flexible asset types", singular: "Flexible asset type", table: "docs-flexible-asset-types", description: "Custom asset types and field definitions.", searchField: "name", searchLabel: "asset type name" },
  { kind: "flexible-assets", label: "Custom assets", singular: "Custom asset", table: "docs-assets", description: "Structured documentation organized by asset type.", searchField: "name", searchLabel: "asset name" },
  { kind: "document-folders", label: "Document folders", singular: "Document folder", table: "docs-document-folders", description: "Folders for organizing documents.", searchField: "name", searchLabel: "folder name", folder: true },
  { kind: "password-folders", label: "Password folders", singular: "Password folder", table: "docs-password-folders", description: "Folders for organizing password metadata.", searchField: "name", searchLabel: "folder name", folder: true },
];

export function catalogEntry(kind: CatalogKind): CatalogEntry {
  const entry = catalogEntries.find((candidate) => candidate.kind === kind);
  if (!entry) throw new Error(`Unknown catalog kind: ${kind}`);
  return entry;
}

export function isCatalogKind(value: string | null): value is CatalogKind {
  return catalogEntries.some((entry) => entry.kind === value);
}

export function catalogSearchWhere(entry: CatalogEntry, term: string): Record<string, { contains: string }> | undefined {
  const normalized = term.trim();
  return normalized ? { [entry.searchField]: { contains: normalized } } : undefined;
}

/** Legacy native rows without this field are enabled; exclude only explicit false. */
export function enabledRecordWhere(): Record<string, unknown> {
  return { is_enabled: { ne: false } };
}

export function catalogEnabledWhere(kind: CatalogKind, showDisabled = false): Record<string, unknown> {
  if (showDisabled) return {};
  // Archived records (including archived IT Glue passwords) stay out of lists until asked for.
  if (["documents", "passwords", "domains", "ssl-certificates"].includes(kind)) return { archived: { ne: true } };
  return ["configurations", "locations", "flexible-assets"].includes(kind) ? enabledRecordWhere() : {};
}

const relationshipRoutes: Record<string, CatalogKind> = {
  documents: "documents",
  document: "documents",
  passwords: "passwords",
  password: "passwords",
  configurations: "configurations",
  configuration: "configurations",
  locations: "locations",
  location: "locations",
  domains: "domains",
  domain: "domains",
  ssl_certificates: "ssl-certificates",
  ssl_certificate: "ssl-certificates",
  sslcertificate: "ssl-certificates",
  "ssl-certificates": "ssl-certificates",
  flexible_assets: "flexible-assets",
  flexible_asset: "flexible-assets",
  "flexible-assets": "flexible-assets",
  flexible_asset_types: "flexible-asset-types",
  flexible_asset_type: "flexible-asset-types",
  document_folders: "document-folders",
  password_folders: "password-folders",
};

export function relatedRecordEntry(type: unknown): CatalogEntry | null {
  const normalizedType = typeof type === "string" ? type.trim().toLowerCase() : "";
  const kind = relationshipRoutes[normalizedType];
  return kind ? catalogEntry(kind) : null;
}

export function relatedRecordPath(type: unknown, id: unknown): string | null {
  const entry = relatedRecordEntry(type);
  const normalizedId = typeof id === "string" ? id.trim() : "";
  return entry && normalizedId ? `/${entry.kind}/${encodeURIComponent(normalizedId)}` : null;
}

/** Lowercase a record label for use mid-sentence, keeping acronyms such as "SSL". */
export function lowerLabel(label: string): string {
  return label.split(" ").map((word) => (/^[A-Z]{2,}$/.test(word) ? word : word.toLowerCase())).join(" ");
}
