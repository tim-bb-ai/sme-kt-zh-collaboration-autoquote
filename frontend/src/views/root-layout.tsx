import type { FunctionComponent } from "react";
import { Outlet } from "@tanstack/react-router";
import { Header } from "@/components/header";

export const RootLayout: FunctionComponent = () => {
    return (
        <div className="min-h-screen overflow-x-clip bg-canvas">
            <Header />
            <main className="page-container pt-8 pb-16">
                <Outlet />
            </main>
        </div>
    );
};
