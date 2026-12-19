"use client";

import clsx from "clsx";
import { Clapperboard, Film, LayoutDashboard, PlusCircle, Settings } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useHealth } from "@/lib/hooks";

const NAV = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard, exact: true },
  { href: "/create", label: "New video", icon: PlusCircle },
  { href: "/projects", label: "My videos", icon: Film },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function Sidebar() {
  const pathname = usePathname();
  const { health, error } = useHealth(20000);
  const problems = health
    ? [!health.llm.ok, !health.tts.ok, !health.renderer.ok, !health.worker.ok, !health.media_ready].filter(Boolean).length
    : 0;

  return (
    <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-zinc-800 bg-zinc-950 px-3 py-5 md:flex">
      <Link href="/" className="mb-8 flex items-center gap-2.5 px-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-brand-500 to-fuchsia-500">
          <Clapperboard className="h-4.5 w-4.5 text-white" />
        </span>
        <span>
          <span className="block text-sm font-semibold text-white">Video Studio</span>
          <span className="block text-[11px] text-zinc-500">Local AI generator</span>
        </span>
      </Link>
      <nav className="flex flex-col gap-1">
        {NAV.map(({ href, label, icon: Icon, exact }) => {
          const active = exact ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);
          return (
            <Link
              key={href}
              href={href}
              className={clsx(
                "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                active ? "bg-zinc-800 text-white" : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-100",
              )}
            >
              <Icon className="h-4 w-4" />
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="mt-auto px-2">
        <Link href="/" className="flex items-center gap-2 rounded-lg border border-zinc-800 px-3 py-2 text-xs text-zinc-400 hover:border-zinc-700">
          <span
            className={clsx(
              "h-2 w-2 rounded-full",
              error ? "bg-red-500" : !health ? "bg-zinc-600" : problems ? "bg-amber-400" : "bg-emerald-400",
            )}
          />
          {error ? "Backend offline" : !health ? "Checking…" : problems ? `${problems} item(s) need attention` : "All systems ready"}
        </Link>
      </div>
    </aside>
  );
}

export function MobileNav() {
  const pathname = usePathname();
  return (
    <nav className="sticky top-0 z-30 flex gap-1 overflow-x-auto border-b border-zinc-800 bg-zinc-950/95 px-3 py-2 backdrop-blur md:hidden">
      {NAV.map(({ href, label, icon: Icon, exact }) => {
        const active = exact ? pathname === href : pathname.startsWith(href);
        return (
          <Link key={href} href={href} className={clsx("flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs", active ? "bg-zinc-800 text-white" : "text-zinc-400")}>
            <Icon className="h-3.5 w-3.5" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
