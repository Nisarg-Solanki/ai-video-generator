"use client";

import clsx from "clsx";
import { ImageIcon, ImageOff, Video } from "lucide-react";
import { assetUrl } from "@/lib/api";
import type { ReactNode } from "react";
import type { Scene } from "@/lib/types";
import { aspectClass } from "./project-bits";

/** The scene's chosen media, cropped to the project's aspect ratio, with the on-screen text. */
export function MediaPreview({ scene, aspect, className, children }: { scene: Scene; aspect: string; className?: string; children?: ReactNode }) {
  const m = scene.media;
  return (
    <div className={clsx("relative overflow-hidden rounded-lg bg-zinc-950", aspectClass(aspect), className)}>
      {!m ? (
        <div className="flex h-full flex-col items-center justify-center gap-2 text-zinc-600">
          <ImageOff className="h-8 w-8" />
          <span className="text-xs">No media yet</span>
        </div>
      ) : m.media_type === "video" && m.url ? (
        <video key={m.id} src={assetUrl(m.url)} poster={assetUrl(m.thumbnail_url)} className="h-full w-full object-cover" muted loop playsInline autoPlay controls={false} />
      ) : (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={assetUrl(m.url ?? m.thumbnail_url)} alt="" className="h-full w-full object-cover" />
      )}
      {children}
      {scene.text_overlay && (
        <div className="pointer-events-none absolute inset-x-0 top-[12%] flex justify-center px-4">
          <span className="rounded bg-black/55 px-2 py-1 text-center text-sm font-semibold text-white">{scene.text_overlay}</span>
        </div>
      )}
      {m && (
        <span className="absolute bottom-1.5 left-1.5 flex items-center gap-1 rounded bg-black/70 px-1.5 py-0.5 text-[11px] text-white">
          {m.media_type === "video" ? <Video className="h-3 w-3" /> : <ImageIcon className="h-3 w-3" />}
          {m.provider === "ai_art" ? "drawn" : m.provider}
        </span>
      )}
    </div>
  );
}
