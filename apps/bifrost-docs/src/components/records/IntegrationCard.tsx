import { integrationLogo } from "../IntegrationBrand";
import { assetIcon } from "../AssetIcon";
import { PropertySection } from "./RecordSheet";

export function IntegrationCard({ card, source }: { card: unknown; source: unknown }) {
  if (!card || typeof card !== "object" || typeof source !== "string") return null;
  const { title, icon, fields, updated_at } = card as Record<string, unknown>;
  if (typeof title !== "string" || !fields || typeof fields !== "object" || Array.isArray(fields)) return null;
  const rows = Object.entries(fields).flatMap(([key, field]) => {
    const { display, value } = typeof field === "string" ? { display: key, value: field } : field ?? {};
    if (typeof display !== "string" || typeof value !== "string" || !value.trim()) return [];
    return [{ label: display, value, copy: true }];
  });
  if (!rows.length) return null;

  const updated = typeof updated_at === "string" ? new Date(updated_at) : null;
  return (
    <PropertySection title={title} icon={assetIcon(icon)} logo={integrationLogo(source)} rows={rows}>
      <p className="mt-4 flex flex-wrap gap-x-3 gap-y-1 border-t pt-3 text-xs text-muted-foreground">
        <span className="wrap-anywhere">Synced from {source}</span>
        {updated && Number.isFinite(updated.getTime()) && (
          <time dateTime={updated.toISOString()}>Updated {updated.toLocaleString()}</time>
        )}
      </p>
    </PropertySection>
  );
}
