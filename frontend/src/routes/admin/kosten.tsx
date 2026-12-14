import { createFileRoute } from "@tanstack/react-router";
import { ApiCostsPanel } from "@/components/admin/api-costs-panel";

export const Route = createFileRoute("/admin/kosten")({ component: ApiCostsPanel });
