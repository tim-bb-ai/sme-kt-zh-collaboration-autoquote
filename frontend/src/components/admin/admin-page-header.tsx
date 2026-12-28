import type { FunctionComponent, ReactNode } from "react";

interface Props {
    title: string;
    description: string;
    meta?: string;
    actions?: ReactNode;
}

export const AdminPageHeader: FunctionComponent<Props> = (props: Props) => {
    const { title, description, meta, actions } = props;

    return (
        // The buttons stand level with the title, the text runs below both.
        <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
                <h1 className="text-[1.75rem] leading-10 font-bold">{title}</h1>
                {actions !== undefined && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
            </div>
            <p className="max-w-3xl text-sm leading-5 text-muted-foreground">{description}</p>
            {meta !== undefined && <span className="text-xs leading-4 text-muted-foreground">{meta}</span>}
        </div>
    );
};
