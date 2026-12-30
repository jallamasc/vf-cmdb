import { LucideIcon } from "lucide-react";
import PageHeader from "../components/PageHeader";

interface PlaceholderPageProps {
  title: string;
  description?: string;
  icon?: LucideIcon;
}

/**
 * Issue #28 part C — an honest placeholder, restyled onto the token system:
 * same header scale as the grid pages, a plain-language "not built yet"
 * card instead of a design-system footnote.
 */
export default function PlaceholderPage({ title, description, icon: Icon }: PlaceholderPageProps) {
  return (
    <div className="p-8">
      <div className="mb-6 flex items-center gap-3">
        {Icon && <Icon size={28} className="text-primary-600" aria-hidden="true" />}
        <PageHeader title="{title}" />
      </div>
      <div className="max-w-2xl rounded-lg border border-border bg-surface p-6 shadow-sm">
        <p className="text-text-secondary">
          {description || "This page is a placeholder for future functionality."}
        </p>
        <p className="mt-4 text-sm text-text-muted border-t border-border pt-4">
          Not built yet — every capability in the spec has a destination in the
          navigation, and this page will be filled in as its work lands.
        </p>
      </div>
    </div>
  );
}
