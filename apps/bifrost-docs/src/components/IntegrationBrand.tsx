import ninjaOne from "@/assets/ninjaone.avif";

// Resolve only bundled artwork. A sync payload never controls an image URL.
export function integrationLogo(source: string) {
  return /^ninjaone(?:[._-]|$)/i.test(source) ? ninjaOne : undefined;
}
