import { HeadContent, createRootRoute } from "@tanstack/react-router";

import { APP_CONFIG } from "@/config";
import { RootLayout } from "@/views/root-layout";
import "../styles.css";

export const Route = createRootRoute({
    head: () => ({
        meta: [{ title: APP_CONFIG.name }, { name: "description", content: APP_CONFIG.description }],
    }),
    component: RootComponent,
});

function RootComponent() {
    return (
        <>
            <HeadContent />
            <RootLayout />
        </>
    );
}
