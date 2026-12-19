"use client";

import { Loader2, Play, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, assetUrl } from "@/lib/api";
import type { Voice } from "@/lib/types";
import { useToast } from "./toast";
import { Button } from "./ui";

export function groupVoices(voices: Voice[], language: string) {
  const match = voices.filter((v) => v.language.toLowerCase().startsWith(language.toLowerCase()));
  return {
    piper: match.filter((v) => v.provider === "piper"),
    system: match.filter((v) => v.provider !== "piper"),
  };
}

export function VoicePreviewButton({ voiceId, rate, text }: { voiceId: string; rate: number; text?: string }) {
  const [state, setState] = useState<"idle" | "loading" | "playing">("idle");
  const audio = useRef<HTMLAudioElement | null>(null);
  const toast = useToast();
  useEffect(() => () => audio.current?.pause(), []);
  async function play() {
    if (state === "playing") {
      audio.current?.pause();
      setState("idle");
      return;
    }
    setState("loading");
    try {
      const { url } = await api.previewVoice(voiceId, text ?? "", rate);
      audio.current?.pause();
      audio.current = new Audio(assetUrl(url));
      audio.current.onended = () => setState("idle");
      await audio.current.play();
      setState("playing");
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
      setState("idle");
    }
  }
  return (
    <Button type="button" variant="secondary" onClick={play} disabled={!voiceId}
      icon={state === "loading" ? <Loader2 className="h-4 w-4 animate-spin" /> : state === "playing" ? <Square className="h-3.5 w-3.5" /> : <Play className="h-4 w-4" />}>
      {state === "playing" ? "Stop" : "Preview"}
    </Button>
  );
}
