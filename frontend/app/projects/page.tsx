"use client";

import { Film, PlusCircle, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { isActive, StatusBadge } from "@/components/project-bits";
import { useToast } from "@/components/toast";
import { Alert, Button, EmptyState, Input, LinkButton, PageHeader, PageLoader, ProgressBar, Segmented } from "@/components/ui";
import { api, assetUrl, formatDuration, timeAgo } from "@/lib/api";
import { useAsync } from "@/lib/hooks";

export default function ProjectsPage() {
  const toast = useToast();
  const { data: projects, loading, error, refresh } = useAsync(() => api.listProjects());
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"all" | "completed" | "ready" | "active" | "failed">("all");
  const [deleting, setDeleting] = useState<string | null>(null);

  const shown = useMemo(() => {
    return (projects ?? []).filter((p) => {
      const q = query.trim().toLowerCase();
      if (q && !`${p.title} ${p.topic}`.toLowerCase().includes(q)) return false;
      if (filter === "active") return isActive(p.job);
      if (filter === "all") return true;
      return p.status === filter;
    });
  }, [projects, query, filter]);

  async function remove(id: string, title: string) {
    if (!confirm(`Delete "${title}" and all of its files? This cannot be undone.`)) return;
    setDeleting(id);
    try {
      await api.deleteProject(id);
      toast("Project deleted");
      await refresh();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setDeleting(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="My videos"
        subtitle="Every project with its scenes, renders and files."
        actions={<LinkButton href="/create" variant="primary" icon={<PlusCircle className="h-4 w-4" />}>New video</LinkButton>}
      />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-zinc-500" />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search videos" className="pl-9" />
        </div>
        <Segmented
          value={filter}
          onChange={setFilter}
          options={[
            { value: "all", label: "All" },
            { value: "completed", label: "Completed" },
            { value: "ready", label: "Ready" },
            { value: "active", label: "Running" },
            { value: "failed", label: "Failed" },
          ]}
        />
      </div>
      {error && <Alert tone="danger">{error}</Alert>}
      {loading ? (
        <PageLoader />
      ) : !shown.length ? (
        <EmptyState icon={<Film className="h-8 w-8" />} title={projects?.length ? "No matching videos" : "No videos yet"}
          action={!projects?.length && <LinkButton href="/create" variant="primary">Create a video</LinkButton>} />
      ) : (
        <div className="overflow-hidden rounded-xl border border-zinc-800">
          <table className="w-full text-sm">
            <thead className="bg-zinc-900 text-left text-xs text-zinc-400">
              <tr>
                <th className="px-4 py-2.5 font-medium">Video</th>
                <th className="hidden px-4 py-2.5 font-medium md:table-cell">Format</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="hidden px-4 py-2.5 font-medium lg:table-cell">Updated</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800">
              {shown.map((p) => {
                const active = isActive(p.job);
                const href = active ? `/projects/${p.id}/progress` : p.latest_render ? `/projects/${p.id}/preview` : `/projects/${p.id}/scenes`;
                return (
                  <tr key={p.id} className="bg-zinc-950/40 hover:bg-zinc-900/60">
                    <td className="px-4 py-3">
                      <Link href={href} className="flex items-center gap-3">
                        <div className="h-12 w-20 shrink-0 overflow-hidden rounded-md bg-zinc-900">
                          {p.thumbnail_url && (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img src={assetUrl(p.thumbnail_url)} alt="" className="h-full w-full object-cover" />
                          )}
                        </div>
                        <div className="min-w-0">
                          <div className="truncate font-medium text-zinc-100">{p.title}</div>
                          <div className="truncate text-xs text-zinc-500">{p.topic || "From your script"}</div>
                        </div>
                      </Link>
                    </td>
                    <td className="hidden px-4 py-3 text-xs text-zinc-400 md:table-cell">
                      {p.aspect_ratio} · {p.latest_render ? formatDuration(p.latest_render.duration) : `${p.duration_target / 60} min target`} · {p.style}
                    </td>
                    <td className="px-4 py-3">
                      {active && p.job ? (
                        <div className="w-36">
                          <ProgressBar value={p.job.progress} />
                          <div className="mt-1 truncate text-[11px] text-zinc-400">{p.job.message}</div>
                        </div>
                      ) : (
                        <StatusBadge status={p.status} />
                      )}
                    </td>
                    <td className="hidden px-4 py-3 text-xs text-zinc-500 lg:table-cell">{timeAgo(p.updated_at)}</td>
                    <td className="px-4 py-3 text-right">
                      <Button variant="ghost" size="sm" onClick={() => remove(p.id, p.title)} loading={deleting === p.id} disabled={active} title="Delete">
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
