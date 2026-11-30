import { createFileRoute, redirect } from "@tanstack/react-router";

// The tool opens on the quote; there is no other start page.
export const Route = createFileRoute("/")({
    beforeLoad: () => {
        throw redirect({ to: "/offerte", replace: true });
    },
});
