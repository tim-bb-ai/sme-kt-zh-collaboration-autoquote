import type { FunctionComponent, ReactNode } from "react";
import { SectionLabel } from "@/components/ui/section-label";

interface Props {
    sectionLabel: string;
    title: string;
    description: string;
    meta?: string;
    actions?: ReactNode;
}

export const AdminPageHeader: FunctionComponent<Props> = (props: Props) => {
    const { sectionLabel, title, description, meta, actions } = props;

    return (
        <div className="flex flex-wrap items-end justify-between gap-6 border-b border-border pb-6">
            <div className="flex min-w-0 flex-[1_1_420px] flex-col gap-1.5">
                <SectionLabel>{sectionLabel}</SectionLabel>
                <h1 className="text-3xl font-bold">{title}</h1>
                <p className="max-w-2xl text-[0.95rem] text-muted-foreground">{description}</p>
                {meta !== undefined && <span className="text-xs text-muted-foreground">{meta}</span>}
            </div>
            {actions !== undefined && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
    );
};
