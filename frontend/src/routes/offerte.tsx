import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { OfferView } from "@/views/offer-view";

interface OfferSearch {
    id?: string;
}

// The one-screen quote view; ?id= keeps the run open across reloads.
export const Route = createFileRoute("/offerte")({
    validateSearch: (search: Record<string, unknown>): OfferSearch => (typeof search.id === "string" && search.id !== "" ? { id: search.id } : {}),
    component: OfferRoute,
});

function OfferRoute() {
    const { id } = Route.useSearch();
    const navigate = useNavigate({ from: "/offerte" });
    return <OfferView extractionId={id} onRunCreated={(runId) => void navigate({ search: { id: runId } })} onNewRun={() => void navigate({ search: {} })} />;
}
