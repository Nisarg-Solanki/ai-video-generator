"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, apiBase, ApiError } from "./api";
import type { Health, Job, Options } from "./types";

/** Generic async loader with refresh. */
export function useAsync<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loaderRef = useRef(loader);
  useEffect(() => {
    loaderRef.current = loader;
  });

  const refresh = useCallback(async () => {
    try {
      const value = await loaderRef.current();
      setData(value);
      setError(null);
      return value;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      return undefined;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const value = await loaderRef.current();
        if (alive) {
          setData(value);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(e instanceof ApiError ? e.message : String(e));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, refresh, setData };
}

let optionsCache: Options | undefined;

export function useOptions() {
  const [options, setOptions] = useState<Options | undefined>(optionsCache);
  useEffect(() => {
    let alive = true;
    api
      .options()
      .then((o) => {
        optionsCache = o;
        if (alive) setOptions(o);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  return options;
}

export function useHealth(intervalMs = 15000) {
  const [health, setHealth] = useState<Health | undefined>();
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const h = await api.health();
        if (alive) {
          setHealth(h);
          setError(null);
        }
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      }
    };
    load();
    const t = setInterval(load, intervalMs);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [intervalMs]);
  return { health, error };
}

export interface ProjectStream {
  project_status: string;
  project_error: string | null;
  job: Job | null;
  workers: number;
}

/**
 * Live job progress for a project over Server-Sent Events.
 * Reconnects while a job is active; calls onFinished when a job reaches a terminal state.
 */
export function useProjectStream(projectId: string | undefined, active: boolean, onFinished?: (job: Job) => void) {
  const [state, setState] = useState<ProjectStream | null>(null);
  const finishedRef = useRef(onFinished);
  useEffect(() => {
    finishedRef.current = onFinished;
  });

  useEffect(() => {
    if (!projectId || !active) return;
    let closed = false;
    let source: EventSource | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let lastStatus: string | undefined;

    const connect = () => {
      source = new EventSource(`${apiBase()}/api/projects/${projectId}/events`);
      source.onmessage = (ev) => {
        const data = JSON.parse(ev.data) as ProjectStream;
        setState(data);
        const st = data.job?.status;
        if (data.job && st && ["completed", "failed", "cancelled"].includes(st) && lastStatus !== st) {
          finishedRef.current?.(data.job);
        }
        lastStatus = st;
      };
      source.onerror = () => {
        source?.close();
        // the server closes the stream once nothing is running; reconnect only while still active
        if (!closed) retry = setTimeout(connect, 2500);
      };
    };
    connect();
    return () => {
      closed = true;
      source?.close();
      if (retry) clearTimeout(retry);
    };
  }, [projectId, active]);

  return state;
}
