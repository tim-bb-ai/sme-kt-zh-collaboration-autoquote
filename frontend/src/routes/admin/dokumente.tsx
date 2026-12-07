import { createFileRoute } from "@tanstack/react-router";
import { DocumentSlotsPanel } from "@/components/admin/document-slots-panel";

export const Route = createFileRoute("/admin/dokumente")({ component: DocumentSlotsPanel });
