import { LucideIcon } from "lucide-react";

interface PlaceholderPageProps {
  title: string;
  description?: string;
  icon?: LucideIcon;
}

export default function PlaceholderPage({ title, description, icon: Icon }: PlaceholderPageProps) {
  return (
    <div className="p-8">
      <div className="mb-6 flex items-center gap-3">
        {Icon && <Icon size={32} className="text-primary-600" />}
        <h1 className="text-4xl font-bold text-text">{title}</h1>
      </div>
      <div className="max-w-2xl rounded-lg border border-border bg-surface-raised p-6 shadow-md">
        <p className="text-text-secondary">
          {description || "This page is a placeholder for future functionality."}
        </p>
        <p className="mt-4 text-sm text-text-muted">
          The UI redesign foundation (GitHub issue #27) ensures every spec capability has a navigation destination.
          This page will be built out in subsequent issues.
        </p>
      </div>
    </div>
  );
}