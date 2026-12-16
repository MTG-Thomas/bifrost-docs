import { useEffect, useState, type ReactNode } from "react";
import type { BfDataColumn } from "./bifrost/BfDataTable";
import { BfDialog } from "./bifrost/BfDialog";

export function JobDrawer<Job>({ job, columns, title, close, children, headerActions }: {
  job: Job; columns: BfDataColumn<Job>[]; title: string; close: () => void; children?: ReactNode; headerActions?: ReactNode;
}) {
  return <BfDialog drawer open title={title} onOpenChange={open => { if (!open) close(); }}
    headerActions={headerActions} footer={columns.find(column => column.id === "actions")?.cell?.(job)}>
    {children}
    <dl className="grid gap-4">{columns.filter(column => column.id !== "actions").map(column =>
      <div key={column.id}><dt className="text-sm text-muted-foreground">{column.header}</dt><dd>{column.cell?.(job)}</dd></div>)}</dl>
  </BfDialog>;
}

export function RunbookPreview({ load }: { load: () => Promise<{ url: string }> }) {
  const [html, setHtml] = useState("");
  const [failed, setFailed] = useState(false);
  // A mounted preview belongs to one job. Never reload a signed link on a table refresh.
  const [request] = useState(() => load);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void request().then(async ({ url }) => {
      const response = await fetch(url, { signal });
      if (!response.ok) throw new Error("Runbook unavailable");
      const content = await response.text();
      if (!content.trim()) throw new Error("Empty runbook");
      // The generated toolbar uses window.print(), unavailable in a sandbox.
      if (!signal.aborted) setHtml(content.replace("</head>", "<style>.toolbar{display:none!important}</style></head>"));
    }).catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [request]);
  if (failed) return <p role="alert">Preview unavailable. Download the runbook to read it.</p>;
  if (!html) return <p role="status">Loading runbook…</p>;
  return <iframe className="w-full h-[68dvh] rounded-lg border bg-white" title="Runbook preview" sandbox="" referrerPolicy="no-referrer" srcDoc={html} />;
}
