import type { FunctionComponent, ReactNode } from "react";
import { cn } from "@/lib/utils";

interface Props {
    // The id of the title, for screen readers.
    id: string;
    title: string;
    text?: ReactNode;
    actions?: ReactNode;
    children?: ReactNode;
}

// A white panel of the settings. Title, text and content share one left edge, the buttons stand level with the title at the right edge.
export const AdminSection: FunctionComponent<Props> = ({ id, title, text, actions, children }) => (
    <section aria-labelledby={id} className="flex flex-col gap-5 rounded-xl border border-border bg-card p-6 shadow-panel">
        <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
                <h2 id={id} className={cn("text-lg leading-7 font-bold", actions !== undefined && "min-h-9 py-1")}>
                    {title}
                </h2>
                {actions !== undefined && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
            </div>
            {text !== undefined && <p className="max-w-3xl text-sm leading-5 text-muted-foreground">{text}</p>}
        </div>
        {children}
    </section>
);
