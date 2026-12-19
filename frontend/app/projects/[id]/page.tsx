"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { isActive } from "@/components/project-bits";
import { useProject } from "@/components/project-context";
import { PageLoader } from "@/components/ui";

/** /projects/[id] → the most useful tab for the project's current state. */
export default function ProjectIndex() {
  const { project, liveJob } = useProject();
  const router = useRouter();
  useEffect(() => {
    const tab = isActive(liveJob) || !project.scenes.length ? "progress" : project.latest_render ? "preview" : "scenes";
    router.replace(`/projects/${project.id}/${tab}`);
  }, [project, liveJob, router]);
  return <PageLoader />;
}
